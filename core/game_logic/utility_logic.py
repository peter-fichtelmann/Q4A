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

        players = list(self.state.players.values())
        n_players = len(players)
        balls = list(self.state.balls.values())
        n_balls = len(balls)

        # reset the squared distances to prevent stale data
        for player in players:
            self.state.squared_distances_player_player_dicts[player.id] = {}
        for ball in balls:
            self.state.squared_distances_ball_ball_dicts[ball.id] = {}
            self.state.squared_distances_ball_player_dicts[ball.id] = {}
        self.state.squared_distances_player_player = {}
        self.state.squared_distances_ball_player = {}

        for i in range(n_players - 1):
            player_1 = players[i]
            if player_1.is_knocked_out:
                continue # knocked out players do not interact with game
            for j in range(i + 1, n_players):
                player_2 = players[j]
                if player_2.is_knocked_out:
                    continue # knocked out players do not interact with game
                # Skip keeper-beater and chaser-beater combinations (any order)
                if ((player_1.role == PlayerRole.BEATER and player_2.role in (PlayerRole.KEEPER, PlayerRole.CHASER)) or
                    (player_2.role == PlayerRole.BEATER and player_1.role in (PlayerRole.KEEPER, PlayerRole.CHASER))):
                    continue
                # skip seeker-player combinations except for seeker-seeker
                if (player_1.role == PlayerRole.SEEKER and player_2.role != PlayerRole.SEEKER) or (player_2.role == PlayerRole.SEEKER and player_1.role != PlayerRole.SEEKER):
                    continue
                # Store squared distance for the pair
                squared_distance = self._squared_distance(player_1.position, player_2.position)
                if squared_distance <= self.state.min_squared_distance_player_player_calculation:
                    self.state.squared_distances_player_player_dicts[player_1.id][player_2.id] = squared_distance
                    self.state.squared_distances_player_player_dicts[player_2.id][player_1.id] = squared_distance

        for i in range(n_balls - 1):
            ball_1 = balls[i]
            # no filtering out dead volleyball because in check volleyball possesion keeper can pick up dead volleyball
            for j in range(i + 1, n_balls):
                ball_2 = balls[j]
                squared_distance = self._squared_distance(ball_1.position, ball_2.position)
                self.state.squared_distances_ball_ball_dicts[ball_1.id][ball_2.id] = squared_distance
                self.state.squared_distances_ball_ball_dicts[ball_2.id][ball_1.id] = squared_distance

        for player in players:
            if player.is_knocked_out:
                continue # knocked out players do not interact with game
            for ball in balls:
                # Skip beater-volleyball and seeker-volleyball combinations (any order) and seeker-dodgeball combinations when seekers not on pitch
                # no additional check in volleyball logic
                if (player.role == PlayerRole.BEATER and ball.ball_type == BallType.VOLLEYBALL):
                    continue
                if player.role == PlayerRole.SEEKER:
                    if not self.state.seeker_on_pitch:
                        continue
                    if ball.ball_type == BallType.VOLLEYBALL:
                        continue
                squared_distance = self._squared_distance(player.position, ball.position)
                # player_ball not needed
                # self.state.squared_distances_player_ball[player.id][ball.id] = squared_distance
                self.state.squared_distances_ball_player_dicts[ball.id][player.id] = squared_distance

        for player in players:
            self.state.squared_distances_player_player[player.id] = sorted(self.state.squared_distances_player_player_dicts[player.id].items(), key=itemgetter(1))
            # self.state.squared_distances_player_ball[player.id] = sorted(self.state.squared_distances_player_ball_dicts[player.id].items(), key=itemgetter(1))

        for ball in balls:
            # self.state.squared_distances_ball_ball[ball.id] = sorted(self.state.squared_distances_dicts[ball.id].items(), key=itemgetter(1))
            self.state.squared_distances_ball_player[ball.id] = sorted(self.state.squared_distances_ball_player_dicts[ball.id].items(), key=itemgetter(1))


    #     entities_list = list(list(self.state.players.values()) + list(self.state.balls.values()))
    #     for entity in entities_list:
    #         if entity.id not in self.state.squared_distances_dicts:
    #             self.state.squared_distances_dicts[entity.id] = {}
    #     for i, entity_1 in enumerate(entities_list):
    #         if i+1 == len(entities_list):
    #             break
    #         # If entity_1 is knocked out skip pairs involving it
    #         if hasattr(entity_1, 'is_knocked_out'):
    #             if entity_1.is_knocked_out:
    #                 continue

    #         for entity_2 in entities_list[i+1:]:
    #             # Skip pairs where entity_2 is knocked out
    #             if hasattr(entity_2, 'is_knocked_out'):
    #                 if entity_2.is_knocked_out:
    #                     continue
    #             # Skip keeper-beater and chaser-beater combinations (any order)
    #             if isinstance(entity_1, Player) and isinstance(entity_2, Player):
    #                 if ((entity_1.role == PlayerRole.BEATER and entity_2.role in (PlayerRole.KEEPER, PlayerRole.CHASER)) or
    #                     (entity_2.role == PlayerRole.BEATER and entity_1.role in (PlayerRole.KEEPER, PlayerRole.CHASER))):
    #                     continue
    #             # Skip beater-volleyball combinations (any order)
    #             if isinstance(entity_1, Player) and isinstance(entity_2, Ball):
    #                 if entity_1.role == PlayerRole.BEATER and entity_2.ball_type == BallType.VOLLEYBALL:
    #                     continue
    #             if isinstance(entity_2, Player) and isinstance(entity_1, Ball):
    #                 if entity_2.role == PlayerRole.BEATER and entity_1.ball_type == BallType.VOLLEYBALL:
    #                     continue
    #             # if isinstance(entity_2, Ball) and isinstance(entity_1, Ball): # Ball-Ball collisions checked in separate method
    #             #     continue

    #             # Store squared distance for the pair
    #             # self.state.squared_distances[(entity_1.id, entity_2.id)] = UtilityLogic._squared_distance(entity_1.position, entity_2.position)
    #             squared_distance = UtilityLogic._squared_distance(entity_1.position, entity_2.position)
    #             self.state.squared_distances_dicts[entity_1.id][entity_2.id] = squared_distance
    #             self.state.squared_distances_dicts[entity_2.id][entity_1.id] = squared_distance
    #             # Store or use the distance as needed
    #     for entity in entities_list:
    #         # sort the inner dict by distance ascending
    #         self.state.squared_distances[entity.id] = sorted(self.state.squared_distances_dicts[entity.id].items(), key=itemgetter(1))
    # # def _get_sorted_distances(self, entity_id: str) -> Tuple[str, float]:
    # #     """Return a dict mapping the other-entity id -> squared distance sorted nearest-first.
    # #     """

    # #     # The internal `self.state.squared_distances` stores distances keyed by a tuple
    # #     # of two entity ids (id1, id2). Filter entries that include `entity_id`,
    # #     # sort them by distance (ascending) and return a dict where keys are the
    # #     # other entity id and values are the squared distances.

    # #     # # Build a filtered dict of pair -> distance where the given entity_id is part of the pair
    # #     # pair_distances = {
    # #     #     pair: dist
    # #     #     for pair, dist in self.state.squared_distances.items()
    # #     #     if entity_id in pair
    # #     # }

    # #     # # Sort pairs by distance (nearest first). This produces a list of
    # #     # # ((id1, id2), distance) tuples.
    # #     # sorted_pairs = sorted(pair_distances.items(), key=lambda item: item[1])

    # #     # Convert to other_id -> distance mapping preserving the sorted order
    # #     # other_dict: dict = {}
    # #     # for (id1, id2), distance in sorted_pairs:
    # #     #     other_id = id2 if id1 == entity_id else id1
    # #     #     other_dict[other_id] = distance
    # #     sorted_tuples = sorted(self.state.squared_distances[entity_id].items(), key=itemgetter(1))
    # #     # other_dict: dict = {}
    # #     # for other_id, distance in sorted_tuples:
    # #     #     other_dict[other_id] = distance
    # #     # print(other_dict)
    # #     return sorted_tuples

    # # using math for faster operations square root operations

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