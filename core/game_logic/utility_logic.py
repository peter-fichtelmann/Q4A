"""Shared helpers of the game logic: squared distances of each tick, vector maths and player collision response."""
from core.game_state import GameState
from core.entities import Player, Ball, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType
from operator import itemgetter
import math
# from numba import jit

class UtilityLogic:
    """
    Provides shared utility calculations for game logic systems.

    Attributes:
        state: Shared GameState instance for entity lists and caches.
    """

    def __init__(self, game_state: GameState):
        """
        Initialize utility logic helpers.

        Args:
            game_state: The active GameState instance.
        """
        self.state = game_state

    def _calculate_distances(self) -> None:
        """
        Precompute squared distances between all relevant entity pairs.
        
        Builds two representations of entity distances in the GameState:
        1. Nested dicts for O(1) lookups between two specific entities: dict[str, dict[str, float]]
           (squared_distances_player_player_dicts, squared_distances_ball_ball_dicts, squared_distances_ball_player_dicts)
        2. Sorted lists of the other entities for each entity (nearest-first): dict[str, List[Tuple[str, float]]]
           (squared_distances_player_player, squared_distances_ball_player; none for ball-ball)

        The ball-player distances are keyed by the ball id.

        Skips distance calculations for:
        - Knocked out players
        - Keeper-Beater and Chaser-Beater pairs (no collision yet)
        - Pairs of a seeker and a player of another role
        - Beater-Volleyball and Seeker-Volleyball pairs (they don't interact with volleyball)
        - Seeker-Dodgeball pairs while the seekers are not on the pitch
        Player pairs farther apart than min_squared_distance_player_player_calculation are not stored.

        This precomputation enables efficient collision detection in subsequent methods.
        """

        state = self.state
        balls = list(state.balls.values())
        player_player = {player_id: {} for player_id in state.players}
        ball_ball = {ball.id: {} for ball in balls}
        ball_player = {ball.id: {} for ball in balls}

        # Only players of the same group can touch. Knocked out players do not interact with the game.
        # In the order of the players, as it decides between equal distances and in which order collisions are resolved.
        volleyball_players, beaters, seekers = [], [], []
        active_players = []
        for player in state.players.values():
            if player.is_knocked_out:
                continue
            role = player.role
            group = beaters if role == PlayerRole.BEATER else seekers if role == PlayerRole.SEEKER else volleyball_players
            position = player.position
            entry = (player.id, position.x, position.y)
            group.append(entry)
            active_players.append((entry, group))

        max_squared_distance = state.min_squared_distance_player_player_calculation
        for group in (volleyball_players, beaters, seekers):
            for i, (id_1, x, y) in enumerate(group):
                for id_2, x_2, y_2 in group[i + 1:]:
                    dx = x - x_2
                    dy = y - y_2
                    squared_distance = dx * dx + dy * dy
                    if squared_distance <= max_squared_distance:
                        player_player[id_1][id_2] = squared_distance
                        player_player[id_2][id_1] = squared_distance

        for i, ball_1 in enumerate(balls):
            # no filtering out dead volleyball because in check volleyball possesion keeper can pick up dead volleyball
            for ball_2 in balls[i + 1:]:
                squared_distance = self._squared_distance(ball_1.position, ball_2.position)
                ball_ball[ball_1.id][ball_2.id] = squared_distance
                ball_ball[ball_2.id][ball_1.id] = squared_distance

        volleyball_entries = [entry for entry, group in active_players if group is volleyball_players]
        dodgeball_entries = [entry for entry, group in active_players if group is not seekers or state.seeker_on_pitch]
        for ball in balls:
            x = ball.position.x
            y = ball.position.y
            distances = ball_player[ball.id]
            for player_id, player_x, player_y in volleyball_entries if ball.ball_type == BallType.VOLLEYBALL else dodgeball_entries:
                dx = player_x - x
                dy = player_y - y
                distances[player_id] = dx * dx + dy * dy

        state.squared_distances_player_player_dicts = player_player
        state.squared_distances_ball_ball_dicts = ball_ball
        state.squared_distances_ball_player_dicts = ball_player
        by_distance = itemgetter(1)
        state.squared_distances_player_player = {
            player_id: sorted(distances.items(), key=by_distance) for player_id, distances in player_player.items()
        }
        state.squared_distances_ball_player = {
            ball_id: sorted(distances.items(), key=by_distance) for ball_id, distances in ball_player.items()
        }

    @staticmethod
    def _distance(pos1: Vector2, pos2: Vector2) -> float:
        """
        Calculate Euclidean distance between two positions.
        
        Args:
            pos1: First position vector
            pos2: Second position vector
            
        Returns:
            The distance between the two positions
        """
        dx = pos1.x - pos2.x
        dy = pos1.y - pos2.y
        # hypot gets the square root of the sum of squares, more efficient than **0.5 and more accurate for large/small numbers
        return math.hypot(dx, dy)

    @staticmethod
    def _squared_distance(pos1: Vector2, pos2: Vector2) -> float:
        """
        Calculate squared Euclidean distance between two positions.
        
        Returns the squared distance (avoids expensive square root) for use in
        collision detection comparisons where only relative distances matter.
        
        Args:
            pos1: First position vector
            pos2: Second position vector
            
        Returns:
            The squared distance between the two positions
        """
        dx = pos1.x - pos2.x
        dy = pos1.y - pos2.y
        return dx**2 + dy**2
    
    @staticmethod
    def _magnitude(vector: Vector2) -> float:
        """Return Euclidean length of a 2D vector."""
        return math.hypot(vector.x, vector.y)
    
    @staticmethod
    def _magnitude_without_vector(value_1: float, value_2: float):
        """Return Euclidean length from two scalar components."""
        return math.hypot(value_1, value_2)
    
    @staticmethod
    def _squared_sum(value_1: float, value_2: float) -> float:
        """Return sum of squared scalar components."""
        return value_1**2 + value_2**2

    @staticmethod
    def _resolve_elastic_entity_collisions(entity, other_entity) -> None:
        """
        Resolve the collision of two touching entities (players or flag runner) by adjusting their velocities.

        Both get the mean of their velocity components along the connecting line and keep their own
        component perpendicular to it, so they push each other instead of bouncing off (not elastic
        despite the name). Nothing changes if they are at the same position or already separating.

        Args:
            entity: First entity, its velocity is modified
            other_entity: Second entity, its velocity is modified
        """
        normal = Vector2(
            other_entity.position.x - entity.position.x,
            other_entity.position.y - entity.position.y
        )
        normal_mag = UtilityLogic._magnitude(normal)
        if normal_mag == 0:
            return # avoid divide by zero
        normal.x /= normal_mag
        normal.y /= normal_mag
        dot_entity = entity.velocity.x * normal.x + entity.velocity.y * normal.y
        dot_other = other_entity.velocity.x * normal.x + other_entity.velocity.y * normal.y
        if dot_entity < 0 and dot_other > 0:
            return # both moving away from each other
        # split velcoity into contribution along connecting vector and perpendicular to it
        entity_velocity_along_normal = Vector2(normal.x * dot_entity, normal.y * dot_entity)
        entity_velocity_perpendicular = Vector2(
            entity.velocity.x - entity_velocity_along_normal.x,
            entity.velocity.y - entity_velocity_along_normal.y
        )
        other_velocity_along_normal = Vector2(normal.x * dot_other, normal.y * dot_other)
        other_velocity_perpendicular = Vector2(
            other_entity.velocity.x - other_velocity_along_normal.x,
            other_entity.velocity.y - other_velocity_along_normal.y
        )
        if dot_entity > 0 and dot_other > 0: # entity moves towards other entity
            mag_entity_vel_along_normal = UtilityLogic._magnitude(entity_velocity_along_normal)
            mag_other_vel_along_normal = UtilityLogic._magnitude(other_velocity_along_normal)
            if mag_entity_vel_along_normal < mag_other_vel_along_normal: # entity slower than other so no pushing
                return
        elif dot_entity < 0 and dot_other < 0: # other entity moves towards entity
            mag_entity_vel_along_normal = UtilityLogic._magnitude(entity_velocity_along_normal)
            mag_other_vel_along_normal = UtilityLogic._magnitude(other_velocity_along_normal)
            if mag_entity_vel_along_normal > mag_other_vel_along_normal: # other entity slower than entity so no pushing
                return
            # else both moving towards each other or one stationary
        combined_velocity_along_normal = Vector2(
            (entity_velocity_along_normal.x + other_velocity_along_normal.x) * 0.5,
            (entity_velocity_along_normal.y + other_velocity_along_normal.y) * 0.5
        )
        entity.velocity.x = combined_velocity_along_normal.x + entity_velocity_perpendicular.x
        entity.velocity.y = combined_velocity_along_normal.y + entity_velocity_perpendicular.y
        other_entity.velocity.x = combined_velocity_along_normal.x + other_velocity_perpendicular.x
        other_entity.velocity.y = combined_velocity_along_normal.y + other_velocity_perpendicular.y
        # TODO: deal with boundaries close to entitys

    # numba more useful if more complex calculations, more looping
    # @jit(fastmath=True, cache=True)
    # def _distance_numba(pos1_x: float, pos1_y: float, pos2_x: float, pos2_y: float) -> float:
    #     """Calculate Euclidean distance between two positions."""
    #     return ((pos1_x - pos2_x)**2 + (pos1_y - pos2_y)**2)**0.5
    
    # @jit(fastmath=True, cache=True)
    # def _squared_distance_numba(pos_1_x: float, pos_1_y: float, pos_2_x: float, pos_2_y: float) -> float:
    #     return (pos_1_x - pos_2_x)**2 + (pos_1_y - pos_2_y)**2

    # # numba about double as fast with square root than python if compiled before
    # @jit(fastmath=True, cache=True)
    # def _magnitude_numba(value_1: float, value_2: float) -> float:
    #     """Calculate magnitude of a vector."""
    #     return (value_1**2 + value_2**2)**0.5

    # @jit(fastmath=True, cache=True)
    # def _square_sum(value_1: float, value_2: float) -> float:
    #     return value_1**2 + value_2**2

    # @staticmethod
    # def _square_sum(value_1: float, value_2: float) -> float:
    #     return value_1**2 + value_2**2
    
    # def _magnitude_python(value_1: float, value_2: float) -> float:
    #     """Calculate magnitude of a vector."""
    #     return (value_1**2 + value_2**2)**0.5

        # @staticmethod
    # def _magnitude(vector: Vector2) -> float:
    #     """Calculate magnitude of a vector."""
    #     return UtilityLogic._square_sum(vector.x, vector.y)**0.5