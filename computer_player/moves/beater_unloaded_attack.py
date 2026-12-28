"""Attack beater tactic with two dodgeballs: one is put down and guarded at the midline, its beater tackles unloaded."""
from typing import TYPE_CHECKING, List, Optional, Set

from core.entities import Player, Vector2
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.moves.beater_tactic import BeaterTactic
from computer_player.moves.move import MoveStatus

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class BeaterUnloadedAttack(BeaterTactic):
    """
    Attack beater tactic "unloaded attack": with two dodgeballs in front of the opponent keeper zone,
    one beater puts its dodgeball down at the midline and tackles the loaded opponent beater unloaded,
    while the other guards the dodgeball at the midline.

    Start: both beaters of the team are free CPU beaters and loaded, a loaded opponent beater T exists,
    every opponent beater on pitch is deeper in the opponent half (x) than both own beaters, both own beaters
    are past the midline, and the leading one is at most `keeper_line_trigger_distance` before the opponent
    keeper line (not past it).
    The tackler U is the own beater closer to T, the guard M the other one.

    Throw back: U throws its dodgeball so that it comes to rest `drop_offset` before the midline (own side),
    at M's y. M runs to the drop point.
    Protect: M stands `guard_distance` from the midline dodgeball towards the closest opponent beater and
    beats an opponent beater coming within `protect_throw_distance` of it; once unloaded it picks the
    midline dodgeball up. U runs at T holding the tackle.
    Hand back: if U is knocked out and no opponent beater on pitch is closer in x to the own hoops than M,
    M throws its dodgeball to rest `own_hoop_drop_offset` in front of the own centre hoop, where U recovers,
    and then picks up the midline dodgeball.

    Success: T loses its dodgeball while U is on pitch, U recovers, or M holds the midline dodgeball after the hand back.
    Failure: U knocked out before the throw back, the throw back not starting or cancelled, M knocked out,
    an opponent picking up the midline dodgeball, or timeout.
    """
    name = "beater_unloaded_attack"

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 target_id: str,
                 max_duration: float = 25,
                 keeper_line_trigger_distance: float = 6.0,
                 drop_offset: float = 1.0,
                 guard_distance: float = 1.5,
                 protect_throw_distance: float = 4.0,
                 own_hoop_drop_offset: float = 2.0,
                 positioning_boundary_buffer_distance: float = 2.0,
                 logger=None):
        """Store the tackler U, the guard M, the target T and the distances."""
        super().__init__(orchestrator, team, participant_ids, start_time, max_duration, positioning_boundary_buffer_distance, logger)
        self.tackler_id, self.guard_id = participant_ids
        self.target_id = target_id
        self.drop_offset = drop_offset
        self.guard_distance = guard_distance
        self.squared_protect_throw_distance = protect_throw_distance ** 2
        self.own_hoop_drop_offset = own_hoop_drop_offset
        self.phase = "throw_back" # -> "protect" -> "hand_back"
        self.midline_ball_id: Optional[str] = None
        self.handed_ball_id: Optional[str] = None # set when the hand back throw starts

    @classmethod
    def try_start(cls,
                  orchestrator: 'ComputerPlayerOrchestrator',
                  ctx: StepContext,
                  team: int,
                  available_cpu_ids: Set[str],
                  keeper_line_trigger_distance: float = 6.0,
                  forced: bool = False,
                  **params) -> Optional['BeaterUnloadedAttack']:
        """Start if both free CPU beaters are loaded, just before the opponent keeper zone, with all opponent beaters deeper than them."""
        if forced:
            if cls.request_problem(orchestrator, team, available_cpu_ids) is not None:
                return None
        elif not cls.team_can_start(orchestrator, ctx, team):
            return None
        state = orchestrator.logic.state
        roster = orchestrator.rosters[team]
        beaters = [state.players[player_id] for player_id in roster.beater_ids]
        if len(beaters) != 2 or not all(cls.steerable(beater, available_cpu_ids) and beater.has_ball for beater in beaters):
            return None
        if any(orchestrator.logic.process_action_logic.is_charging_throw(beater.id) for beater in beaters):
            return None
        direction = 1 - 2 * team
        lead = max(direction * beater.position.x for beater in beaters)
        trail = min(direction * beater.position.x for beater in beaters)
        keeper_line = direction * (state.keeper_zone_x_1 if team == 0 else state.keeper_zone_x_0)
        if not forced and not keeper_line - keeper_line_trigger_distance <= lead <= keeper_line:
            return None
        opponents = [state.players[player_id] for player_id in roster.opponent_beater_ids if not state.players[player_id].is_knocked_out]
        if not opponents or (not forced and any(direction * opponent.position.x <= lead for opponent in opponents)):
            return None # an opponent beater is not deeper than both own beaters
        loaded_opponents = [opponent for opponent in opponents if opponent.has_ball]
        if not loaded_opponents or (not forced and trail <= state.midline_x * direction):
            return None # nothing to tackle, or a beater behind the midline would throw forward
        target = min(loaded_opponents, key=lambda opponent: min(UtilityLogic._squared_distance(opponent.position, beater.position) for beater in beaters))
        tackler = min(beaters, key=lambda beater: UtilityLogic._squared_distance(beater.position, target.position))
        guard = beaters[1] if beaters[0] is tackler else beaters[0]
        move = cls(orchestrator, team, [tackler.id, guard.id], ctx.game_time, target_id=target.id,
                   keeper_line_trigger_distance=keeper_line_trigger_distance, **params)
        move.forced = forced
        return move

    @classmethod
    def request_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> Optional[str]:
        """Both beaters with a dodgeball and a loaded opponent beater to tackle are needed."""
        problem = cls.beater_problem(orchestrator, team, cpu_ids, loaded=2)
        if problem is None and not cls.possible_targets(orchestrator, team, loaded_only=True):
            return "no_target"
        return problem

    def drop_point(self) -> Vector2:
        """`drop_offset` before the midline at the guard's y, inside the boundaries."""
        state = self.logic.state
        guard = state.players[self.guard_id]
        margin = self.positioning_boundary_buffer_distance
        y = min(state.boundaries_y[1] - margin, max(state.boundaries_y[0] + margin, guard.position.y))
        return Vector2(state.midline_x - self.attack_direction * self.drop_offset, y)

    def own_hoop_drop_point(self) -> Vector2:
        """`own_hoop_drop_offset` in front of the own centre hoop."""
        hoop = self.own_centre_hoop().position
        return Vector2(hoop.x + self.attack_direction * self.own_hoop_drop_offset, hoop.y)

    def _check_status(self, ctx: StepContext) -> None:
        """Phase changes and the success and failure criteria."""
        state = self.logic.state
        players = state.players
        tackler, guard, target = players[self.tackler_id], players[self.guard_id], players[self.target_id]
        if guard.is_knocked_out:
            self.end(MoveStatus.FAILURE, "guard_knocked_out")
            return
        if self.phase == "throw_back":
            if tackler.is_knocked_out:
                self.end(MoveStatus.FAILURE, "knocked_out")
            elif self.midline_ball_id is not None and tackler.has_ball == self.midline_ball_id \
                    and not self.logic.process_action_logic.is_charging_throw(tackler.id):
                self.end(MoveStatus.FAILURE, "throw_back_failed")
            return
        midline_ball = state.balls[self.midline_ball_id]
        if midline_ball.holder_id is not None and players[midline_ball.holder_id].team != self.team:
            self.end(MoveStatus.FAILURE, "midline_ball_lost")
            return
        if self.phase == "protect":
            if tackler.is_knocked_out:
                self.phase = "hand_back"
                self.logger.info("Unloaded attack: tackler %s knocked out, guard %s hands back", tackler.id, guard.id)
            elif target.is_knocked_out or not target.has_ball:
                self.end(MoveStatus.SUCCESS, "target_unloaded")
            return
        # hand back
        if not tackler.is_knocked_out:
            self.end(MoveStatus.SUCCESS, "tackler_recovered")
        elif guard.has_ball == self.midline_ball_id:
            self.end(MoveStatus.SUCCESS, "handed_back")

    def step(self, ctx: StepContext) -> None:
        """Throw back, protect and tackle, hand back."""
        state = self.logic.state
        process_action_logic = self.logic.process_action_logic
        players = state.players
        tackler, guard, target = players[self.tackler_id], players[self.guard_id], players[self.target_id]
        if self.phase == "throw_back":
            drop_point = self.drop_point()
            if not process_action_logic.is_charging_throw(guard.id):
                self.steer_to(guard, drop_point)
            if self.midline_ball_id is None:
                ball_id = tackler.has_ball
                if self.throw_decider.throw_to_point(process_action_logic, tackler, drop_point):
                    self.midline_ball_id = ball_id
                    self.logger.info("Unloaded attack: beater %s puts its dodgeball down at the midline, %s guards it", tackler.id, guard.id)
                else:
                    self.end(MoveStatus.FAILURE, "throw_back_failed")
                return
            if state.balls[self.midline_ball_id].holder_id is not None:
                return # charging: the aim and input are fixed
            self.phase = "protect"
        midline_ball = state.balls[self.midline_ball_id]
        if self.phase == "protect" and not tackler.is_knocked_out:
            self.chase_player(tackler, target)
            tackler.is_holding_tackle = True
        self.step_guard(ctx, guard, midline_ball)

    def step_guard(self, ctx: StepContext, guard: Player, midline_ball) -> None:
        """Guard the midline dodgeball and beat opponent beaters coming for it; hand back or pick it up."""
        process_action_logic = self.logic.process_action_logic
        if process_action_logic.is_charging_throw(guard.id):
            return # the aim and input are fixed
        if not guard.has_ball:
            if midline_ball.holder_id is None:
                self.chase_free_dodgeball(guard, midline_ball)
            else:
                self.default_beater_move(ctx, guard)
            return
        opponents = self.opponent_beaters()
        if self.phase == "hand_back" and self.handed_ball_id is None:
            closer_to_own_hoops = any(self.attack_direction * opponent.position.x < self.attack_direction * guard.position.x for opponent in opponents)
            if not closer_to_own_hoops:
                ball_id = guard.has_ball
                if self.throw_decider.throw_to_point(process_action_logic, guard, self.own_hoop_drop_point()):
                    self.handed_ball_id = ball_id
                    self.logger.info("Unloaded attack: guard %s hands a dodgeball back to the own hoops", guard.id)
                    return
        for opponent in opponents:
            if opponent.dodgeball_immunity or opponent.id in self.throw_decider.pending_throws:
                continue
            if UtilityLogic._squared_distance(opponent.position, midline_ball.position) <= self.squared_protect_throw_distance:
                if self.throw_decider.throw_at(process_action_logic, guard, opponent):
                    self.logger.info("Unloaded attack: guard %s beats %s coming for the midline dodgeball", guard.id, opponent.id)
                    return
        if opponents:
            closest = min(opponents, key=lambda opponent: UtilityLogic._squared_distance(opponent.position, midline_ball.position))
            dx, dy = closest.position.x - midline_ball.position.x, closest.position.y - midline_ball.position.y
            distance = (dx ** 2 + dy ** 2) ** 0.5
            if distance > 0:
                spot = Vector2(midline_ball.position.x + dx / distance * self.guard_distance,
                               midline_ball.position.y + dy / distance * self.guard_distance)
                self.steer_to(guard, spot)
                return
        self.steer_to(guard, midline_ball.position)
