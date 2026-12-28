"""Base class of the attack beater tactics, with their common start and abort criteria and steering helpers."""
from typing import TYPE_CHECKING, Iterable, List, Optional, Set

from core.entities import Player, Vector2
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.computer_player_utility.computer_player_utility import MoveUtility
from computer_player.moves.move import Move, MoveStatus

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class BeaterTactic(Move):
    """
    Base of the attack beater tactics: moves that steer the attacking team's beaters instead of the
    DiamondAttackBeater, chosen by the team's dodgeball situation (one or two dodgeballs held).

    At most one beater tactic runs per team (`exclusive_group`). Participants are CPU steered beaters
    that are on pitch and not claiming, of a team that attacks and plays no seeker focus.

    Aborted (common to all tactics): human takeover of a participant, a change of the actual volleyball
    possession (goal or turnover), or the team starting its seeker focus. Subclasses add their own
    criteria in `_check_status`.

    Requested by a human, a tactic starts with the right number of dodgeballs and a target, wherever the beaters are.
    """
    side = "attack"
    exclusive_group = "beater_tactic"

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 max_duration: float,
                 positioning_boundary_buffer_distance: float = 2.0, # m from the boundary at which to stop running towards it
                 logger=None):
        """Bind the team roster and the shared beater throw decider."""
        super().__init__(orchestrator, team, participant_ids, start_time, max_duration, logger)
        self.roster = orchestrator.rosters[team]
        self.throw_decider = orchestrator.beater_throw_decider
        self.positioning_boundary_buffer_distance = positioning_boundary_buffer_distance
        self.attack_direction = 1 - 2 * team # +1: team 0 attacks towards larger x

    @staticmethod
    def team_can_start(orchestrator: 'ComputerPlayerOrchestrator', ctx: StepContext, team: int) -> bool:
        """The team attacks and plays no seeker focus."""
        return ctx.attack_team == team and not orchestrator.beater_seeker_focus.uses_seeker_focus(team)

    @classmethod
    def beater_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str], loaded: int, both: bool = True) -> Optional[str]:
        """
        `request_problem` of the tactics: the team plays no seeker focus and its beaters hold `loaded` dodgeballs, all of
        them (`both`) or just the loaded one being free CPU players that are not throwing.
        """
        if orchestrator.beater_seeker_focus.uses_seeker_focus(team):
            return "seeker_focus"
        players = orchestrator.logic.state.players
        beaters = [players[player_id] for player_id in orchestrator.rosters[team].beater_ids]
        if sum(1 for beater in beaters if beater.has_ball) != loaded:
            return "dodgeballs"
        needed = beaters if both else [beater for beater in beaters if beater.has_ball]
        if (both and len(beaters) != 2) or not all(cls.steerable(beater, cpu_ids) for beater in needed):
            return "beater_unavailable"
        if any(orchestrator.logic.process_action_logic.is_charging_throw(beater.id) for beater in needed):
            return "throwing"
        return None

    @staticmethod
    def possible_targets(orchestrator: 'ComputerPlayerOrchestrator', team: int, loaded_only: bool) -> List[Player]:
        """Opponent beaters on pitch that can be beaten, only loaded ones if `loaded_only`."""
        players = orchestrator.logic.state.players
        opponents = [players[player_id] for player_id in orchestrator.rosters[team].opponent_beater_ids]
        return [player for player in opponents if not player.is_knocked_out and not player.dodgeball_immunity
                and not player.is_claiming and (player.has_ball or not loaded_only)]

    @staticmethod
    def steerable(player: Player, available_cpu_ids: Set[str]) -> bool:
        """A CPU beater free for a move: available, on pitch, not claiming."""
        return player.id in available_cpu_ids and not player.is_knocked_out and not player.is_claiming

    @staticmethod
    def own_loaded_count(state, beater_ids: Iterable[str]) -> int:
        """Dodgeballs held by the given beaters."""
        return sum(1 for player_id in beater_ids if state.players[player_id].has_ball)

    def opponent_beaters(self, loaded: Optional[bool] = None) -> List[Player]:
        """Opponent beaters on pitch, only the loaded (True) or unloaded (False) ones if given."""
        state = self.logic.state
        players = [state.players[player_id] for player_id in self.roster.opponent_beater_ids]
        return [player for player in players
                if not player.is_knocked_out and (loaded is None or bool(player.has_ball) == loaded)]

    def own_centre_hoop(self):
        """The centre hoop of the team (the one knocked out players run back to)."""
        own_hoops = self.roster.own_hoops
        return own_hoops[1] if len(own_hoops) == 3 else own_hoops[0]

    def _update_status(self, ctx: StepContext) -> None:
        """Common abort criteria, then the tactic's own."""
        if any(player_id not in ctx.cpu_player_id_set for player_id in self.participant_ids):
            self.end(MoveStatus.ABORTED, "human_takeover")
            return
        possession_team = self.orchestrator._actual_possession_team()
        if ctx.events.goal_scored_by is not None or ctx.events.turnover_from == self.team or (
                possession_team is not None and possession_team != self.team):
            self.end(MoveStatus.ABORTED, "possession_change")
            return
        if self.orchestrator.beater_seeker_focus.uses_seeker_focus(self.team):
            self.end(MoveStatus.ABORTED, "seeker_focus")
            return
        self._check_status(ctx)

    def _check_status(self, ctx: StepContext) -> None:
        """Call `end` when a success or failure criterion of the tactic is met."""
        pass

    def controlled_player_ids(self, ctx: StepContext) -> Set[str]:
        """All participants, for the whole tactic."""
        return set(self.participant_ids)

    def steer_to(self, beater: Player, point: Vector2, evade_players: Iterable[Player] = (), evade_weight: float = 0.0) -> None:
        """
        Run to `point` (full stick input, slowing down within 1 m) while evading `evade_players` with
        `evade_weight` (MoveUtility.evade, negative to be drawn to them), kept inside the boundaries.
        """
        dx, dy = point.x - beater.position.x, point.y - beater.position.y
        distance = (dx ** 2 + dy ** 2) ** 0.5
        if distance > 0:
            scale = min(1.0, distance) / distance
            move_vector = Vector2(dx * scale, dy * scale)
        else:
            move_vector = Vector2(0, 0)
        if evade_weight != 0:
            for other in evade_players:
                evade_vector = MoveUtility.evade(beater.position, other.position, weight=evade_weight)
                move_vector.x += evade_vector.x
                move_vector.y += evade_vector.y
        state = self.logic.state
        beater.direction = MoveUtility.adjust_move_vector_to_avoid_boundary(
            beater.position,
            move_vector,
            boundary_x_min=state.boundaries_x[0],
            boundary_x_max=state.boundaries_x[1],
            boundary_y_min=state.boundaries_y[0],
            boundary_y_max=state.boundaries_y[1],
            buffer=self.positioning_boundary_buffer_distance
        )

    def chase_free_dodgeball(self, beater: Player, dodgeball) -> None:
        """Run to where `beater` catches up with the free (thrown or lying) `dodgeball`, like the DodgeballAssigner."""
        interception_calculator = self.orchestrator.interception_calculator
        _, _, interception_times = interception_calculator.line_interception(
            moving_entity=dodgeball,
            intercepting_player_ids=[beater.id],
        )
        interception_time = interception_times.get(beater.id)
        if interception_time is None or interception_time == float('inf'):
            aim = dodgeball.position
        else:
            aim = interception_calculator.get_aim_position(beater, dodgeball, interception_time)
        beater.direction = Vector2(aim.x - beater.position.x, aim.y - beater.position.y)

    def chase_player(self, beater: Player, target: Player) -> None:
        """Run at where `target` will be when `beater` gets there (constant velocities), like a cherry pick follow."""
        distance = UtilityLogic._squared_distance(beater.position, target.position) ** 0.5
        lead_time = distance / beater.max_speed if beater.max_speed > 0 else 0.0
        beater.direction = Vector2(
            target.position.x + target.velocity.x * lead_time - beater.position.x,
            target.position.y + target.velocity.y * lead_time - beater.position.y,
        )

    def free_dodgeballs(self, exclude_ids: Iterable[str] = ()) -> list:
        """Dead dodgeballs nobody holds, without `exclude_ids` and without a third dodgeball assigned to the other team."""
        state = self.logic.state
        excluded = set(exclude_ids)
        return [dodgeball for dodgeball in state.dodgeballs
                if dodgeball.holder_id is None and dodgeball.possession_team is None and dodgeball.id not in excluded
                and not (state.third_dodgeball == dodgeball.id and state.third_dodgeball_team != self.team)]

    def default_beater_move(self, ctx: StepContext, beater: Player) -> None:
        """Move like the DiamondAttackBeater (to the volleyball) when the tactic has nothing for `beater` to do."""
        volleyball_position = ctx.anticipated_position_for(self.team)
        if volleyball_position is None:
            volleyball_position = self.logic.state.volleyball.position
        self.orchestrator.diamond_attack_beater.beater_move_action(beater, volleyball_position, self.roster.opponent_beater_ids)
