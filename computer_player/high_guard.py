"""
High guard: aggressive defence of a team with dodgeball control. The beaters go for the volleyball carrier while the
chasers/keeper deny the passes, to win the volleyball far away from the own hoops and score.

HighGuardConditions decides when it starts and ends, HighGuardChaserKeeper and HighGuardBeater play it. The
ComputerPlayerOrchestrator plays them instead of the drawn hoop or box defence while the high guard is active.
"""
import itertools
import logging
import math
from typing import Dict, List, Optional, Set

from core.entities import Hoop, Player, PlayerRole, Vector2
from core.game_logic.game_logic import GameLogic
from computer_player.base_strategy import StepContext, TeamRoster
from computer_player.dodgeball_dodger import dodgeball_approach
from computer_player.hoop_defence import HoopDefenceBeater, HoopDefenceChaserKeeper
from computer_player.computer_player_utility.computer_player_utility import BeaterThrowDecider
from computer_player.computer_player_utility.move_around_hoop_blockage import MoveAroundHoopBlockage
from computer_player.skill import TeamSkill


def assumed_volleyball_position(state, team: int, position: Vector2, opponent_keeper_position: Optional[Vector2]) -> Vector2:
    """
    Where the high guard of `team` expects the volleyball at `position`: there, except for a dead volleyball in the
    team's own half. The opponent keeper has to fetch that one and carry it over the midline first, so it counts as in the
    opponents' half, as far behind the midline as the keeper is away from it.
    """
    forward = 1 if team == state.team_0 else -1 # x direction from the own hoops towards the midline
    if not state.volleyball.is_dead or opponent_keeper_position is None or (state.midline_x - position.x) * forward <= 0:
        return position
    distance = math.hypot(opponent_keeper_position.x - position.x, opponent_keeper_position.y - position.y)
    x = state.midline_x + forward * distance
    return Vector2(min(max(x, state.boundaries_x[0]), state.boundaries_x[1]), position.y)


def opponent_keeper(state, team: int) -> Optional[Player]:
    """The keeper of the other team."""
    return state.keeper_team_1 if team == state.team_0 else state.keeper_team_0


def hoop_distance(position: Vector2, hoops: List[Hoop]) -> float:
    """Distance (m) to the closest of `hoops`."""
    return min(math.hypot(position.x - hoop.position.x, position.y - hoop.position.y) for hoop in hoops)


class HighGuardConditions:
    """
    When a team starts and ends its high guard. Checked against the real positions at every skill level.

    Start, if all hold:
        - two dodgeballs are in the team's possession,
        - at least `min_players_behind` chasers/keepers on stick are closer to the own hoops than the volleyball,
        - a loaded beater is in position: at most `beater_tolerance` farther from the own hoops than the volleyball.
    End, if any holds:
        - the team won the volleyball, or conceded a goal,
        - at least `max_unguarded` opponent chasers/keepers without the volleyball have no guard as guards are knocked out,
        - no loaded beater is in position, and no dodgeball of the team is thrown or being thrown at the carrier.
    The volleyball position is that of assumed_volleyball_position. Beaters with a seeker focus are never in position.
    """
    def __init__(self,
                 logic: GameLogic,
                 beater_throw_decider: BeaterThrowDecider,
                 min_players_behind: int = 3,
                 beater_tolerance: float = 4.0, # m
                 max_unguarded: int = 2,
                 flying_lane_margin: float = 1.0, # m, a dodgeball passing the carrier this close (+ radii) counts as thrown at it
                 ):
        """Bind the game and store the thresholds."""
        self.logic = logic
        self.beater_throw_decider = beater_throw_decider
        self.min_players_behind = min_players_behind
        self.beater_tolerance = beater_tolerance
        self.max_unguarded = max_unguarded
        self.flying_lane_margin = flying_lane_margin

    def can_start(self, roster: TeamRoster, seeker_focus_ids: Set[str]) -> bool:
        """Whether all start conditions hold for the team of `roster`."""
        state = self.logic.state
        if sum(dodgeball.possession_team == roster.team and dodgeball.turnover_to_player is None for dodgeball in state.dodgeballs) < 2:
            return False
        volleyball_distance = self._volleyball_distance(roster)
        players = (state.players[player_id] for player_id in roster.chaser_keeper_ids)
        behind = sum(not player.is_knocked_out and hoop_distance(player.position, roster.own_hoops) < volleyball_distance for player in players)
        return behind >= self.min_players_behind and self._has_beater_in_position(roster, seeker_focus_ids, volleyball_distance)

    def end_reason(self, ctx: StepContext, roster: TeamRoster, possession_team: Optional[int], seeker_focus_ids: Set[str],
                   is_chosen: bool = False) -> Optional[str]:
        """
        Why the running high guard ends now, None if it goes on. `possession_team`: the last team in actual possession.
        is_chosen: humans chose it, then only the first of the end conditions counts.
        """
        if ctx.events.goal_scored_by == 1 - roster.team:
            return "goal_conceded"
        if possession_team == roster.team:
            return "volleyball_won"
        if is_chosen:
            return None
        state = self.logic.state
        carrier = self._carrier(ctx, roster)
        opponents = sum(not state.players[player_id].is_knocked_out for player_id in roster.opponent_chaser_keeper_ids
                        if carrier is None or player_id != carrier.id)
        on_stick = sum(not state.players[player_id].is_knocked_out for player_id in roster.chaser_keeper_ids)
        # one of them defends the hoops; that is a knocked out one as soon as there is one
        guards = min(on_stick, len(roster.chaser_keeper_ids) - 1)
        if on_stick < len(roster.chaser_keeper_ids) and opponents - guards >= self.max_unguarded:
            return "opponents_unguarded"
        if (not self._has_beater_in_position(roster, seeker_focus_ids, self._volleyball_distance(roster))
                and not self._is_thrown_at(roster.team, carrier)):
            return "no_beater_in_position"
        return None

    def _volleyball_distance(self, roster: TeamRoster) -> float:
        """Distance of the carrier (the volleyball if nobody holds it) to the own hoops."""
        state = self.logic.state
        volleyball = state.volleyball
        position = state.players[volleyball.holder_id].position if volleyball.holder_id is not None else volleyball.position
        keeper = opponent_keeper(state, roster.team)
        return hoop_distance(assumed_volleyball_position(state, roster.team, position, keeper.position if keeper is not None else None), roster.own_hoops)

    def _has_beater_in_position(self, roster: TeamRoster, seeker_focus_ids: Set[str], volleyball_distance: float) -> bool:
        """Whether a loaded beater can still get between the volleyball and the own hoops."""
        beaters = (self.logic.state.players[player_id] for player_id in roster.beater_ids if player_id not in seeker_focus_ids)
        return any(beater.has_ball and not beater.is_knocked_out
                   and hoop_distance(beater.position, roster.own_hoops) <= volleyball_distance + self.beater_tolerance for beater in beaters)

    def _carrier(self, ctx: StepContext, roster: TeamRoster) -> Optional[Player]:
        """The opponent who holds or will get the volleyball."""
        state = self.logic.state
        if state.volleyball.is_dead:
            return opponent_keeper(state, roster.team)
        carrier_id = state.volleyball.holder_id or ctx.anticipated_carrier_id
        return state.players[carrier_id] if carrier_id in roster.opponent_chaser_keeper_ids else None

    def _is_thrown_at(self, team: int, carrier: Optional[Player]) -> bool:
        """Whether a dodgeball of `team` moves towards `carrier` or is being thrown at it."""
        if carrier is None or carrier.is_knocked_out:
            return False
        state = self.logic.state
        pending = self.beater_throw_decider.pending_throws.get(carrier.id)
        if pending is not None and pending[1] == team and state.balls[pending[0]].holder_id is not None:
            return True # still charging
        for dodgeball in state.dodgeballs:
            if dodgeball.possession_team != team or dodgeball.holder_id is not None:
                continue
            approach = dodgeball_approach(carrier.position, carrier.velocity, carrier.deacceleration_rate, dodgeball)
            if approach is not None and abs(approach[1]) <= carrier.radius + dodgeball.radius + self.flying_lane_margin:
                return True
        return False


class HighGuardChaserKeeper(HoopDefenceChaserKeeper):
    """
    Chaser/keeper part of the high guard.

    One player defends the hoops, at the one closest to the volleyball like in the hoop defence: a knocked out one,
    who has to run there anyway, otherwise the one closest to the own hoops at the start. It keeps this role until
    another player is knocked out and takes over.
    The others guard one opponent without the volleyball each, in its passing lane, the team's
    `high_guard_mark_distance` away from it, where it will be in `guard_lead_time`. They are assigned by the least total
    distance, where the opponent a player already guards counts `keep_opponent_bonus` less. With too few guards, the opponents
    farthest from the own hoops stay free; a guard without an opponent covers the volleyball's way to the hoops.

    Skill levels: opponents and volleyball are only read through the team's DefenceView, which can be late. Lower levels
    guard at a larger distance and take the direction of the passing lane wrong (TeamSkill.guard_angle_error).
    """
    def __init__(self,
                 logic: GameLogic,
                 move_around_hoop_blockages: Dict[int, MoveAroundHoopBlockage], # per team, around the team's own hoops
                 guard_lead_time: float = 0.5, # game seconds
                 keep_opponent_bonus: float = 1.5, # m
                 skills: Optional[Dict[int, TeamSkill]] = None, # per team; None: no handicap
                 logger: Optional[logging.Logger] = None
                 ):
        """Store the guarding parameters."""
        super().__init__(logic, move_around_hoop_blockages, anticipate_volleyball=True, orient_to_volleyball=True,
                         stable_hoop_assignment=True, skills=skills, logger=logger)
        self.guard_lead_time = guard_lead_time
        self.keep_opponent_bonus = keep_opponent_bonus
        self._hoop_defender_ids: Dict[int, str] = {}
        self._guarded_ids: Dict[int, Dict[str, str]] = {} # team -> guard id -> opponent id

    def reset(self, team: int):
        """Forget the hoop defender and who guards whom."""
        self._hoop_defender_ids.pop(team, None)
        self._guarded_ids.pop(team, None)

    def __call__(self,
                 ctx: StepContext,
                 team: int,
                 controlled_ids: List[str],
                 assigned_beater_ids: List[str]):
        """Run one high guard update tick for the keeper and chasers in `controlled_ids`."""
        state = self.logic.state
        roster = ctx.rosters[team]
        view = ctx.defence_views[team]
        controlled_id_set = set(controlled_ids)
        keeper = opponent_keeper(state, team)
        keeper_position = None if keeper is None else Vector2(*view.motions[keeper.id][:2])
        reference_position = assumed_volleyball_position(state, team, self.reference_position(ctx, team), keeper_position)
        players = [state.players[player_id] for player_id in roster.chaser_keeper_ids]
        hoop_defender = self._hoop_defender(team, players, roster.own_hoops)

        if not hoop_defender.is_knocked_out:
            sorted_hoop_distances = sorted(((hoop.id, self._squared_distance(reference_position, hoop.position)) for hoop in roster.own_hoops),
                                           key=lambda item: item[1])
            defender_distances = {hoop.id: {hoop_defender.id: self._squared_distance(hoop_defender.position, hoop.position)} for hoop in roster.own_hoops}
            self.chasers_action(sorted_hoop_distances, defender_distances, state.volleyball, ctx.dt, team, controlled_id_set, reference_position)

        if state.volleyball.is_dead:
            carrier_id = keeper.id if keeper is not None else None
        else:
            carrier_id = view.anticipated_carrier_id if self.anticipates(ctx, team) else view.holder_id
        opponents = {} # opponent id -> where it is expected
        for player_id in roster.opponent_chaser_keeper_ids:
            if player_id != carrier_id and not state.players[player_id].is_knocked_out:
                x, y, velocity_x, velocity_y = view.motions[player_id]
                opponents[player_id] = Vector2(x + velocity_x * self.guard_lead_time, y + velocity_y * self.guard_lead_time)
        guards = [player for player in players if player is not hoop_defender and not player.is_knocked_out]
        guarded = self._assign_opponents(team, guards, opponents, roster.own_hoops)
        for guard in guards:
            if guard.id not in controlled_id_set:
                continue
            if guard.id in guarded:
                target_position = self._lane_position(team, guard, opponents[guarded[guard.id]], reference_position)
            else:
                closest_hoop = min(roster.own_hoops, key=lambda hoop: self._squared_distance(reference_position, hoop.position))
                target_position = Vector2((reference_position.x + closest_hoop.position.x) / 2, (reference_position.y + closest_hoop.position.y) / 2)
            guard.direction = self.move_around_hoop_blockages[team](guard, target_position)
            guard.is_holding_tackle = True

    def _hoop_defender(self, team: int, players: List[Player], own_hoops: List[Hoop]) -> Player:
        """The player defending the hoops, see the class docstring."""
        current = next((player for player in players if player.id == self._hoop_defender_ids.get(team)), None)
        if current is None or not current.is_knocked_out:
            knocked_out = [player for player in players if player.is_knocked_out]
            if knocked_out or current is None:
                current = min(knocked_out or players, key=lambda player: hoop_distance(player.position, own_hoops))
                self._hoop_defender_ids[team] = current.id
        return current

    def _assign_opponents(self, team: int, guards: List[Player], opponents: Dict[str, Vector2], own_hoops: List[Hoop]) -> Dict[str, str]:
        """Guard id -> id of the opponent it guards."""
        previous = self._guarded_ids.get(team, {})
        opponent_ids = sorted(opponents, key=lambda opponent_id: hoop_distance(opponents[opponent_id], own_hoops))[:len(guards)]

        def cost(guard: Player, opponent_id: str) -> float:
            distance = math.sqrt(self._squared_distance(guard.position, opponents[opponent_id]))
            return distance - (self.keep_opponent_bonus if previous.get(guard.id) == opponent_id else 0.0)

        best = min(itertools.permutations(guards, len(opponent_ids)),
                   key=lambda chosen: sum(cost(guard, opponent_id) for guard, opponent_id in zip(chosen, opponent_ids)))
        self._guarded_ids[team] = {guard.id: opponent_id for guard, opponent_id in zip(best, opponent_ids)}
        return self._guarded_ids[team]

    def _lane_position(self, team: int, guard: Player, opponent_position: Vector2, volleyball_position: Vector2) -> Vector2:
        """Point in the passing lane from the volleyball to the opponent, in front of the opponent."""
        dx, dy = volleyball_position.x - opponent_position.x, volleyball_position.y - opponent_position.y
        distance = math.hypot(dx, dy)
        if distance == 0:
            return Vector2(opponent_position.x, opponent_position.y)
        angle = math.atan2(dy, dx) + self.skills[team].guard_angle_error(guard.id)
        mark_distance = min(self.skills[team].high_guard_mark_distance, distance)
        return Vector2(opponent_position.x + mark_distance * math.cos(angle), opponent_position.y + mark_distance * math.sin(angle))

    @staticmethod
    def _squared_distance(a: Vector2, b: Vector2) -> float:
        """Squared euclidean distance."""
        return (a.x - b.x) ** 2 + (a.y - b.y) ** 2


class HighGuardBeater(HoopDefenceBeater):
    """
    Beater part of the high guard.

    Loaded beaters run at the volleyball carrier (or the expected receiver of a pass) and throw within the team's
    `high_guard_throw_distance`: to a spot `goal_side_distance` in front of where it will be, seen from the own hoops, two
    loaded beaters `side_offset` to both sides. Only one of them throws at a time (BeaterThrowDecider.pending_throws).
    A carrier who cannot be beaten is waited for: a keeper in its keeper zone `keeper_zone_wait_distance` before the
    line, others at `immune_distance`.
    There are no cherry picks, they would give up the dodgeball control. Unloaded beaters play as in the hoop defence.
    """
    def __init__(self,
                 logic: GameLogic,
                 beater_throw_decider: BeaterThrowDecider,
                 skills: Dict[int, TeamSkill],
                 goal_side_distance: float = 3.0, # m
                 side_offset: float = 2.0, # m
                 max_lead_time: float = 2.0, # game seconds, the carrier's velocity counts for at most this long
                 keeper_zone_wait_distance: float = 1.5, # m
                 immune_distance: float = 3.0, # m
                 **hoop_defence_beater_kwargs):
        """Store the approach parameters; `hoop_defence_beater_kwargs` are those of HoopDefenceBeater."""
        super().__init__(logic, beater_throw_decider, **hoop_defence_beater_kwargs)
        self.skills = skills
        self.goal_side_distance = goal_side_distance
        self.side_offset = side_offset
        self.max_lead_time = max_lead_time
        self.keeper_zone_wait_distance = keeper_zone_wait_distance
        self.immune_distance = immune_distance
        self._spots: Dict[str, Vector2] = {} # loaded beater id -> where it runs to in this step

    def __call__(self,
                 ctx: StepContext,
                 team: int,
                 controlled_ids: List[str],
                 assigned_beater_ids: List[str]):
        """Move and throw for the defending beaters in `controlled_ids` not fetching a dodgeball."""
        self._spots = self._approach_spots(ctx, team, [player_id for player_id in controlled_ids if player_id not in assigned_beater_ids])
        super().__call__(ctx, team, controlled_ids, assigned_beater_ids)

    def throw_distance(self, team: int) -> Optional[float]:
        """The team's own distance for throws at the carrier in the high guard."""
        return self.skills[team].high_guard_throw_distance

    def beater_move_action(self, beater: Player, *args):
        """Run to the approach spot, without one move like in the hoop defence."""
        spot = self._spots.get(beater.id)
        if spot is None:
            super().beater_move_action(beater, *args)
        else:
            beater.direction = Vector2(spot.x - beater.position.x, spot.y - beater.position.y)

    def _approach_spots(self, ctx: StepContext, team: int, beater_ids: List[str]) -> Dict[str, Vector2]:
        """Where the loaded beaters among `beater_ids` run to, see the class docstring."""
        state = self.logic.state
        roster = ctx.rosters[team]
        beaters = [state.players[player_id] for player_id in roster.beater_ids
                   if player_id in beater_ids and state.players[player_id].has_ball and not state.players[player_id].is_knocked_out]
        if not beaters:
            return {}
        view = ctx.defence_views[team]
        forward = 1 if team == state.team_0 else -1 # x direction from the own hoops towards the midline
        keeper = opponent_keeper(state, team)
        carrier_id = view.anticipated_carrier_id if ctx.anticipates(team) else view.holder_id
        carrier = state.players[carrier_id] if carrier_id in roster.opponent_chaser_keeper_ids else None
        volleyball_position = view.anticipated_position if ctx.anticipates(team) else view.volleyball_position

        goal_side_distance = self.goal_side_distance
        lead_x = lead_y = 0.0 # m per game second
        if state.volleyball.is_dead:
            position = assumed_volleyball_position(state, team, volleyball_position, None if keeper is None else Vector2(*view.motions[keeper.id][:2]))
            goal_side_distance = self.immune_distance
        elif carrier is None or view.holder_id != carrier.id:
            position = volleyball_position # loose, or a pass in flight: where it will be caught
        else:
            x, y, lead_x, lead_y = view.motions[carrier.id]
            position = Vector2(x, y)
            if carrier.dodgeball_immunity:
                goal_side_distance = self.immune_distance
        waits_at_zone = carrier is not None and carrier.role == PlayerRole.KEEPER and state.is_in_own_keeper_zone(carrier)
        keeper_zone_x = state.keeper_zone_x_1 if team == state.team_0 else state.keeper_zone_x_0

        spots = {}
        sides = (0,) if len(beaters) == 1 else (-1, 1)
        for beater, side in zip(sorted(beaters, key=lambda beater: beater.position.y), sides):
            distance = math.hypot(position.x - beater.position.x, position.y - beater.position.y)
            lead_time = min(self.max_lead_time, distance / beater.max_speed) if beater.max_speed > 0 else 0.0
            if waits_at_zone:
                x = keeper_zone_x - forward * self.keeper_zone_wait_distance
            else:
                x = position.x + lead_x * lead_time - forward * goal_side_distance
            y = position.y + lead_y * lead_time + side * self.side_offset
            margin = beater.radius
            spots[beater.id] = Vector2(min(max(x, state.boundaries_x[0] + margin), state.boundaries_x[1] - margin),
                                       min(max(y, state.boundaries_y[0] + margin), state.boundaries_y[1] - margin))
        return spots
