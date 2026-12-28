"""Short-term prediction of the seekers at the flag runner, for beats on them and past them."""
import math
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

from config import Config
from core.entities import Player, PlayerRole, Vector2
from core.game_logic.flag_runner_logic import FlagRunnerLogic
from core.game_logic.utility_logic import UtilityLogic
from computer_player.computer_player_utility.kinematics import TICK_DT, decay_table, player_position_at


CLEAR_THROW_OFFSETS = (0.0, 0.2, -0.2, 0.4, -0.4) # m beside the middle of the target, tried in this order to get past the own seeker
CLEAR_THROW_MARGIN = 0.1 # m; the own seeker is in the way if predicted to come this close to the dodgeball (+ radii)


class SeekerDuel:
    """
    Predicted positions of the flag runner and the seekers on stick, assuming that a seeker close to the flag runner
    keeps chasing it.

    Seekers circle around the flag runner, so where they run right now says little about where they are when a
    dodgeball arrives. A seeker within Config.SEEKER_DUEL_DISTANCE of the flag runner is therefore steered at the flag
    runner in every predicted tick. A seeker farther away may do anything, so it keeps its stick input like every
    other player in the predictions. The flag runner moves by its own rule without the random part, and
    all of them push each other as in the game.

    The ticks are simulated only as far as they are asked for.
    """
    def __init__(self, state):
        """Start from the current positions in the game `state`, which is not changed. Use `at_flag` to get one."""
        self.state = state
        self.flag_runner = self._copy(state.flag_runner)
        # its fatigue and its zone now, they hardly change within a prediction
        stamina = FlagRunnerLogic.stamina(state)
        self.flag_runner.max_speed *= stamina
        self.flag_runner.acceleration *= stamina
        self.zone = FlagRunnerLogic.zone(state)
        seekers = [player for player in state.players.values() if player.role == PlayerRole.SEEKER and not player.is_knocked_out]
        self.seekers = [self._copy(seeker) for seeker in seekers]
        self.chasing = {seeker.id: self.is_close(state, seeker) for seeker in seekers}
        self.paths: Dict[str, List[Tuple[float, float]]] = {
            entity.id: [(entity.position.x, entity.position.y)] for entity in [self.flag_runner, *self.seekers]}

    @staticmethod
    def is_close(state, player: Player) -> bool:
        """Whether `player` is a seeker on stick close enough to the flag runner to be expected to chase it."""
        return (player.role == PlayerRole.SEEKER and not player.is_knocked_out
                and state.seeker_on_pitch and state.flag_runner_on_pitch and state.flag_runner is not None
                and UtilityLogic._squared_distance(player.position, state.flag_runner.position) <= Config.SEEKER_DUEL_DISTANCE ** 2)

    @classmethod
    def at_flag(cls, state, player: Player) -> Optional['SeekerDuel']:
        """The duel `player` is part of, None if it is no seeker close to the flag runner (or with the legacy motion model)."""
        if state is None or Config.MOTION_MODEL != "analytic" or not cls.is_close(state, player):
            return None
        return cls(state)

    def position_at(self, entity_id: str, n: float) -> Tuple[float, float]:
        """Predicted position of a seeker or the flag runner after n (possibly fractional) ticks."""
        path = self.paths[entity_id]
        low = int(n)
        while len(path) <= low + 1:
            self._tick()
        (x0, y0), (x1, y1) = path[low], path[low + 1]
        return x0 + (x1 - x0) * (n - low), y0 + (y1 - y0) * (n - low)

    def clear_throw(self, team: int, target: Player, origin: Vector2, velocity: Vector2, ball, release_tick: int = 0) -> Optional[Vector2]:
        """
        `velocity` of a dodgeball aimed at the seeker `target`, turned a little (CLEAR_THROW_OFFSETS) if the seeker of the throwing
        `team` would reflect it on the way, None if it still would. The throw leaves `origin` in `release_tick` ticks.
        The flag runner is no obstacle, dodgeballs do not touch it.
        """
        own_seekers = [seeker for seeker in self.seekers if seeker.team == team and seeker.id != target.id]
        if not own_seekers:
            return velocity
        distance = math.hypot(target.position.x - origin.x, target.position.y - origin.y)
        for offset in CLEAR_THROW_OFFSETS:
            angle = math.atan2(offset, distance)
            cos, sin = math.cos(angle), math.sin(angle)
            turned = Vector2(velocity.x * cos - velocity.y * sin, velocity.x * sin + velocity.y * cos) if offset else velocity
            if not any(self._reflects(seeker, target, origin, turned, ball, release_tick) for seeker in own_seekers):
                return turned
        return None

    def _reflects(self, seeker, target: Player, origin: Vector2, velocity: Vector2, ball, release_tick: int) -> bool:
        """Whether `seeker` touches the dodgeball (+ CLEAR_THROW_MARGIN) at a tick before it hits or passes `target`."""
        speed = math.hypot(velocity.x, velocity.y)
        if speed == 0:
            return False
        ux, uy = velocity.x / speed, velocity.y / speed
        table = decay_table(Config.BALL_DEACCELERATION_RATE)
        radius = ball.radius if ball is not None else Config.DODGEBALL_RADIUS
        for tick in range(1, table.max_ticks):
            travelled = speed * table.tau[tick]
            ball_x, ball_y = origin.x + ux * travelled, origin.y + uy * travelled
            x, y = self.position_at(seeker.id, release_tick + tick)
            if math.hypot(x - ball_x, y - ball_y) < seeker.radius + radius + CLEAR_THROW_MARGIN:
                return True
            target_x, target_y = self.position_at(target.id, release_tick + tick)
            dx, dy = target_x - ball_x, target_y - ball_y
            if dx * ux + dy * uy <= 0 or math.hypot(dx, dy) < target.radius + radius:
                return False
        return False

    @staticmethod
    def _copy(entity) -> SimpleNamespace:
        copied = SimpleNamespace(**vars(entity))
        copied.position, copied.velocity, copied.direction = entity.position.copy(), entity.velocity.copy(), entity.direction.copy()
        return copied

    def _tick(self) -> None:
        """One game tick, in the order of GameLogic.update: directions, velocities, contacts, positions."""
        runner = self.flag_runner
        runner.direction = FlagRunnerLogic.steering(self.state, runner, self.seekers, TICK_DT)
        for seeker in self.seekers:
            if self.chasing[seeker.id]:
                seeker.direction = Vector2(runner.position.x - seeker.position.x, runner.position.y - seeker.position.y)
        entities = [runner, *self.seekers]
        for entity in entities:
            direction, velocity = entity.direction, entity.velocity
            magnitude = math.hypot(direction.x, direction.y)
            scale = 0.0 if magnitude < entity.min_dir and not self.chasing.get(entity.id) else 1.0 / max(magnitude, 1.0)
            velocity.x += (direction.x * scale * entity.acceleration - entity.deacceleration_rate * velocity.x) * TICK_DT
            velocity.y += (direction.y * scale * entity.acceleration - entity.deacceleration_rate * velocity.y) * TICK_DT
            speed = math.hypot(velocity.x, velocity.y)
            if speed > entity.max_speed:
                velocity.x *= entity.max_speed / speed
                velocity.y *= entity.max_speed / speed
        for i, entity in enumerate(self.seekers):
            for other in [runner, *self.seekers[i + 1:]]:
                if UtilityLogic._squared_distance(entity.position, other.position) < (entity.radius + other.radius) ** 2:
                    UtilityLogic._resolve_elastic_entity_collisions(entity, other)
        FlagRunnerLogic.hold_in_zone(self.zone, runner, TICK_DT)
        for entity in entities:
            entity.position.x += entity.velocity.x * TICK_DT
            entity.position.y += entity.velocity.y * TICK_DT
            self.paths[entity.id].append((entity.position.x, entity.position.y))
