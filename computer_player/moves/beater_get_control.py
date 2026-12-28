"""Attack beater tactic with one dodgeball: win the second one from a loaded opponent beater (bludger control)."""
from typing import TYPE_CHECKING, List, Optional, Set

from core.entities import Vector2
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.moves.beater_tactic import BeaterTactic
from computer_player.moves.move import MoveStatus

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class BeaterGetControl(BeaterTactic):
    """
    Attack beater tactic "get bc" (bludger control): with one dodgeball, corner a loaded opponent beater
    to win the team's second dodgeball.

    Start: the team holds exactly one dodgeball, its loaded beater L and unloaded beater U are free CPU
    beaters, and a loaded opponent beater T (not immune or claiming) is within `max_target_distance`
    of L (the closest one is the target).

    Setup: L runs at T, evading the opponent unloaded beater. U runs to the catch spot `catch_distance`
    behind T on L's throw line, evading T. L throws at T once within `throw_distance` and U is within
    `set_distance` of its spot (or after `max_wait` game seconds in range): a beat frees T's dodgeball,
    a miss flies on to U.
    Recover: for `recover_duration` game seconds U chases L's dodgeball and L the closest other free
    dodgeball (T's dropped one after a beat).

    Success: the team holds two dodgeballs.
    Failure: L or U knocked out or T losing its dodgeball before the throw, L losing its dodgeball
    without throwing, the throw's charge ending without a throw, the rebound picked up by an opponent,
    recover timeout, or timeout.
    """
    name = "beater_get_control"

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 target_id: str,
                 max_duration: float = 12,
                 max_target_distance: float = 15.0,
                 catch_distance: float = 3.0,
                 unloaded_evade_target_weight: float = 1.0,
                 loaded_evade_unloaded_opponent_weight: float = 1.0,
                 throw_distance: float = 4.0,
                 set_distance: float = 1.5,
                 max_wait: float = 1.5,
                 recover_duration: float = 4.0,
                 positioning_boundary_buffer_distance: float = 2.0,
                 logger=None):
        """Store the loaded beater L, the unloaded beater U, the target T and the criteria."""
        super().__init__(orchestrator, team, participant_ids, start_time, max_duration, positioning_boundary_buffer_distance, logger)
        self.loaded_id, self.unloaded_id = participant_ids
        self.target_id = target_id
        self.catch_distance = catch_distance
        self.unloaded_evade_target_weight = unloaded_evade_target_weight
        self.loaded_evade_unloaded_opponent_weight = loaded_evade_unloaded_opponent_weight
        self.squared_throw_distance = throw_distance ** 2
        self.squared_set_distance = set_distance ** 2
        self.max_wait = max_wait
        self.recover_duration = recover_duration
        self.in_range_since: Optional[float] = None
        self.thrown_ball_id: Optional[str] = None # set when the throw starts
        self.recover_start: Optional[float] = None

    @classmethod
    def try_start(cls,
                  orchestrator: 'ComputerPlayerOrchestrator',
                  ctx: StepContext,
                  team: int,
                  available_cpu_ids: Set[str],
                  max_target_distance: float = 15.0,
                  forced: bool = False,
                  **params) -> Optional['BeaterGetControl']:
        """Start if the team's free beaters hold exactly one dodgeball and a loaded opponent beater is in reach."""
        if forced:
            if cls.request_problem(orchestrator, team, available_cpu_ids) is not None:
                return None
        elif not cls.team_can_start(orchestrator, ctx, team):
            return None
        state = orchestrator.logic.state
        if state.third_dodgeball_team == team:
            return None # claiming the third dodgeball (DodgeballAssigner)
        beaters = [state.players[player_id] for player_id in orchestrator.rosters[team].beater_ids]
        if len(beaters) != 2 or not all(cls.steerable(beater, available_cpu_ids) for beater in beaters):
            return None
        loaded = [beater for beater in beaters if beater.has_ball]
        if len(loaded) != 1 or orchestrator.logic.process_action_logic.is_charging_throw(loaded[0].id):
            return None
        loaded_beater = loaded[0]
        unloaded_beater = beaters[1] if beaters[0] is loaded_beater else beaters[0]
        target, best = None, float('inf') if forced else max_target_distance ** 2
        for opponent_id in orchestrator.rosters[team].opponent_beater_ids:
            opponent = state.players[opponent_id]
            if opponent.is_knocked_out or not opponent.has_ball or opponent.dodgeball_immunity or opponent.is_claiming:
                continue
            squared_distance = UtilityLogic._squared_distance(loaded_beater.position, opponent.position)
            if squared_distance <= best:
                target, best = opponent, squared_distance
        if target is None:
            return None
        move = cls(orchestrator, team, [loaded_beater.id, unloaded_beater.id], ctx.game_time, target_id=target.id,
                   max_target_distance=max_target_distance, **params)
        move.forced = forced
        return move

    @classmethod
    def request_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> Optional[str]:
        """One dodgeball, both beaters and a loaded opponent beater are needed, and no third dodgeball to claim."""
        if orchestrator.logic.state.third_dodgeball_team == team:
            return "claiming"
        problem = cls.beater_problem(orchestrator, team, cpu_ids, loaded=1)
        if problem is None and not cls.possible_targets(orchestrator, team, loaded_only=True):
            return "no_target"
        return problem

    def yields_to_pass_fetch(self) -> bool:
        """Before the throw a sure free dodgeball gives control more easily."""
        return self.thrown_ball_id is None and not self.forced

    def catch_spot(self) -> Vector2:
        """`catch_distance` behind the target on the loaded beater's throw line, kept inside the boundaries."""
        players = self.logic.state.players
        loaded, target = players[self.loaded_id], players[self.target_id]
        dx, dy = target.position.x - loaded.position.x, target.position.y - loaded.position.y
        distance = (dx ** 2 + dy ** 2) ** 0.5
        if distance == 0:
            dx, dy, distance = self.attack_direction, 0.0, 1.0
        state = self.logic.state
        margin = self.positioning_boundary_buffer_distance
        return Vector2(
            min(state.boundaries_x[1] - margin, max(state.boundaries_x[0] + margin, target.position.x + dx / distance * self.catch_distance)),
            min(state.boundaries_y[1] - margin, max(state.boundaries_y[0] + margin, target.position.y + dy / distance * self.catch_distance)),
        )

    def _check_status(self, ctx: StepContext) -> None:
        """Success with two dodgeballs; failure on knockouts, a lost target, dodgeball or rebound, a cancelled throw, or the recover timeout."""
        state = self.logic.state
        players = state.players
        loaded, unloaded, target = players[self.loaded_id], players[self.unloaded_id], players[self.target_id]
        if self.own_loaded_count(state, self.participant_ids) == 2:
            self.end(MoveStatus.SUCCESS, "bludger_control")
            return
        if self.thrown_ball_id is None:
            if loaded.is_knocked_out or unloaded.is_knocked_out:
                self.end(MoveStatus.FAILURE, "knocked_out")
            elif target.is_knocked_out or not target.has_ball:
                self.end(MoveStatus.FAILURE, "target_lost")
            elif not loaded.has_ball:
                self.end(MoveStatus.FAILURE, "lost_dodgeball")
            return
        thrown_ball = state.balls[self.thrown_ball_id]
        if thrown_ball.holder_id is not None and players[thrown_ball.holder_id].team != self.team:
            self.end(MoveStatus.FAILURE, "rebound_lost")
        elif self.recover_start is not None and ctx.game_time - self.recover_start > self.recover_duration:
            self.end(MoveStatus.FAILURE, "recover_timeout")
        elif self.recover_start is None and not self.logic.process_action_logic.is_charging_throw(self.loaded_id) and thrown_ball.holder_id == self.loaded_id:
            self.end(MoveStatus.FAILURE, "throw_cancelled")

    def step(self, ctx: StepContext) -> None:
        """Set up the pincer and throw, then recover the dodgeballs."""
        state = self.logic.state
        players = state.players
        loaded, unloaded, target = players[self.loaded_id], players[self.unloaded_id], players[self.target_id]
        if self.thrown_ball_id is None or self.recover_start is None:
            # setup, or the throw is still charging
            spot = self.catch_spot()
            if not unloaded.is_knocked_out:
                self.steer_to(unloaded, spot, [target], self.unloaded_evade_target_weight)
            if self.thrown_ball_id is not None:
                if state.balls[self.thrown_ball_id].holder_id is None:
                    self.recover_start = ctx.game_time # released
                return # charging: the aim and input are fixed
            self.steer_to(loaded, target.position, self.opponent_beaters(loaded=False), self.loaded_evade_unloaded_opponent_weight)
            if UtilityLogic._squared_distance(loaded.position, target.position) > self.squared_throw_distance:
                self.in_range_since = None
                return
            if self.in_range_since is None:
                self.in_range_since = ctx.game_time
            catcher_set = UtilityLogic._squared_distance(unloaded.position, spot) <= self.squared_set_distance
            if catcher_set or ctx.game_time - self.in_range_since >= self.max_wait:
                ball_id = loaded.has_ball
                if self.throw_decider.throw_at(self.logic.process_action_logic, loaded, target):
                    self.thrown_ball_id = ball_id
                    self.logger.info("Beater %s throws at loaded beater %s, %s catches behind (catcher set: %s)",
                                     loaded.id, target.id, unloaded.id, catcher_set)
            return
        # recover: U goes for the thrown dodgeball, L for another free one
        thrown_ball = state.balls[self.thrown_ball_id]
        chased_ids = []
        if not unloaded.is_knocked_out and not unloaded.has_ball and thrown_ball.holder_id is None:
            self.chase_free_dodgeball(unloaded, thrown_ball)
            chased_ids.append(thrown_ball.id)
        elif not unloaded.is_knocked_out:
            self.default_beater_move(ctx, unloaded)
        if loaded.is_knocked_out:
            return
        if not loaded.has_ball:
            candidates = self.free_dodgeballs(exclude_ids=chased_ids)
            if thrown_ball.holder_id is None and thrown_ball.id not in chased_ids and thrown_ball.possession_team in (None, self.team):
                candidates.append(thrown_ball)
            if candidates:
                closest = min(candidates, key=lambda ball: UtilityLogic._squared_distance(loaded.position, ball.position))
                self.chase_free_dodgeball(loaded, closest)
                return
        self.default_beater_move(ctx, loaded)
