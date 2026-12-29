"""Movement part of GameLogic: velocities and positions of players and balls, keeper immunity and ball collisions."""
import logging
from typing import Tuple
from core.game_logic.utility_logic import UtilityLogic
from core.game_logic.process_action_logic import ProcessActionLogic
from core.game_state import GameState
from core.entities import Player, Ball, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType

BASE_LOGGER = logging.getLogger('quadball.game_logic')

class BasicLogic:
    """
    Handles baseline movement, velocity updates, and ball collisions.

    Attributes:
        state: Shared GameState instance for entity access and configuration.
        penalty_logic: Optional PenaltyLogic, only needed to find another receiver for a ball in turnover.
    """

    def __init__(self, game_state: GameState, penalty_logic=None, logger: logging.Logger | None = None):
        """
        Initialize the basic movement and physics logic.

        Args:
            game_state: The active GameState instance.
            penalty_logic: Optional PenaltyLogic dependency for turnovers.
            logger: Logger to use. If None, uses BASE_LOGGER.
        """
        self.state = game_state
        self.penalty_logic = penalty_logic
        self.logger = logger or BASE_LOGGER

    def update_player_velocity(self, player: Player, dt: float, is_steered_by_rules: bool = False):
        """Integrate one player's velocity from input direction and movement parameters.

        The method normalizes oversized direction vectors, zeroes those shorter than min_dir,
        applies acceleration and deceleration, caps top speed, and stops a player without
        input who is slower than min_speed. While the player moves, `facing` follows the velocity.
        It also clears knockout state once a knocked-out player reaches the team's center hoop
        (their direction must be the vector to it, as set by update_player_velocities).

        Args:
            player: The player whose velocity is updated.
            dt: Delta game time since last frame in seconds.
            is_steered_by_rules: Whether the direction is the vector to a target set by the game instead of the
                player's own input. The dead zone min_dir is for stick input only: applied to such a vector, it
                would stop human players just before the target (e.g. off stick 0.5 to 0.6 m from their hoop).
        """
        min_dir = 0 if is_steered_by_rules else player.min_dir
        # norm player.direction
        mag_dir = UtilityLogic._magnitude(player.direction)
        # on stick reset check before direction norm
        if player.is_knocked_out and (mag_dir < player.radius + self.state.hoops[f'hoop_{player.team}_center'].thickness):
            player.is_knocked_out = False
            self.logger.info("Player %s has recovered from knockout", player.id)
        if mag_dir > 1:
            player.direction.x /= mag_dir
            player.direction.y /= mag_dir
        elif mag_dir < min_dir:
            player.direction.x = 0
            player.direction.y = 0
        player.velocity.x = player.velocity.x + ( - player.deacceleration_rate * player.velocity.x + player.direction.x * player.acceleration) * dt
        player.velocity.y = player.velocity.y + ( - player.deacceleration_rate * player.velocity.y + player.direction.y * player.acceleration) * dt
        
        # Cap speed
        speed = UtilityLogic._magnitude(player.velocity)
        if speed > player.max_speed:
            scale = player.max_speed / speed
            player.velocity.x *= scale
            player.velocity.y *= scale
        elif (speed < player.min_speed) and (mag_dir < min_dir):
            player.velocity.x = 0
            player.velocity.y = 0
            speed = 0
        if speed > 1e-6:
            player.facing.x = player.velocity.x / min(speed, player.max_speed)
            player.facing.y = player.velocity.y / min(speed, player.max_speed)
        # print('speed', (player.velocity.x**2 + player.velocity.y**2) ** 0.5)

    def update_player_velocities(self, dt: float) -> None:
        """
        Update player velocities based on their current direction and role.
        
        Handles special behaviors which replace the player's own direction input:
        - Knocked out players moving toward their team's center hoop for recovery
        - Claiming beaters running to the third dodgeball (the claim ends once it is no longer theirs to claim
          or they hold a ball)
        - Keeper with a dead volleyball getting the ball and carrying it toward their own half
        - Inbounding players pursuing the ball; reaching it ends the inbounding and their immunity
        All other players accelerate/decelerate based on their direction input.

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        volleyball = self.state.volleyball
        for player in self.state.players.values():
            # Update player velocity based on direction and current state
            is_steered_by_rules = False
            if player.is_knocked_out:
                is_steered_by_rules = True
                player.direction.x = self.state.hoops[f'hoop_{player.team}_center'].position.x - player.position.x
                player.direction.y = self.state.hoops[f'hoop_{player.team}_center'].position.y - player.position.y
            elif player.is_claiming:
                # claiming beater runs to the third dodgeball until picked up or no third dodgeball anymore
                third_dodgeball = self.state.balls.get(self.state.third_dodgeball) if self.state.third_dodgeball is not None else None
                if third_dodgeball is None or player.team != self.state.third_dodgeball_team or player.has_ball:
                    ProcessActionLogic.end_claim(player)
                else:
                    is_steered_by_rules = True
                    player.direction.x = third_dodgeball.position.x - player.position.x
                    player.direction.y = third_dodgeball.position.y - player.position.y
            elif volleyball is not None:
                if volleyball.is_dead:
                    if volleyball.possession_team == player.team and player.role == PlayerRole.KEEPER:
                        is_steered_by_rules = True
                        if volleyball.holder_id is None:
                            player.direction.x = volleyball.position.x - player.position.x
                            player.direction.y = volleyball.position.y - player.position.y
                        else:
                            # fastest way back to midline
                            if player.team == self.state.team_0: 
                                player.direction.x = -1
                            else:
                                player.direction.x = 1
                            player.direction.y = 0
            if player.inbounding is not None: # inbounding
                # keeper with dead volleyball could be assigned to inbound while being knocked out
                if not player.is_knocked_out: 
                    is_steered_by_rules = True
                    ball = self.state.balls[player.inbounding]
                    squared_distance_to_ball = UtilityLogic._squared_distance(player.position, ball.position)
                    if squared_distance_to_ball > (player.radius + ball.radius) ** 2:
                        # not reached ball during inbounding
                        player.direction.x = ball.position.x - player.position.x
                        player.direction.y = ball.position.y - player.position.y
                    else:
                        # perpendicular inbounding direction or 45 degree angle away from boundary if on corner
                        player.direction.x = 0
                        player.direction.y = 0
                        if ball.position.x <= self.state.boundaries_x[0] + player.radius: # left boundary
                            player.direction.x += 1
                        elif ball.position.x >= self.state.boundaries_x[1] - player.radius: # right boundary
                            player.direction.x -= 1
                        if ball.position.y <= self.state.boundaries_y[0] + player.radius: # bottom boundary
                            player.direction.y += 1
                        elif ball.position.y >= self.state.boundaries_y[1] - player.radius: # top boundary
                            player.direction.y -= 1
                        self.logger.debug("Inbounding direction: (%s, %s)", player.direction.x, player.direction.y)
                        player.velocity.x = 0
                        player.velocity.y = 0
                        ball.inbounder = None
                        player.inbounding = None
                        # no worries with setting keeper to false because can be set true before Dodgeball checks again by keeper powers
                        player.dodgeball_immunity = False
                        self.logger.info("Inbounding procedure ended by ball re-entering pitch")
            self.update_player_velocity(player, dt, is_steered_by_rules)

    def check_keeper_special_powers(self):
        """
        Update keeper dodgeball immunity from keeper-zone, inbounding and dead-volleyball rules.

        A keeper is immune while inside their own keeper zone and while designated to inbound
        the volleyball, and the keeper of the possession team is also immune while the
        volleyball is dead. Otherwise the immunity is removed.
        """
        keeper_0 = self.state.keeper_team_0
        keeper_1 = self.state.keeper_team_1
        if keeper_0 is not None:
            keeper_0.dodgeball_immunity = keeper_0.inbounding is not None or self.state.is_in_own_keeper_zone(keeper_0)
        if keeper_1 is not None:
            keeper_1.dodgeball_immunity = keeper_1.inbounding is not None or self.state.is_in_own_keeper_zone(keeper_1)
        volleyball = self.state.volleyball
        if volleyball is not None:
            if volleyball.is_dead:
                if volleyball.possession_team == self.state.team_0 and keeper_0 is not None:
                    keeper_0.dodgeball_immunity = True
                elif volleyball.possession_team == self.state.team_1 and keeper_1 is not None:
                    keeper_1.dodgeball_immunity = True


    def get_free_ball_velocity(self, ball: Ball, dt: float) -> Tuple[float, float]:
        """Return the (x, y) velocity of a free ball after dt game seconds of friction. Does not change the ball."""
        velocity_x = ball.velocity.x - ball.deacceleration_rate * ball.velocity.x * dt
        velocity_y = ball.velocity.y - ball.deacceleration_rate * ball.velocity.y * dt
        return velocity_x, velocity_y

    def update_ball_velocities(self, dt: float) -> None:
        """
        Update ball velocities based on turnover, friction or holder's movement.

        If a ball is in turnover:
            - It flies straight to the designated player, at most with their throw velocity
            - If that player is gone or knocked out, another receiver is designated
        If a ball is not held:
            - Apply deceleration to simulate friction/air resistance
            - A dodgeball slower than its dead_velocity_threshold becomes dead (no possession team)
        If a ball is held by a player:
            - Ball velocity matches the holder's velocity exactly
        
        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        for ball in self.state.balls.values():
            if ball.turnover_to_player is not None:
                self.logger.debug("Ball turnover to player velocity: %s", ball.turnover_to_player)
                player = self.state.players.get(ball.turnover_to_player)
                # reset turnover to other eligible player if player unavailable
                if player is None:
                    self.penalty_logic._designate_turnover(ball)
                elif player.is_knocked_out:
                    self.penalty_logic._designate_turnover(ball)
                player = self.state.players.get(ball.turnover_to_player)
                if player is not None:
                    if not player.is_knocked_out:
                        ball.velocity.x = player.position.x - ball.position.x
                        ball.velocity.y = player.position.y - ball.position.y
                        mag_dir = UtilityLogic._magnitude(ball.velocity)
                        if mag_dir > player.throw_velocity:
                            ball.velocity.x = ball.velocity.x / mag_dir * player.throw_velocity
                            ball.velocity.y = ball.velocity.y / mag_dir * player.throw_velocity  
            elif ball.holder_id is None:
                # Free balls experience friction/deceleration
                ball.velocity.x, ball.velocity.y = self.get_free_ball_velocity(ball, dt)
                # if dodgeball below threshold then dead
                if ball.ball_type == BallType.DODGEBALL:
                    squared_velocity_mag = UtilityLogic._squared_sum(ball.velocity.x, ball.velocity.y)
                    if squared_velocity_mag < ball.dead_velocity_threshold **2:
                        ball.possession_team = None                    
            else:
                # Held balls move with the player holding them
                holder = self.state.get_player(ball.holder_id)
                if holder:
                    ball.velocity.x = holder.velocity.x
                    ball.velocity.y = holder.velocity.y

    def get_update_position(self, entity: object, dt: float) -> Tuple[float, float]:
        """Return the (x, y) position of a player or ball after moving dt game seconds. Does not change the entity."""
        return entity.position.x + entity.velocity.x * dt, entity.position.y + entity.velocity.y * dt

    def update_positions(self, dt: float) -> None:
        """
        Update positions of players and balls based on their velocities.

        Stores the old positions in previous_position and counts down the catch cooldowns.

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        for player in self.state.players.values():
            player.previous_position.x = player.position.x
            player.previous_position.y = player.position.y
            player.position.x, player.position.y = self.get_update_position(player, dt)
            # print(f'Player {player.id} position: {player.position.x}, {player.position.y}')
            if player.catch_cooldown > dt:
                player.catch_cooldown -= dt
            else:
                player.catch_cooldown = 0.0
        
        for ball in self.state.balls.values():
            ball.previous_position.x = ball.position.x
            ball.previous_position.y = ball.position.y
            ball.position.x, ball.position.y = self.get_update_position(ball, dt)
            
    
    @staticmethod
    def _mark_defender_deflection(ball_1: Ball, ball_2: Ball) -> None:
        """A volleyball deflected by a dodgeball of the defending team cannot be reset until picked up again."""
        for volleyball, dodgeball in ((ball_1, ball_2), (ball_2, ball_1)):
            if volleyball.ball_type == BallType.VOLLEYBALL and dodgeball.ball_type == BallType.DODGEBALL:
                if dodgeball.possession_team is not None and dodgeball.possession_team != volleyball.drive.team:
                    volleyball.drive.is_loose_exempt = True

    def _check_ball_collisions(self):
        """
        Detect and resolve collisions between balls.

        Only processes collisions between free (unheld) balls which are not in turnover
        and not a dead volleyball. When two balls collide, their velocities are reflected
        at the collision normal and the balls swap their speeds, without any loss.
        
        Handles edge cases:
        - One stationary ball: Transfers moving ball's velocity to stationary one
        - Both stationary: No collision processing (prevents unnecessary computation)
        - Zero collision normal: Skips to avoid division by zero
        """
        # Check if balls are close enough to other balls to collide
        balls = list(self.state.balls.values())
        n_balls = len(balls)
        for i, ball_1 in enumerate(balls):
            if ball_1.ball_type == BallType.VOLLEYBALL:
                if ball_1.is_dead:
                    continue # dead volleyball does not collide
            if ball_1.turnover_to_player is not None:
                continue # balls in turnover do not collide
            if ball_1.holder_id is not None:
                continue # only check free balls
            for j in range(i + 1, n_balls):
                ball_2 = balls[j]
                if ball_2.ball_type == BallType.VOLLEYBALL:
                    if ball_2.is_dead:
                        continue # dead volleyball does not collide
                if ball_2.turnover_to_player is not None:
                    continue # balls in turnover do not collide
                if ball_2.holder_id is not None:
                    continue # only check free balls
                # dist_sq = GameLogic._squared_distance(ball_1.position, ball_2.position)
                dist_sq = self.state.squared_distances_ball_ball_dicts[ball_1.id][ball_2.id]
                collision_dist_sq = (ball_1.radius + ball_2.radius) ** 2
                if dist_sq < collision_dist_sq:
                    # Collision occurred
                    self._mark_defender_deflection(ball_1, ball_2)
                    ball_1_velocity_mag = UtilityLogic._magnitude(ball_1.velocity)
                    ball_2_velocity_mag = UtilityLogic._magnitude(ball_2.velocity)
                    if ball_1_velocity_mag == 0 and ball_2_velocity_mag == 0:
                        continue # avoid divide by zero
                    if ball_1_velocity_mag == 0:
                        ball_1.velocity.x = ball_2.velocity.x
                        ball_1.velocity.y = ball_2.velocity.y
                        ball_2.velocity.x = 0
                        ball_2.velocity.y = 0
                        continue
                    if ball_2_velocity_mag == 0:
                        ball_2.velocity.x = ball_1.velocity.x
                        ball_2.velocity.y = ball_1.velocity.y
                        ball_1.velocity.x = 0
                        ball_1.velocity.y = 0
                        continue # avoid divide by zero
                    normal = Vector2(
                        ball_2.position.x - ball_1.position.x,
                        ball_2.position.y - ball_1.position.y
                    )
                    normal_mag = UtilityLogic._magnitude(normal)
                    if normal_mag == 0:
                        continue # avoid divide by zero
                    normal.x /= normal_mag
                    normal.y /= normal_mag
                    # Reflect velocities
                    ball_1.velocity = ball_1.velocity.reflect(normal)
                    ball_2.velocity = ball_2.velocity.reflect(Vector2(-normal.x, -normal.y))
                    mag_velocity_ratio = ball_1_velocity_mag / ball_2_velocity_mag
                    ball_1.velocity.x *= 1 / mag_velocity_ratio
                    ball_1.velocity.y *= 1 / mag_velocity_ratio
                    ball_2.velocity.x *= mag_velocity_ratio
                    ball_2.velocity.y *= mag_velocity_ratio
                    self.logger.debug("Ball %s collided with Ball %s", ball_1.id, ball_2.id)
