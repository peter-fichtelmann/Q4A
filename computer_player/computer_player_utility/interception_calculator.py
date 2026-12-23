"""
Estimates of who can intercept a ball or player and when. Shared by the possession prediction, the shot and
pass checks, the dodgeball assignment, the moves and the throw assist of human players.
"""
import math
from typing import Dict, Optional, List, Tuple

from config import Config
from core.entities import Hoop, Vector2
from core.game_logic.utility_logic import UtilityLogic
from core.game_logic.game_logic import GameLogic
from computer_player.computer_player_utility.kinematics import (
    TICK_DT, decay_table, first_interception_tick, player_state_at, terminal_speed
)

class InterceptionCalculator:
    """
    This class implements methods to calculate if players can intercept a moving entity.

    It is the successor of the legacy method where interception was estimated
    more exactly via expensive step simulations.

    This class provides methods that are less accurate but much faster.

    There are 2 approaches:
    1) beam angle estimation:
        Assumes a linear beam from the moving entity towards its target (a thrown ball, or a player running at a hoop).
        Assumes the moving entity and players move with constant speed.
        Calculates the angle between the moving entity-target vector and the moving entity-player vectors.
        If the angle is small enough, the player is in the beam and can potentially intercept.
    2) line interception:
        Assumes moving entity and players move with constant speed (max speed for players).
        In contrast to 1), the players can be faster.
        Sympy solved a linear equation system to find the player's velocity direction to intercept optimally and the time needed.
        It resulted in a long term, but is still quite fast to solve.
        With motion_model "analytic", the exact closed-form tick motion (kinematics.py) replaces the
        constant-velocity assumptions: ball decay, player acceleration and current player velocity.
        On it build the time margins of shots and passes (`throw_time_margin`).
    """
    def __init__(self, logic: GameLogic, motion_model: Optional[str] = None, charge_unaware_ticks: Optional[int] = None):
        """
        Keep a reference to game state for player kinematics and lookups (motion_model defaults to Config.MOTION_MODEL).

        charge_unaware_ticks: ticks at the start of a charged throw during which the players keep their stick input
        before they go for the ball (None: until the release, as nobody sees a throw being charged; 0: they react at once).
        """
        self.logic = logic
        self.motion_model = Config.MOTION_MODEL if motion_model is None else motion_model
        self.charge_unaware_ticks = charge_unaware_ticks
    
    def beam_cosine_angle(self,
                moving_entity: object,
                intercepting_player_ids: List[str],
                target_position: Optional[Vector2] = None, # not needed if is in front target is False
                moving_entity_target_vector: Optional[Vector2] = None,
                is_in_front_target: bool = True
                ) -> Tuple[float, Dict[str, float]]:
        """
        Calculate the beam cosine angle as dot products of the normed moving_entity-target vector to the normed moving_entity-player vectors.
        If dot product close to 1 enough then part of beam and interception likely.

        if is_in_front_target
        1) Calculate dot product between player_target_vector and moving_entity_target_vector.
        If 0 or positive -> similar directions and thus in front of target (closer to moving_entity)

        2) Calculate dot product between moving_entity_player_vector and moving_entity_target_vector
        The vectors are normalized, so the dot product directly corresponds to the beam angle.


        Does not take velocities into account at the moment.

        `moving_entity_target_vector` defaults to the vector to `target_position`. A given vector is
        normalized in place. Knocked out players are left out.

        Returns the largest cosine (0 if no player is ahead), the corresponding player id (None then), and
        a dictionary mapping player ids to cosines.
        """
        if target_position is None and is_in_front_target:
            raise ValueError("target_position must be provided if is_in_front_target is True")
        # add case handling: target_position is None
        if moving_entity_target_vector is None:
            moving_entity_target_vector = Vector2(
                target_position.x - moving_entity.position.x,
                target_position.y - moving_entity.position.y
            )
        mag_moving_entity_target_vector = UtilityLogic._magnitude(moving_entity_target_vector)
        moving_entity_target_vector.x /= mag_moving_entity_target_vector
        moving_entity_target_vector.y /= mag_moving_entity_target_vector
        max_dot_product = 0
        max_dot_product_player_id = None
        beam_angle_player_dict = {}
        for player_id in intercepting_player_ids:
            player = self.logic.state.players[player_id]
            if player.is_knocked_out:
                # TODO Take knocked out players into account, when they close enough center hoop
                continue
            if is_in_front_target:
                # check if player is not behind target
                player_target_vector_x = target_position.x - player.position.x
                player_target_vector_y = target_position.y - player.position.y
                dot_product_player_target = player_target_vector_x * moving_entity_target_vector.x + player_target_vector_y * moving_entity_target_vector.y
                # orthogonal or in front of target
                if dot_product_player_target < 0:
                    # TODO Allow if distance player-target close enough
                    continue
            moving_entity_player_vector_x = player.position.x - moving_entity.position.x
            moving_entity_player_vector_y = player.position.y - moving_entity.position.y
            mag_moving_entity_player_vector = UtilityLogic._magnitude_without_vector(
                moving_entity_player_vector_x,
                moving_entity_player_vector_y
            )
            moving_entity_player_vector_x /= mag_moving_entity_player_vector
            moving_entity_player_vector_y /= mag_moving_entity_player_vector
            dot_product = moving_entity_target_vector.x * moving_entity_player_vector_x + moving_entity_target_vector.y * moving_entity_player_vector_y
            
            
            if dot_product > max_dot_product:
                max_dot_product = dot_product
                max_dot_product_player_id = player.id
            beam_angle_player_dict[player.id] = dot_product
        return max_dot_product, max_dot_product_player_id, beam_angle_player_dict
    
    def interception_score_from_beam_cosine_angle(self,
                                                  beam_cosine_angle: float,
                                                  beam_angle_player_id: str,
                                                #   squared_moving_entity_target_distance: float,
                                                  mag_moving_entity_velocity: float,
                                                  
                                                  ) -> float:
        """
        Assume a right-angled triangle between moving_entity, target and player with maximum distance to intercept.
        
        cos(angle) = s_t / hypotenuse = s_t / (s_p^2 + s_t^2)^0.5 where s_p is the distance to player and s_t is the distance to target.

        Assuming constant moving_entity and max player velocity, s_p = s_t * v_p / v_e where v_p is player velocity and v_e is moving entity velocity.

        So calculating with squared distances to avoid square root:

        cos(angle)^2 = (s_t^2) / (s_t^2 * v_p^2 / v_e^2 + s_t^2) = 1 / (v_p^2 / v_e^2 + 1)

        Large cosine means small angle.

        The larger the score, the less likely the interception: 0 for a player exactly on the line, about 1 at the
        edge of the cone within which the player can intercept, larger outside of it. 1 if no player is ahead
        (`beam_cosine_angle` 0).
        """
        if beam_cosine_angle == 0:
            # no interception
            return 1
        # TODO incorporate individual player velocity also regarding current velocity direction
        mag_player_velocity = self.logic.state.players[beam_angle_player_id].max_speed
        squared_cosine_angle = mag_moving_entity_velocity**2 / (mag_player_velocity**2 + mag_moving_entity_velocity**2 + 1e-6)
        cosine_angle = math.sqrt(squared_cosine_angle)
        interception_score = (1 - beam_cosine_angle) / (1 - cosine_angle + 1e-6) 
        # self.logger.debug('cosine_angle: %s, beam_cosine_angle: %s, interception_score: %s', cosine_angle, beam_cosine_angle, interception_score)
        return interception_score
    

    def line_interception(self,
                          moving_entity: object,
                          intercepting_player_ids: List[str],
                          ) -> Tuple[float, str, Vector2, Dict[str, float|Vector2]]:
        """
        Estimate when each player of intercepting_player_ids can reach the free moving_entity on its current path.
        Knocked out players count too: they first run to their own center hoop.

        Returns the lowest interception time (game seconds from now, inf if nobody can), the id of that player
        (None if nobody can), and a dictionary of per-player interception times without the players that cannot.
        """
        if self.motion_model == "analytic":
            return self._line_interception_analytic(moving_entity, intercepting_player_ids)
        lowest_interception_dt = float('inf')
        lowest_interception_dt_player_id = None
        interception_info_dict = {}
        for player_id in intercepting_player_ids:
            player = self.logic.state.players[player_id]
            penalty_time = 0.0
            player_position_x = player.position.x
            player_position_y = player.position.y
            if player.is_knocked_out:
                # Take estimated knocked time for knocked out players to recover into account
                dx = self.logic.state.hoops[f'hoop_{player.team}_center'].position.x - player.position.x
                dy = self.logic.state.hoops[f'hoop_{player.team}_center'].position.y - player.position.y
                distance_to_own_hoop = UtilityLogic._magnitude_without_vector(dx, dy)
                penalty_time = distance_to_own_hoop / player.max_speed
                # use hoop position as player position
                player_position_x = self.logic.state.hoops[f'hoop_{player.team}_center'].position.x
                player_position_y = self.logic.state.hoops[f'hoop_{player.team}_center'].position.y
            interception_time = self.get_interception_time(
                player_position_x=player_position_x,
                player_position_y=player_position_y,
                moving_entity_position_x=moving_entity.position.x,
                moving_entity_position_y=moving_entity.position.y,
                moving_entity_velocity_x=moving_entity.velocity.x,
                moving_entity_velocity_y=moving_entity.velocity.y,
                player_max_speed=player.max_speed
            )
            if interception_time == float('inf'):
                continue
            interception_time += penalty_time
            if interception_time < lowest_interception_dt:
                lowest_interception_dt = interception_time
                lowest_interception_dt_player_id = player_id
            # interception_position = Vector2(
            #     moving_entity.position.x + moving_entity.velocity.x * interception_time,
            #     moving_entity.position.y + moving_entity.velocity.y * interception_time
            # )
            interception_info_dict[player_id] = interception_time


            # self.logger.debug(f"Player {player_id} has interception time {interception_time}")
        # interception_position = Vector2(
        #     moving_entity.position.x + moving_entity.velocity.x * lowest_interception_dt,
        #     moving_entity.position.y + moving_entity.velocity.y * lowest_interception_dt
        # )
        # self.logger.debug(f"Lowest interception time is {lowest_interception_dt} by player {lowest_interception_dt_player_id} at position ({interception_position.x}, {interception_position.y})")
        return lowest_interception_dt, lowest_interception_dt_player_id, interception_info_dict

    def _line_interception_analytic(self,
                                    moving_entity: object,
                                    intercepting_player_ids: List[str],
                                    max_ticks: int = Config.MOTION_MODEL_MAX_TICKS,
                                    release_tick: int = 0,
                                    ) -> Tuple[float, str, Dict[str, float]]:
        """
        Analytic counterpart of line_interception (same return values, times in game seconds).

        With `release_tick`, the moving entity is a charged throw that leaves its position that many ticks from
        now (times still count from now). The players keep their stick input for `charge_unaware_ticks` of the
        charge (at most until the release) and only then go for the ball; knocked out players head for their hoop from now.

        The moving entity decays exactly as in BasicLogic; players start from their current velocity and
        accelerate to their terminal speed (see kinematics.first_interception_tick). Knocked out players
        first have to reach their own center hoop, from where the second phase starts.
        Interceptions later than `max_ticks` (after the hoop phase) are not searched for.
        """
        lowest_interception_dt = float('inf')
        lowest_interception_dt_player_id = None
        interception_info_dict = {}
        entity_table = decay_table(moving_entity.deacceleration_rate)
        entity_x, entity_y = moving_entity.position.x, moving_entity.position.y
        entity_vx, entity_vy = moving_entity.velocity.x, moving_entity.velocity.y
        unaware_ticks = release_tick if self.charge_unaware_ticks is None else min(release_tick, self.charge_unaware_ticks)
        for player_id in intercepting_player_ids:
            player = self.logic.state.players[player_id]
            player_table = decay_table(player.deacceleration_rate)
            run_speed = terminal_speed(player)
            start_x, start_y = player.position.x, player.position.y
            start_vx, start_vy = player.velocity.x, player.velocity.y
            tick_offset = 0
            if unaware_ticks > 0 and not player.is_knocked_out:
                # unaware of the charged throw at first
                start_x, start_y, start_vx, start_vy = player_state_at(player, unaware_ticks)
                tick_offset = unaware_ticks
            elif player.is_knocked_out:
                hoop = self.logic.state.hoops[f'hoop_{player.team}_center']
                hoop_result = first_interception_tick(
                    start_x, start_y, start_vx, start_vy, run_speed, player_table,
                    hoop.position.x, hoop.position.y, 0.0, 0.0, entity_table,
                    reach_distance=player.radius + hoop.thickness,
                )
                if hoop_result is None:
                    continue
                tick_offset, steer_x, steer_y = hoop_result
                # restart at the hoop with the velocity reached while running there
                steer_mag = math.hypot(steer_x, steer_y)
                decay = player_table.q ** tick_offset
                start_x, start_y = hoop.position.x, hoop.position.y
                if steer_mag > 0:
                    start_vx = run_speed * steer_x / steer_mag * (1 - decay) + start_vx * decay
                    start_vy = run_speed * steer_y / steer_mag * (1 - decay) + start_vy * decay
            result = first_interception_tick(
                start_x, start_y, start_vx, start_vy, run_speed, player_table,
                entity_x, entity_y, entity_vx, entity_vy, entity_table,
                reach_distance=player.radius + moving_entity.radius,
                target_tick_offset=tick_offset - release_tick,
                max_ticks=max_ticks,
            )
            if result is None:
                continue
            interception_time = (result[0] + tick_offset) * TICK_DT
            if interception_time < lowest_interception_dt:
                lowest_interception_dt = interception_time
                lowest_interception_dt_player_id = player_id
            interception_info_dict[player_id] = interception_time
        return lowest_interception_dt, lowest_interception_dt_player_id, interception_info_dict

    def throw_time_margin(self,
                          ball: object,
                          throw_velocity: Vector2,
                          arrival_time: float,
                          intercepting_player_ids: List[str],
                          margin_cap: float,
                          receiver_id: Optional[str] = None,
                          origin: Optional[Vector2] = None,
                          release_tick: int = 0) -> float:
        """
        Time margin of a throw (analytic motion model): game seconds the fastest intercepting player needs
        longer to reach the thrown ball than the ball needs to its target (`arrival_time`).

        The ball starts at `ball`'s position with `throw_velocity` and decays like `ball`. Positive: the ball
        arrives first; negative: it is intercepted on the way. Capped at `margin_cap`, which also bounds the search.

        With `receiver_id`, the receiver runs to the ball as well (like the defenders), so the ball's target
        time is the earlier of `arrival_time` and the receiver's own interception time.

        A charged throw leaves from `origin` (default the ball's position) `release_tick` ticks from now;
        `arrival_time` then counts from now as well, and the players move during the charge.
        """
        thrown_ball = ball.copy()
        if origin is not None:
            thrown_ball.position.x = origin.x
            thrown_ball.position.y = origin.y
        thrown_ball.velocity.x = throw_velocity.x
        thrown_ball.velocity.y = throw_velocity.y
        if receiver_id is not None:
            receiver_time, _, _ = self._line_interception_analytic(thrown_ball, [receiver_id], max_ticks=math.ceil(arrival_time / TICK_DT), release_tick=release_tick)
            arrival_time = min(arrival_time, receiver_time)
        max_ticks = math.ceil((arrival_time + margin_cap) / TICK_DT)
        interception_time, _, _ = self._line_interception_analytic(thrown_ball, intercepting_player_ids, max_ticks=max_ticks, release_tick=release_tick)
        return min(margin_cap, interception_time - arrival_time)

    @staticmethod
    def arrival_time(ball: object, speed: float, distance: float) -> float:
        """Game seconds a ball thrown with `speed` needs to travel `distance` (analytic decay), inf if it stops before."""
        table = decay_table(ball.deacceleration_rate)
        if speed <= 0:
            return float('inf')
        if table.c is None:
            return distance / speed
        fraction = distance / (speed * table.c)
        if fraction >= 1:
            return float('inf')
        return math.log(1 - fraction) / math.log(table.q) * TICK_DT

    def predict_entity_position(self, moving_entity: object, time: float) -> Vector2:
        """Position of a free moving entity (ball) after time game seconds according to the motion model."""
        if self.motion_model == "analytic":
            tau = decay_table(moving_entity.deacceleration_rate).tau_at(time / TICK_DT)
        else:
            tau = time
        return Vector2(
            moving_entity.position.x + moving_entity.velocity.x * tau,
            moving_entity.position.y + moving_entity.velocity.y * tau
        )

    def get_aim_position(self, player, moving_entity: object, interception_time: float) -> Vector2:
        """
        Position the player should steer at to intercept moving_entity at interception_time.

        Analytic model: the player's own drift v_0 * tau_p(n) is subtracted from the predicted
        entity position, so that the direction aim - player.position is the constant optimal input.
        """
        aim = self.predict_entity_position(moving_entity, interception_time)
        if self.motion_model == "analytic":
            tau_player = decay_table(player.deacceleration_rate).tau_at(interception_time / TICK_DT)
            aim.x -= player.velocity.x * tau_player
            aim.y -= player.velocity.y * tau_player
        return aim


    @staticmethod
    def get_interception_time(
        player_position_x: float,
        player_position_y: float,
        moving_entity_position_x: float,
        moving_entity_position_y: float,
        moving_entity_velocity_x: float,
        moving_entity_velocity_y: float,
        player_max_speed: float
        ) -> float:
        """
        Similiar to get_throw_direction_moving_receiver but instead of throwin ball, throwing yourself with max_speed

        Assumes the moving entity has constant velocity and the intercepting
        player can instantly move at max speed. Only used with the "legacy" motion model.
        Returns game seconds, inf if the player cannot intercept.

        Used first solution via sympy solve:

        import sympy as sp

            v_b_x, v_b_y = sp.symbols('v_b_x v_b_y', real=True, imaginary=False)
            z = sp.symbols('z', positive=True, real=True, imaginary=False)
            s_b_x, s_b_y, s_p_x, s_p_y = sp.symbols('s_b_x s_b_y s_p_x s_p_y', constant=True, real=True, nonnegative=True, imaginary=False)
            v_p_x, v_p_y = sp.symbols('v_p_x v_p_y', constant=True, real=True, imaginary=False)
            v_b_value_sq = sp.symbols('v_b_value_sq', constant=True, positive=True, real=True, imaginary=False)
            # Your example system
            eq1 = (s_b_x - s_p_x) + (v_b_x - v_p_x) * dt
            eq2 = (s_b_y - s_p_y) + (v_b_y - v_p_y) * dt
            eq3 = v_b_x**2 + v_b_y**2 - v_b_value_sq

            solutions = sp.nonlinsolve([eq1, eq2, eq3], (v_b_x, v_b_y, dt))
        """
        # assume ball starts at player position
        s_b_x = player_position_x
        s_b_y = player_position_y
        s_p_x = moving_entity_position_x
        s_p_y = moving_entity_position_y
        v_p_x = moving_entity_velocity_x
        v_p_y = moving_entity_velocity_y
        v_b_value_sq = player_max_speed**2
        # print('s_b_x', s_b_x)
        # print('s_b_y', s_b_y)
        # print('s_p_x', s_p_x)
        # print('s_p_y', s_p_y)
        # print('v_p_x', v_p_x)
        # print('v_p_y', v_p_y)
        # print('v_b_value_sq', v_b_value_sq)
        inner_root = s_b_x**2*v_b_value_sq - s_b_x**2*v_p_y**2 + 2*s_b_x*s_b_y*v_p_x*v_p_y - 2*s_b_x*s_p_x*v_b_value_sq + 2*s_b_x*s_p_x*v_p_y**2 - 2*s_b_x*s_p_y*v_p_x*v_p_y + s_b_y**2*v_b_value_sq - s_b_y**2*v_p_x**2 - 2*s_b_y*s_p_x*v_p_x*v_p_y - 2*s_b_y*s_p_y*v_b_value_sq + 2*s_b_y*s_p_y*v_p_x**2 + s_p_x**2*v_b_value_sq - s_p_x**2*v_p_y**2 + 2*s_p_x*s_p_y*v_p_x*v_p_y + s_p_y**2*v_b_value_sq - s_p_y**2*v_p_x**2
        divider = (v_b_value_sq - v_p_x**2 - v_p_y**2)
        if inner_root >= 0 and divider != 0:
            root = math.sqrt(inner_root)
            inverse_divider = 1 / divider
            # v_b_x = (-s_b_x*s_b_y*v_p_y + s_b_x*s_p_y*v_p_y - s_b_x*root + s_b_y**2*v_p_x + s_b_y*s_p_x*v_p_y - 2*s_b_y*s_p_y*v_p_x - s_p_x*s_p_y*v_p_y + s_p_x*root + s_p_y**2*v_p_x)/(s_b_x**2 - 2*s_b_x*s_p_x + s_b_y**2 - 2*s_b_y*s_p_y + s_p_x**2 + s_p_y**2) 
            # v_b_y = (s_b_x**2*v_p_y - s_b_x*s_b_y*v_p_x - 2*s_b_x*s_p_x*v_p_y + s_b_x*s_p_y*v_p_x + s_b_y*s_p_x*v_p_x - s_b_y*root + s_p_x**2*v_p_y - s_p_x*s_p_y*v_p_x + s_p_y*root)/(s_b_x**2 - 2*s_b_x*s_p_x + s_b_y**2 - 2*s_b_y*s_p_y + s_p_x**2 + s_p_y**2)
            dt = -(s_b_x*v_p_x + s_b_y*v_p_y - s_p_x*v_p_x - s_p_y*v_p_y)*inverse_divider + root*inverse_divider
            if dt < 0:
                dt = float('inf')
                # raise ValueError(f"Negative interception time, no valid interception with: \n s_b_x {player_position_x}, s_b_y {player_position_y}, s_p_x {moving_entity_position_x}, s_p_y {moving_entity_position_y}, v_p_x {moving_entity_velocity_x}, v_p_y {moving_entity_velocity_y}, player_max_speed {player_max_speed}")        
        else:
            # no intercept, ball to fast
            dt = float('inf')
        return dt
        # print('v_b_x', v_b_x)
        # print('v_b_y', v_b_y)

    @staticmethod
    def throw_through_hoop(ball: object, throw_velocity: Vector2, hoops: List[Hoop]) -> bool:
        """
        Whether a ball thrown with `throw_velocity` passes through any of `hoops` before it stops.

        Follows the ball's real flight, not the line to the receiver:
        - it starts at the ball's own position, as a held ball is offset from its holder, who aims the throw
        - it rolls on to its stopping distance, as the receiver may miss the catch
        - each hoop is widened by the sideways distance the ball moves within one tick, as the goal check
          tests the ball's y at the end of the tick in which it crossed the hoop line

        Assumes the hoops have their radius on the y-axis.
        """
        v_x, v_y = throw_velocity.x, throw_velocity.y
        if v_x == 0:
            return False # parallel to the hoop line
        table = decay_table(ball.deacceleration_rate)
        # rolling distance in units of the throw velocity (ball position = start + throw_velocity * line_parameter)
        max_line_parameter = table.c if table.c is not None else float('inf')
        for hoop in hoops:
            line_parameter = (hoop.position.x - ball.position.x) / v_x
            if line_parameter <= 0 or line_parameter > max_line_parameter:
                continue # hoop line behind the ball or beyond its stopping point
            crossing_y = ball.position.y + v_y * line_parameter
            # the ball is checked up to one tick of sideways movement after the crossing
            if hoop.position.y - hoop.radius - max(v_y, 0) * TICK_DT <= crossing_y <= hoop.position.y + hoop.radius - min(v_y, 0) * TICK_DT:
                return True
        return False