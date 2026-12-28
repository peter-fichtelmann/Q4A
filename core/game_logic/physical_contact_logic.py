"""Physical contact between players: body collisions and the effect of tackles on movement."""
from enum import Flag
import logging
from core.game_logic.utility_logic import UtilityLogic
from core.game_state import GameState
from core.entities import Vector2

BASE_LOGGER = logging.getLogger('quadball.game_logic')

class PhysicalContactLogic:
    """
    Resolves player-to-player collisions and stops the players of a tackle.

    Attributes:
        state: Shared GameState instance for player access.
        logger: Logger for contact events.
        tackling_ids: Ids of the players that tackled in the last tick.
        tackled_ids: Ids of the ball carriers that were tackled in the last tick.
    """

    def __init__(self, game_state: GameState, logger: logging.Logger | None = None):
        """
        Initialize collision handling.

        Args:
            game_state: The active GameState instance.
            logger: Logger to use; None for the default game logic logger.
        """
        self.state = game_state
        self.logger = logger or BASE_LOGGER
        # Tackles of the last tick, for the clients' tackle animation: ids of the players tackling
        # and of the ball carriers being tackled. The players' own lists are cleared every tick.
        self.tackling_ids: set[str] = set()
        self.tackled_ids: set[str] = set()

    def _enforce_tackle(self) -> None:
        """
        Enforce tackling effects on players: no movement when tackling or being tackled.

        Refills `tackling_ids` and `tackled_ids`, sets `is_tackled` of every player and clears
        their `tackling_player_ids`, so it has to run after everything that reads the
        tackles of this tick (e.g. the stalled volleyball check).
        """
        # TODO add player dependent tackle strength -> probability for enforcing tackle and stealing ball if close enough to steal
        self.tackling_ids.clear()
        self.tackled_ids.clear()
        for player in self.state.players.values():
            player.is_tackled = len(player.tackling_player_ids) > 0 and bool(player.has_ball)
            if len(player.tackling_player_ids) > 0:
                # only a player without a ball tackles, and only a ball carrier is tackled
                (self.tackled_ids if player.has_ball else self.tackling_ids).add(player.id)
                player.direction = Vector2(0, 0) # stop movement when being tackled or tackling
                player.velocity = Vector2(0, 0) # stop movement when being tackled or tackling
                player.tackling_player_ids = []

    def _check_player_collisions(self) -> None:
        """
        Detect and resolve collisions between players.

        When two active (non-knocked-out) players of any role overlap:
        - Separates their velocity components along and perpendicular to collision normal
        - Gives both the average of their velocity components along the collision line
        - Preserves each player's perpendicular (tangential) velocity

        So they push each other instead of bouncing off. Velocities stay unchanged
        when the two move apart or the one behind is the slower one.

        Also refills `in_contact_player_ids` of all players. Uses the squared
        distances stored in the game state, not freshly computed ones.
        """
        # TODO punish or prevent contact from behind (when enough velocity)
        # TODO prevent any contact with protected keeper

        players = self.state.players
        order = {}
        # reset in contact player ids from last update (in separate loop because in other loop attributes of other players set)
        for index, player in enumerate(players.values()):
            order[player.id] = index
            player.in_contact_player_ids = []
        for player_id, distances in self.state.squared_distances_player_player_dicts.items():
            player = players.get(player_id)
            if not distances or player is None or player.is_knocked_out:
                continue
            index = order[player_id]
            for other_id, distance in distances.items():
                if order.get(other_id, -1) < index:
                    continue # each pair once, from the first of the two; or removed since the distances were calculated
                other_player = players[other_id]
                if other_player.is_knocked_out:
                    continue
                collision_dist_sq = (player.radius + other_player.radius) ** 2
                if distance < collision_dist_sq:
                    # Collision occurred
                    player.in_contact_player_ids.append(other_player.id)
                    other_player.in_contact_player_ids.append(player.id)
                    UtilityLogic._resolve_elastic_entity_collisions(player, other_player)
