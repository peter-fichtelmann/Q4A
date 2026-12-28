"""Attack beater tactic with two dodgeballs: both beaters go for one opponent beater from two sides."""
from typing import TYPE_CHECKING, Dict, List, Optional, Set

from core.entities import Player, Vector2
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.moves.beater_tactic import BeaterTactic
from computer_player.moves.move import MoveStatus

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class BeaterReadyGo(BeaterTactic):
    """
    Attack beater tactic "ready go": with two dodgeballs, both beaters go for an opponent beater so the
    chasers can score. They come from two sides, so the opponent unloaded beater can only get in the way
    of one of them.

    Start: both beaters of the team are free CPU beaters and loaded, and a target exists: the closest loaded
    opponent beater (not immune or claiming) within `max_target_distance` of the two beaters' midpoint, else
    the closest unloaded one within it.

    Approach: with a the direction from the beaters' midpoint to the target and p perpendicular to it,
    the spots are target - a * `approach_distance` +- p * `side_offset`, assigned to the beaters by the
    smaller sum of squared distances each step. Both evade the opponent unloaded beater (`evade_unloaded_beater_weight`).
    The first beater within `throw_distance` of the target throws; the other keeps its dodgeball while
    that throw is in flight and throws only after a miss. A beater that has thrown chases its dodgeball.
    After a beat, with `retarget`, the tactic goes on once against the other opponent beater on pitch
    if a beater is still loaded.

    Success: the target is beaten (and no retarget is left).
    Failure: an own beater knocked out, no own dodgeball left without a beat, or timeout.
    """
    name = "beater_ready_go"

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 target_id: str,
                 max_duration: float = 15,
                 max_target_distance: float = 20.0,
                 approach_distance: float = 3.0,
                 side_offset: float = 2.0, # with approach_distance 3 the spots are 3.6 m from the target, inside the throw distance
                 throw_distance: float = 4.0,
                 evade_unloaded_beater_weight: float = 4.0,
                 retarget: bool = True,
                 positioning_boundary_buffer_distance: float = 2.0,
                 logger=None):
        """Store both beaters, the target and the approach geometry."""
        super().__init__(orchestrator, team, participant_ids, start_time, max_duration, positioning_boundary_buffer_distance, logger)
        self.target_id = target_id
        self.approach_distance = approach_distance
        self.side_offset = side_offset
        self.squared_throw_distance = throw_distance ** 2
        self.evade_unloaded_beater_weight = evade_unloaded_beater_weight
        self.retarget = retarget
        self.thrown_ball_ids: Dict[str, str] = {} # beater id -> dodgeball it threw in this tactic
        self.beaten_ids: List[str] = []

    @staticmethod
    def pick_target(state, opponent_beater_ids: List[str], midpoint: Vector2, max_target_distance: float) -> Optional[Player]:
        """The closest loaded opponent beater within `max_target_distance` of `midpoint`, else the closest unloaded one within it; never knocked out, immune or claiming ones."""
        loaded, unloaded = [], []
        for opponent_id in opponent_beater_ids:
            opponent = state.players[opponent_id]
            if opponent.is_knocked_out or opponent.dodgeball_immunity or opponent.is_claiming:
                continue
            squared_distance = UtilityLogic._squared_distance(midpoint, opponent.position)
            if squared_distance > max_target_distance ** 2:
                continue
            (loaded if opponent.has_ball else unloaded).append((squared_distance, opponent))
        candidates = loaded or unloaded
        if not candidates:
            return None
        return min(candidates, key=lambda item: item[0])[1]

    @staticmethod
    def midpoint(beaters: List[Player]) -> Vector2:
        """Midpoint of the beaters' positions."""
        return Vector2(sum(beater.position.x for beater in beaters) / len(beaters),
                       sum(beater.position.y for beater in beaters) / len(beaters))

    @classmethod
    def try_start(cls,
                  orchestrator: 'ComputerPlayerOrchestrator',
                  ctx: StepContext,
                  team: int,
                  available_cpu_ids: Set[str],
                  max_target_distance: float = 20.0,
                  forced: bool = False,
                  **params) -> Optional['BeaterReadyGo']:
        """Start if both free CPU beaters are loaded and an opponent beater is in reach."""
        if forced:
            if cls.request_problem(orchestrator, team, available_cpu_ids) is not None:
                return None
        elif not cls.team_can_start(orchestrator, ctx, team):
            return None
        state = orchestrator.logic.state
        beaters = [state.players[player_id] for player_id in orchestrator.rosters[team].beater_ids]
        if len(beaters) != 2 or not all(cls.steerable(beater, available_cpu_ids) and beater.has_ball for beater in beaters):
            return None
        if any(orchestrator.logic.process_action_logic.is_charging_throw(beater.id) for beater in beaters):
            return None
        target = cls.pick_target(state, orchestrator.rosters[team].opponent_beater_ids, cls.midpoint(beaters), float('inf') if forced else max_target_distance)
        if target is None:
            return None
        move = cls(orchestrator, team, [beater.id for beater in beaters], ctx.game_time, target_id=target.id,
                   max_target_distance=max_target_distance, **params)
        move.forced = forced
        return move

    @classmethod
    def request_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> Optional[str]:
        """Both beaters with a dodgeball and an opponent beater to beat are needed."""
        problem = cls.beater_problem(orchestrator, team, cpu_ids, loaded=2)
        if problem is None and not cls.possible_targets(orchestrator, team, loaded_only=False):
            return "no_target"
        return problem

    def approach_spots(self, beaters: List[Player], target: Player) -> Dict[str, Vector2]:
        """The two spots on both sides in front of the target, per beater id by the smaller sum of squared distances."""
        midpoint = self.midpoint(beaters)
        ax, ay = target.position.x - midpoint.x, target.position.y - midpoint.y
        length = (ax ** 2 + ay ** 2) ** 0.5
        if length == 0:
            ax, ay, length = self.attack_direction, 0.0, 1.0
        ax, ay = ax / length, ay / length
        px, py = -ay, ax
        front_x, front_y = target.position.x - ax * self.approach_distance, target.position.y - ay * self.approach_distance
        spots = [Vector2(front_x + px * self.side_offset, front_y + py * self.side_offset),
                 Vector2(front_x - px * self.side_offset, front_y - py * self.side_offset)]
        first, second = beaters
        straight = UtilityLogic._squared_distance(first.position, spots[0]) + UtilityLogic._squared_distance(second.position, spots[1])
        crossed = UtilityLogic._squared_distance(first.position, spots[1]) + UtilityLogic._squared_distance(second.position, spots[0])
        if crossed < straight:
            spots.reverse()
        return {first.id: spots[0], second.id: spots[1]}

    def _check_status(self, ctx: StepContext) -> None:
        """Success after the beat (or retarget); failure on an own knockout or without dodgeballs."""
        state = self.logic.state
        players = state.players
        if any(players[player_id].is_knocked_out for player_id in self.participant_ids):
            self.end(MoveStatus.FAILURE, "knocked_out")
            return
        target = players[self.target_id]
        if target.is_knocked_out:
            self.beaten_ids.append(target.id)
            loaded = [players[player_id] for player_id in self.participant_ids if players[player_id].has_ball]
            if self.retarget and len(self.beaten_ids) == 1 and loaded:
                new_target = self.pick_target(state, self.roster.opponent_beater_ids, self.midpoint(loaded), float('inf'))
                if new_target is not None:
                    self.logger.info("Ready go: beater %s beaten, next target %s", target.id, new_target.id)
                    self.target_id = new_target.id
                    return
            self.end(MoveStatus.SUCCESS, "target_beaten")
            return
        if self.own_loaded_count(state, self.participant_ids) == 0 and target.id not in self.throw_decider.pending_throws:
            self.end(MoveStatus.FAILURE, "out_of_dodgeballs")

    def step(self, ctx: StepContext) -> None:
        """Approach from both sides, one throw at a time; beaters that threw chase their dodgeballs."""
        state = self.logic.state
        process_action_logic = self.logic.process_action_logic
        beaters = [state.players[player_id] for player_id in self.participant_ids]
        target = state.players[self.target_id]
        spots = self.approach_spots(beaters, target)
        blockers = [player for player in self.opponent_beaters(loaded=False) if player.id != target.id]
        target_free = target.id not in self.throw_decider.pending_throws and not target.dodgeball_immunity
        for beater in beaters:
            if process_action_logic.is_charging_throw(beater.id):
                target_free = False
                continue # the aim and input are fixed
            if not beater.has_ball:
                thrown_ball = state.balls.get(self.thrown_ball_ids.get(beater.id))
                if thrown_ball is not None and thrown_ball.holder_id is None and thrown_ball.possession_team in (None, self.team):
                    self.chase_free_dodgeball(beater, thrown_ball)
                else:
                    self.default_beater_move(ctx, beater)
                continue
            self.steer_to(beater, spots[beater.id], blockers, self.evade_unloaded_beater_weight)
            if target_free and UtilityLogic._squared_distance(beater.position, target.position) <= self.squared_throw_distance:
                ball_id = beater.has_ball
                if self.throw_decider.throw_at(process_action_logic, beater, target):
                    self.thrown_ball_ids[beater.id] = ball_id
                    target_free = False
                    self.logger.info("Ready go: beater %s throws at beater %s", beater.id, target.id)
