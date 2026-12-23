"""Two beaters win a second dodgeball: the loaded one passes its dodgeball to the unloaded one and fetches a free one."""
from dataclasses import dataclass
import logging
from typing import Dict, Optional, Set

from core.entities import Player, PlayerRole, Vector2
from core.game_logic.game_logic import GameLogic
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.beater_seeker_focus import BeaterSeekerFocus
from computer_player.dodgeball_assigner import DodgeballAssigner
from computer_player.computer_player_utility.computer_player_utility import BeaterThrowDecider, ChargedThrow
from computer_player.computer_player_utility.interception_calculator import InterceptionCalculator
from computer_player.computer_player_utility.kinematics import TICK_DT, decay_table


@dataclass
class PassFetch:
    """One running pass and fetch of a team."""
    passer_id: str
    receiver_id: str
    pass_ball_id: str # the passer's dodgeball, thrown to the receiver
    fetch_ball_id: str # the free dodgeball the passer fetches
    start_time: float # StepContext.game_time


class DodgeballPassFetch:
    """
    A loaded beater passes its dodgeball to its unloaded teammate and fetches a free dodgeball close to it,
    so the team gets a second dodgeball instead of leaving it to the opponents.

    Started (both teams, no random draw) for a CPU steered loaded beater with a CPU steered unloaded teammate when
        - there is no third dodgeball situation and the team plays no seeker focus,
        - a free dodgeball (dead, or a missed throw of the team) comes to rest within the fetch distance of the passer
          (a rolling dodgeball would pass the passer while it still charges the pass, holding its dodgeball),
        - the passer reaches it `reach_margin` game seconds before the teammate (else the teammate fetches it) and
          every opponent beater, counted from when the pass leaves at the earliest,
        - the teammate is at most `max_pass_distance` away and no other teammate is in the pass line.
    Fetch distance: `fetch_distance` in attack. In defence it is `carrier_distance_ratio` times the passer's distance
    to the (anticipated) volleyball position, at most `fetch_distance`, so a beater close to the carrier keeps its
    dodgeball instead of passing it away while the carrier runs at the hoops.

    The passer throws at the teammate and runs to the free dodgeball, already while it charges the pass; the teammate
    runs to the pass once it is thrown. Ends when the passer holds a dodgeball again (or still, if the pass was not
    thrown), the free dodgeball is held by someone else or thrown by the opponents, the passer is knocked out or no
    longer steerable (human takeover or a move), or after `max_duration` game seconds. The teammate is released as soon
    as it holds a dodgeball, is knocked out or no longer steerable, or the pass is held by someone else.
    """
    def __init__(self,
                 logic: GameLogic,
                 interception_calculator: InterceptionCalculator,
                 throw_decider: BeaterThrowDecider,
                 dodgeball_assigner: DodgeballAssigner,
                 beater_seeker_focus: BeaterSeekerFocus,
                 fetch_distance: float = 6.0, # m, free dodgeball at most this far from the passer
                 carrier_distance_ratio: float = 0.5, # in defence the fetch distance is this times the passer's distance to the volleyball carrier
                 max_pass_distance: float = 12.0, # m, teammate at most this far from the passer
                 reach_margin: float = 0.5, # game s, the passer reaches the free dodgeball at least this much before its teammate and every opponent beater
                 max_duration: float = 6.0, # game s, timeout
                 logger: Optional[logging.Logger] = None):
        """Bind game logic, the interception model, the throw decider, the assigner (missed throw check) and the seeker focus (no start while it is played)."""
        self.logic = logic
        self.interception_calculator = interception_calculator
        self.throw_decider = throw_decider
        self.dodgeball_assigner = dodgeball_assigner
        self.beater_seeker_focus = beater_seeker_focus
        self.squared_fetch_distance = fetch_distance ** 2
        self.carrier_distance_ratio = carrier_distance_ratio
        self.squared_max_pass_distance = max_pass_distance ** 2
        self.reach_margin = reach_margin
        self.max_duration = max_duration
        self.logger = logger or logging.getLogger("computer_player")
        state = self.logic.state
        self.beater_ids = {team: [player.id for player in state.players.values() if player.role == PlayerRole.BEATER and player.team == team]
                           for team in (0, 1)}
        self.active: Dict[int, PassFetch] = {}

    def __call__(self, ctx: StepContext, steerable_id_set: Set[str]) -> Set[str]:
        """End finished pass and fetches, start new ones, steer the participants. Returns the ids steered here."""
        controlled_ids = set()
        for team in (0, 1):
            pass_fetch = self.active.get(team)
            if pass_fetch is not None:
                reason = self._end_reason(ctx, pass_fetch, steerable_id_set)
                if reason is not None:
                    receiver = self.logic.state.players[pass_fetch.receiver_id]
                    self.logger.info("Pass and fetch ended: team=%s reason=%s duration=%.1f pass_caught=%s",
                                     team, reason, ctx.game_time - pass_fetch.start_time, receiver.has_ball == pass_fetch.pass_ball_id)
                    del self.active[team]
                    pass_fetch = None
            if pass_fetch is None:
                pass_fetch = self._try_start(ctx, team, steerable_id_set)
                if pass_fetch is None:
                    continue
                self.active[team] = pass_fetch
            controlled_ids |= self._steer(pass_fetch, steerable_id_set)
        return controlled_ids

    def _end_reason(self, ctx: StepContext, pass_fetch: PassFetch, steerable_id_set: Set[str]) -> Optional[str]:
        """Why the pass and fetch is over, None while it runs."""
        state = self.logic.state
        passer = state.players[pass_fetch.passer_id]
        if passer.id not in steerable_id_set or passer.is_knocked_out:
            return "passer_lost"
        if not self.logic.process_action_logic.is_charging_throw(passer.id):
            if passer.has_ball == pass_fetch.pass_ball_id:
                return "pass_not_thrown"
            if passer.has_ball:
                return "fetched"
        fetch_ball = state.balls[pass_fetch.fetch_ball_id]
        if fetch_ball.holder_id is not None or (fetch_ball.possession_team is not None and fetch_ball.possession_team != passer.team):
            return "fetch_ball_lost"
        if ctx.game_time - pass_fetch.start_time > self.max_duration:
            return "timeout"
        return None

    def _try_start(self, ctx: StepContext, team: int, steerable_id_set: Set[str]) -> Optional[PassFetch]:
        """Start a pass and fetch for `team` if its start conditions hold (see the class docstring)."""
        state = self.logic.state
        if state.third_dodgeball_team is not None or self.beater_seeker_focus.uses_seeker_focus(team):
            return None
        beaters = [state.players[player_id] for player_id in self.beater_ids[team]]
        beaters = [beater for beater in beaters if beater.id in steerable_id_set and not beater.is_knocked_out and not beater.is_claiming]
        passers = [beater for beater in beaters if beater.has_ball and not self.logic.process_action_logic.is_charging_throw(beater.id)]
        receivers = [beater for beater in beaters if not beater.has_ball]
        if not passers or not receivers:
            return None
        free_dodgeballs = [dodgeball for dodgeball in state.dodgeballs
                           if dodgeball.holder_id is None and dodgeball.turnover_to_player is None and (
                               dodgeball.possession_team is None
                               or (dodgeball.possession_team == team and self.dodgeball_assigner._missed_throw(dodgeball)))]
        if not free_dodgeballs:
            return None
        squared_fetch_distance = self.squared_fetch_distance
        if ctx.attack_team is not None and ctx.attack_team != team:
            carrier_position = ctx.anticipated_position_for(team)
            if carrier_position is None:
                carrier_position = state.volleyball.position
        else:
            carrier_position = None
        opponent_beater_ids = self.beater_ids[1 - team]
        for passer in passers:
            if carrier_position is not None:
                carrier_distance = UtilityLogic._squared_distance(passer.position, carrier_position) ** 0.5
                squared_fetch_distance = min(self.squared_fetch_distance, (self.carrier_distance_ratio * carrier_distance) ** 2)
            for dodgeball in free_dodgeballs:
                rest_point = self._rest_point(dodgeball)
                if UtilityLogic._squared_distance(passer.position, rest_point) > squared_fetch_distance:
                    continue
                for receiver in receivers:
                    if UtilityLogic._squared_distance(passer.position, receiver.position) > self.squared_max_pass_distance:
                        continue
                    if not self._passer_first(dodgeball, passer, receiver, opponent_beater_ids):
                        continue
                    # run to where the free dodgeball stops while charging, the pass is aimed from there
                    passer.direction = Vector2(rest_point.x - passer.position.x, rest_point.y - passer.position.y)
                    pass_ball_id = passer.has_ball
                    if not self.throw_decider.pass_to(self.logic.process_action_logic, passer, receiver):
                        continue
                    self.logger.info("Pass and fetch started: team=%s passer=%s receiver=%s fetch=%s defence=%s",
                                     team, passer.id[-4:], receiver.id[-4:], dodgeball.id[-4:], carrier_position is not None)
                    return PassFetch(passer.id, receiver.id, pass_ball_id, dodgeball.id, ctx.game_time)
        return None

    def _passer_first(self, dodgeball, passer: Player, receiver: Player, opponent_beater_ids) -> bool:
        """Whether `passer` reaches `dodgeball` `reach_margin` before `receiver` and every opponent beater."""
        _, _, interception_times = self.interception_calculator.line_interception(
            moving_entity=dodgeball,
            intercepting_player_ids=[passer.id, receiver.id] + opponent_beater_ids,
        )
        passer_time = interception_times.get(passer.id, float('inf'))
        if passer_time == float('inf'):
            return False
        # the passer picks up nothing before the pass leaves
        passer_time = max(passer_time, ChargedThrow.release_ticks(self.logic.state) * TICK_DT)
        return all(interception_times.get(player_id, float('inf')) >= passer_time + self.reach_margin
                   for player_id in [receiver.id] + opponent_beater_ids)

    @staticmethod
    def _rest_point(dodgeball) -> Vector2:
        """Where the rolling `dodgeball` comes to rest: a ball at speed v rolls c * v (decay_table)."""
        table = decay_table(dodgeball.deacceleration_rate)
        if table.c is None:
            return dodgeball.position
        return Vector2(dodgeball.position.x + dodgeball.velocity.x * table.c, dodgeball.position.y + dodgeball.velocity.y * table.c)

    def _steer(self, pass_fetch: PassFetch, steerable_id_set: Set[str]) -> Set[str]:
        """Steer the participants; returns their ids (the receiver only while it goes for the pass)."""
        state = self.logic.state
        passer = state.players[pass_fetch.passer_id]
        fetch_ball = state.balls[pass_fetch.fetch_ball_id]
        if self.logic.process_action_logic.is_charging_throw(passer.id):
            pass # keeps running to the free dodgeball (the input the pass is aimed with)
        else:
            self._chase(passer, fetch_ball)
        controlled_ids = {passer.id}
        receiver = state.players[pass_fetch.receiver_id]
        pass_ball = state.balls[pass_fetch.pass_ball_id]
        if receiver.id in steerable_id_set and not receiver.is_knocked_out and not receiver.has_ball and (
                pass_ball.holder_id is None or pass_ball.holder_id == passer.id):
            if pass_ball.holder_id is None:
                self._chase(receiver, pass_ball)
            # while the pass is charged the receiver keeps its input, which the pass is aimed at
            controlled_ids.add(receiver.id)
        return controlled_ids

    def _chase(self, beater: Player, dodgeball) -> None:
        """Run to where `beater` catches up with the free `dodgeball`, like the DodgeballAssigner."""
        _, _, interception_times = self.interception_calculator.line_interception(
            moving_entity=dodgeball,
            intercepting_player_ids=[beater.id],
        )
        interception_time = interception_times.get(beater.id)
        if interception_time is None or interception_time == float('inf'):
            aim = dodgeball.position
        else:
            aim = self.interception_calculator.get_aim_position(beater, dodgeball, interception_time)
        beater.direction = Vector2(aim.x - beater.position.x, aim.y - beater.position.y)
