"""Boundary part of GameLogic: pitch boundaries, own hoop blockage, inbounding and the free ways around protected players."""
import logging
import random
from core.game_logic.utility_logic import UtilityLogic
from core.game_state import GameState
from core.game_logic.penalty_logic import OUT_OF_BOUNDS
from core.entities import Player, Ball, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType
from typing import Optional

BASE_LOGGER = logging.getLogger('quadball.game_logic')

class BoundaryLogic:
    """
    Enforces play area boundaries, hoop blockage, and inbounding free ways.

    Attributes:
        state: Shared GameState instance used for boundary checks and entities.
    """

    def __init__(self, game_state: GameState, penalty_logic=None, logger: logging.Logger | None = None):
        """
        Initialize boundary rule handling.

        Args:
            game_state: The active GameState instance.
            penalty_logic: Optional PenaltyLogic dependency that announces the inbounding team.
            logger: Logger to use. If None, uses BASE_LOGGER.
        """
        self.state = game_state
        self.penalty_logic = penalty_logic
        self.logger = logger or BASE_LOGGER

    def _enforce_hoop_blockage(self) -> None:
        """
        Prevent chasers from getting too close to their own hoops (no goaltending).
        
        Chasers that stray too close to their team's hoop are moved in x to the nearest edge of
        the protected area and stopped, with their held ball. Players in contact are moved along.
        Only applies to non-knocked-out players who are not currently inbounding.

        Protected zone: hoop center ± (player_radius + volleyball_radius) in x,
        hoop center ± (hoop_radius + player_radius) in y
        """
        # Only for players which are not knocked out
        # if player in same team as hoop and within the protected zone
        # move x to the edge of the zone
        volleyball = self.state.volleyball
        for player in self.state.players.values():
            if player.role == PlayerRole.CHASER:
                for hoop in self.state.hoops.values():
                    if hoop.team == player.team:
                        if player.inbounding is None:
                            if not player.is_knocked_out: # knocked out players can reset
                                if player.team == self.state.team_0:
                                    if not (
                                        (player.position.x < hoop.position.x + player.radius + volleyball.radius) and (player.position.x > hoop.position.x - player.radius - volleyball.radius)
                                    ):
                                        continue # not close enough own hoops 
                                elif player.team == self.state.team_1:
                                    if not (
                                        (player.position.x > hoop.position.x - player.radius - volleyball.radius) and (player.position.x < hoop.position.x + player.radius + volleyball.radius)
                                    ):
                                        continue # not close enough own hoops
                                # Include the player radius, like the x margin does: a chaser
                                # blocks the hoop with their body, not just with their centre.
                                y_margin = hoop.radius + player.radius
                                if (player.position.y < hoop.position.y + y_margin) and (player.position.y > hoop.position.y - y_margin):
                                    # reset x position to outside hoop area
                                    if player.position.x < hoop.position.x:
                                        reset_vector = hoop.position.x - player.radius - volleyball.radius - player.position.x
                                        player.position.x = hoop.position.x - player.radius - volleyball.radius
                                    else:
                                        reset_vector = hoop.position.x + player.radius + volleyball.radius - player.position.x
                                        player.position.x = hoop.position.x + player.radius + volleyball.radius
                                    player.velocity.x = 0
                                    player.velocity.y = 0
                                    if player.has_ball:
                                        ball = self.state.get_ball(player.has_ball)
                                        if ball:
                                            ball.position.x = ball.position.x + reset_vector
                                            ball.velocity.x = 0
                                            ball.velocity.y = 0
                                    for contact_player_id in player.in_contact_player_ids:
                                        contact_player = self.state.players[contact_player_id]
                                        self._shift_player(contact_player, reset_vector, 0)
                                    break
                                # print(f'Player {player.id} blocked from going too close to own hoop')

    def _shift_player(self, player: Player, dx: float, dy: float) -> None:
        """Displace a player and carry a held ball along, so a push never leaves the ball behind."""
        player.position.x += dx
        player.position.y += dy
        if player.has_ball:
            ball = self.state.get_ball(player.has_ball)
            if ball is not None:
                ball.position.x += dx
                ball.position.y += dy

    def _enforce_pitch_boundaries(self) -> None:
        """
        Enforce pitch boundary constraints for all players and balls (not for the flag runner).

        Ensures no entity moves beyond the play area. When an entity exceeds boundaries:
        - Position is clamped to stay within bounds (accounting for entity radius)
        - Velocity is zeroed for balls, but not for players
        - Players in contact with a clamped player are moved by the same vector
        - Special handling for volleyball: Triggers inbounding procedure if out of bounds
        - Special handling for held volleyball: Drops ball and triggers inbounding
        - A keeper who just made the volleyball alive is stopped at the boundary and keeps it
          (GameState.boundary_protected_until)
        - With the rule OUT_OF_BOUNDS switched off (PenaltyLogic.disabled_rules) this goes for every
          volleyball carrier, and a loose volleyball just stops at the boundary
        
        This is called after all position updates to ensure physics doesn't
        push entities out of the play area.
        """        
        is_out_of_bounds_off = self.penalty_logic is not None and OUT_OF_BOUNDS in self.penalty_logic.disabled_rules
        # Check all entities
        for moving_entity in list(list(self.state.players.values()) + list(self.state.balls.values())):
            new_position_x = min(max(self.state.boundaries_x[0] + moving_entity.radius, moving_entity.position.x), self.state.boundaries_x[1] - moving_entity.radius)
            new_position_y = min(max(self.state.boundaries_y[0] + moving_entity.radius, moving_entity.position.y), self.state.boundaries_y[1] - moving_entity.radius)
            if new_position_x != moving_entity.position.x or new_position_y != moving_entity.position.y:
                # print('boundary enforcement for entity', moving_entity.id, new_position_x, moving_entity.position.x, new_position_y, moving_entity.position.y)
                if hasattr(moving_entity, "ball_type"):
                    # ball
                    # stop balls at boundary
                    # self.logger.debug(f"Ball {moving_entity.id} hit boundary at position ({moving_entity.position.x:.2f}, {moving_entity.position.y:.2f})")
                    moving_entity.velocity.x = 0
                    moving_entity.velocity.y = 0
                    if moving_entity.ball_type == BallType.VOLLEYBALL:
                        if moving_entity.holder_id is None and not is_out_of_bounds_off:
                            # volleyball going out of bounds only if not hold
                            self._start_inbounding_procedure()
                if hasattr(moving_entity, "has_ball"):
                    # player
                    if moving_entity.has_ball:
                        ball = self.state.get_ball(moving_entity.has_ball)
                        if ball.ball_type == BallType.VOLLEYBALL and (
                                is_out_of_bounds_off or self.state.game_time < self.state.boundary_protected_until.get(moving_entity.id, float('-inf'))):
                            # stop at the boundary like at a wall and take the held volleyball along
                            ball.position.x += new_position_x - moving_entity.position.x
                            ball.position.y += new_position_y - moving_entity.position.y
                            if new_position_x != moving_entity.position.x:
                                moving_entity.velocity.x = 0
                            if new_position_y != moving_entity.position.y:
                                moving_entity.velocity.y = 0
                        elif ball.ball_type == BallType.VOLLEYBALL:
                            # volleyball going out of bounds
                            self.logger.info("Volleyball going out of bounds at position where player out of bounds")
                            # Copy position values, don't share the same Vector2 object
                            ball.position.x = moving_entity.position.x
                            ball.position.y = moving_entity.position.y
                            moving_entity.has_ball = None
                            ball.holder_id = None
                            self._start_inbounding_procedure()

                    for contact_player_id in moving_entity.in_contact_player_ids:
                        reset_vector = Vector2(0, 0)
                        reset_vector.x = new_position_x - moving_entity.position.x
                        reset_vector.y = new_position_y - moving_entity.position.y
                        contact_player = self.state.players[contact_player_id]
                        self._shift_player(contact_player, reset_vector.x, reset_vector.y)
                moving_entity.position.x = new_position_x
                moving_entity.position.y = new_position_y

    
    def _start_inbounding_procedure(self):
        """
        Start the inbounding procedure when volleyball goes out of bounds.
        
        Selects the nearest opposing team player (chaser or keeper) to inbound the ball:
        - Player must not already be inbounding another ball
        - Player must not hold a ball
        - Player must not be knocked out
        - Player must be on the opposing team (not the volleyball's possession team)
        - Only chasers and keepers can inbound (beaters cannot)
        A dead volleyball is inbounded by the keeper of its possession team instead.
        Without an eligible player nothing happens.

        Once started:
        - Inbounder becomes immune to dodgeball hits
        - Volleyball holder is cleared (ball becomes free)
        - Inbounder must travel to the ball and bring it back into play
        """
        volleyball = self.state.volleyball
        if not volleyball:
            return
        elif volleyball.inbounder is not None:
            return  # Inbounding procedure already started
        elif volleyball.is_dead:
            # dead volleyball assign keeper of possession team as inbounder
            if volleyball.possession_team == self.state.team_0:
                keeper = self.state.keeper_team_0
            else:
                keeper = self.state.keeper_team_1
            if keeper is not None:
                self.logger.info("Inbounding procedure started by keeper %s for dead volleyball %s", keeper.id, volleyball.id)
                keeper.inbounding = volleyball.id
                volleyball.inbounder = keeper.id
                keeper.dodgeball_immunity = True
                if self.penalty_logic is not None:
                    self.penalty_logic.announce_inbounding(keeper.team)
            return
        # for other_id, distance in self._get_sorted_distances(volleyball.id).items():
        for other_id, distance in self.state.squared_distances_ball_player.get(volleyball.id, []):
            player = self.state.players[other_id]
            if player.team != volleyball.possession_team: # inbounding player other team
                if player.role == PlayerRole.CHASER or player.role == PlayerRole.KEEPER:
                    if player.inbounding is None:
                        if not player.has_ball:
                            if not player.is_knocked_out: # what happens if all chasers/keeper of team are knocked out?
                                self.logger.info("Inbounding procedure started by player %s for volleyball %s", player.id, volleyball.id)
                                player.inbounding = volleyball.id
                                player.dodgeball_immunity = True # chaser/keeper immune while inbounding
                                volleyball.inbounder = player.id
                                volleyball.holder_id = None
                                if self.penalty_logic is not None:
                                    self.penalty_logic.announce_inbounding(player.team)
                                break

    def _inbounding_free_way(self, dt: float) -> None:
        """
        Create and enforce a free zone around the inbounder and volleyball.
        
        Ensures other players (of both teams) cannot interfere with the inbounding player by:
        - Pushing nearby players away from the inbounder (priority), see _push_away
        - Pushing nearby players away from the volleyball (secondary)
        - Sidestepping players caught between inbounder and volleyball (deadlock)
        
        Free zone radius: 4× radius of the pushed player (centre to centre). Only players with
        calculated distances are pushed (UtilityLogic._calculate_distances), so no beaters.

        This allows the inbounder time and space to retrieve the ball without
        being immediately influenced by opponents.
        
        Args:
            dt: Delta game time since last frame in seconds
        """
        volleyball = self.state.volleyball
        if not volleyball:
            return
        elif volleyball.inbounder is None:
            return # volleyball not inbound procedure
        inbounding_player = self.state.get_player(volleyball.inbounder)
        if not inbounding_player:
            return
        
        # unit normals of the players pushed away from the inbounding player
        pushed_normals = {}

        # Check players too close to inbounding player
        for other_id, distance in self.state.squared_distances_player_player.get(inbounding_player.id, []):
            other_player = self.state.players.get(other_id)
            if other_player is None:
                continue
            if distance < (4 * (other_player.radius)) ** 2:
                normal = self._push_away(inbounding_player, other_player, 4 * other_player.radius, dt)
                if normal is not None:
                    pushed_normals[other_id] = normal
            else:
                break

        # Check players too close to volleyball (but prioritize moving away from inbounding player)
        for other_id, distance in self.state.squared_distances_ball_player.get(volleyball.id, []):
            if other_id != inbounding_player.id:
                other_player = self.state.players[other_id]
                if distance < (4 * (other_player.radius)) ** 2:
                    normal_existing = pushed_normals.get(other_id)
                    if normal_existing is None:
                        self._push_away(volleyball, other_player, 4 * other_player.radius, dt)
                        continue
                    normal = Vector2(other_player.position.x - volleyball.position.x, other_player.position.y - volleyball.position.y)
                    normal_mag = UtilityLogic._magnitude(normal)
                    if normal_mag == 0:
                        continue
                    cross = (normal.x * normal_existing.y - normal.y * normal_existing.x) / normal_mag
                    dot = normal.x * normal_existing.x + normal.y * normal_existing.y
                    if cross ** 2 < 0.15 and dot < 0:
                        # caught between inbounder and volleyball, the two pushes would cancel: step aside,
                        # to the side the player already is on so the direction stays the same from tick to tick
                        sign = (1 if cross > 0 else -1) if cross != 0 else random.choice([-1, 1])
                        side = Vector2(sign * normal_existing.y, sign * -normal_existing.x)
                        self._push_along(other_player, side, 0.5 * other_player.max_speed, dt)
                        self.logger.debug("Sidestep to avoid deadlock for player %s during inbounding free way", other_id)
                else:
                    break

    def _making_alive_keeper_free_way(self, dt: float) -> None:
        """
        Create a free way around the keeper when reviving a dead volleyball.

        Moves nearby chasers (both teams) and the opponent keeper away from the keeper to avoid
        immediate pressure during the dead-ball restart.

        Args:
            dt: Delta game time since last frame in seconds.
        """
        volleyball = self.state.volleyball
        if not volleyball:
            return
        if not volleyball.is_dead:
            return  # Volleyball not dead, no free way needed
        keeper = None
        players = self.state.players.values()
        for player in players:
            if player.role == PlayerRole.KEEPER and player.team == volleyball.possession_team:
                keeper = player
                break
        if keeper is None:
            return
        # Check players too close to keeper
        # for other_id, distance in self._get_sorted_distances(keeper.id).items():
        for other_id, distance in self.state.squared_distances_player_player.get(keeper.id, []):
            other_player = self.state.players.get(other_id)
            if other_player is None:
                continue
            if distance < (4 * (other_player.radius)) ** 2:
                self._push_away(keeper, other_player, 4 * other_player.radius, dt)
            else:
                break

    def _claiming_beater_free_way(self, dt: float) -> None:
        """
        Create a free way around a beater claiming the third dodgeball.

        Moves nearby other beaters (both teams) away from the claiming beater so
        the claim to the third dodgeball cannot be blocked.

        Args:
            dt: Delta game time since last frame in seconds.
        """
        claiming_beater = None
        for player in self.state.players.values():
            if player.is_claiming:
                claiming_beater = player
                break
        if claiming_beater is None:
            return
        for other_id, distance in self.state.squared_distances_player_player.get(claiming_beater.id, []):
            other_player = self.state.players.get(other_id)
            if other_player is None:
                continue
            if distance < (4 * (other_player.radius)) ** 2:
                if other_player.role != PlayerRole.BEATER or other_player.is_knocked_out:
                    continue
                self._push_away(claiming_beater, other_player, 4 * other_player.radius, dt)
            else:
                break


    def _push_away(self, move_free_entity, move_away_entity: Player, zone_radius: float, dt: float) -> Optional[Vector2]:
        """
        Push a player out of the free zone around another entity, through its velocity.

        The outward speed grows with the depth inside the zone: zero at the zone edge and
        the player's max speed from half the zone radius inwards. A player at the edge only
        stops approaching, nobody is shoved at full speed for touching the zone, and a
        player walking into it settles at its edge instead of bouncing in and out. As the
        push sets the velocity (not only the position), the sent velocity matches the
        motion and clients extrapolate it smoothly instead of snapping every update.

        Args:
            move_free_entity: The entity creating the free zone (inbounder/keeper/claiming beater/volleyball)
            move_away_entity: The player that needs to move away
            zone_radius: Radius of the free zone around move_free_entity (centre to centre)
            dt: Delta game time since last frame in seconds

        Returns:
            The unit normal from the free entity to the player, or None if the player is
            outside the zone or both are at the same position.
        """
        normal = Vector2(
            move_away_entity.position.x - move_free_entity.position.x,
            move_away_entity.position.y - move_free_entity.position.y
        )
        normal_mag = UtilityLogic._magnitude(normal)
        if normal_mag == 0:
            self.logger.warning("Zero normal magnitude in free way (entities at same position)")
            return None
        if normal_mag >= zone_radius:
            return None
        normal.x /= normal_mag
        normal.y /= normal_mag
        depth_ratio = min(1.0, (zone_radius - normal_mag) / (0.5 * zone_radius))
        self._push_along(move_away_entity, normal, depth_ratio * move_away_entity.max_speed, dt)
        return normal

    def _push_along(self, player: Player, direction: Vector2, speed: float, dt: float) -> None:
        """
        Raise the player's velocity along a unit direction to at least speed.

        Positions are already integrated this tick, so the player is also shifted by the
        velocity change times dt, as if it had moved with the new velocity all tick.
        """
        velocity_along = player.velocity.x * direction.x + player.velocity.y * direction.y
        if velocity_along >= speed:
            return # already moving away fast enough
        delta = speed - velocity_along
        player.velocity.x += direction.x * delta
        player.velocity.y += direction.y * delta
        self._shift_player(player, direction.x * delta * dt, direction.y * delta * dt)

    # def _move_away(self, move_free_entity, move_away_entity, dt: float, move_away_speed: float) -> None:
    #     """
    #     Legacy method - applies movement directly to an entity.
        
    #     Wrapper around _calculate_move_away_vector that directly modifies the entity's
    #     position. Deprecated in favor of collecting moves and applying them atomically.
        
    #     Args:
    #         move_free_entity: The entity creating the free zone
    #         move_away_entity: The entity that needs to move away
    #         dt: Delta time since last frame in seconds
    #         move_away_speed: Maximum speed to move away at
    #     """
    #     move_vector = self._calculate_move_away_vector(move_free_entity, move_away_entity, dt, move_away_speed)
    #     if move_vector is not None:
    #         move_away_entity.position.x += move_vector.x
    #         move_away_entity.position.y += move_vector.y         

