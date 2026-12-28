"""Flag seeker phase of GameLogic: movement of the flag runner, flag catches and the pause after a catch."""
import logging
import random
from core.game_state import GameState
from core.entities import Player, FlagRunner, PlayerRole, Vector2
from core.game_logic.utility_logic import UtilityLogic


BASE_LOGGER = logging.getLogger('quadball.game_logic')

ZONE_MARGIN = 0.5 # m inside the limits of its zone (FlagRunnerLogic.zone) from which the flag runner turns back
ZONE_PULL = 4.0 # length of that part of its direction at the limit, more than everything that pushes it out

class FlagRunnerLogic:
    """
    Moves the flag runner, resolves the catch attempts of the seekers and decides how the game goes on after a catch.

    The longer the seekers are on pitch, the easier the flag runner is to catch: it gets slower (`stamina`), the catch
    probability rises (`catch_probability`) and it has to stay in a smaller and smaller `zone`.

    Attributes:
        state: Shared GameState instance; state.flag_runner must be set once state.flag_runner_on_pitch is True.
    """
    def __init__(self,
                 game_state: GameState,
                 logger: logging.Logger | None = None
                 ):
        """
        Initialize flag logic.

        Args:
            game_state: The active GameState instance. Movement and catch tuning
                (e.g. seeker_avoidance_factor, boundary_avoidance_factor, catch_probability)
                is read from game_state.flag_runner itself, not passed here.
            logger: Optional logger for logging events. If None, uses BASE_LOGGER.
        """
        self.state = game_state
        self.logger = logger or BASE_LOGGER
        self.stats = None # MatchStats, see GameLogic.set_stats

    def update_flag_runner_direction(self, dt: float) -> None:
        """
        Update the direction of the flag runner while it is on the pitch (state.flag_runner_on_pitch):
        `steering` plus a random part, to not get stuck and be less predictable.

        Args:
            dt: Delta game time (game time since last frame) in seconds, to predict the next seeker positions
        """
        if not self.state.flag_runner_on_pitch:
            return

        flag_runner = self.state.flag_runner
        random_direction = Vector2(random.uniform(-1, 1) * flag_runner.random_direction_factor,
                                   random.uniform(-1, 1) * flag_runner.random_direction_factor)
        seekers = [player for player in self.state.players.values() if player.role == PlayerRole.SEEKER and not player.is_knocked_out]
        direction = self.steering(self.state, flag_runner, seekers if self.state.seeker_on_pitch else [], dt, random_direction)
        flag_runner.direction.x = direction.x
        flag_runner.direction.y = direction.y

    @staticmethod
    def stamina(state: GameState) -> float:
        """Share (0..1) of its max speed and acceleration the flag runner has left; it falls linearly while the seekers are on pitch."""
        return max(0.0, 1.0 - state.flag_runner_fatigue_per_minute * state.seeker_phase_seconds() / 60)

    @staticmethod
    def catch_probability(state: GameState) -> float:
        """
        Probability that a catch attempt succeeds now: the original one of the flag runner, plus its share for the
        fatigue, plus the original one once more while the flag runner uses one arm only.
        """
        factor = 1.0 + state.flag_runner_fatigue_per_minute * state.seeker_phase_seconds() / 60
        if state.is_flag_runner_one_armed():
            factor += 1.0
        return min(1.0, state.flag_runner.catch_probability * factor)

    @staticmethod
    def zone(state: GameState) -> list:
        """
        Where the flag runner has to stay by the handicaps so far, as (axis, lower limit, upper limit) for each limited
        axis ('x' or 'y'). Empty before the seekers enter.
        """
        if not state.seeker_on_pitch:
            return []
        seconds = state.seeker_phase_seconds()
        distance = state.flag_runner_handicap_distance
        if seconds < state.flag_runner_midline_handicap_seconds:
            return [('x', state.keeper_zone_x_0, state.keeper_zone_x_1)]
        limits = [('x', state.midline_x - distance, state.midline_x + distance)]
        if seconds >= state.flag_runner_runner_line_handicap_seconds:
            limits.append(('y', state.volleyball_runner_starting_y - distance, state.volleyball_runner_starting_y + distance))
        return limits

    @staticmethod
    def hold_in_zone(zone: list, flag_runner: FlagRunner, dt: float) -> None:
        """Stop the flag runner where it would run or be pushed out of its `zone`. Outside already, it can still come back."""
        for axis, low, high in zone:
            velocity = getattr(flag_runner.velocity, axis)
            position = getattr(flag_runner.position, axis) + velocity * dt
            if (position < low and velocity < 0) or (position > high and velocity > 0):
                setattr(flag_runner.velocity, axis, 0.0)

    @staticmethod
    def steering(state: GameState, flag_runner: FlagRunner, seekers: list, dt: float, random_direction: Vector2 = Vector2(0, 0)) -> Vector2:
        """
        Direction of the flag runner, also used to predict it (computer_player_utility/seeker_duel.py). It is the sum of:
        - `random_direction`
        - a pull to the midline (length: the x distance to it in m, at most 1)
        - a push away from each of the `seekers` (on stick), proportional to 1 / distance to their next position
        - a push away from each pitch boundary, proportional to 1 / squared distance
        - a pull back into its `zone`, from ZONE_MARGIN before the limits on

        Args:
            state: Game state, only read for the pitch
            flag_runner: The flag runner (or a stand-in with its position and factors)
            seekers: The seekers to avoid (or stand-ins with position and velocity)
            dt: Delta game time in seconds, to predict the next seeker positions
            random_direction: Random part
        """
        midline_x_direction = state.midline_x - flag_runner.position.x
        midline_x_distance = abs(midline_x_direction)
        # limit to 1/-1 if midline_x_distance is greater than 1 to avoid too much influence
        if midline_x_distance > 1:
            midline_x_direction = 1 if midline_x_direction > 0 else -1

        seeker_avoid_direction = Vector2(0, 0)
        for seeker in seekers:
            next_seeker_position = Vector2(
                seeker.position.x + seeker.velocity.x * dt,
                seeker.position.y + seeker.velocity.y * dt
            )
            squared_distance = UtilityLogic._squared_distance(flag_runner.position, next_seeker_position)
            if squared_distance > 0:
                # The closer the seeker, the more the flag runner tries to avoid it
                avoidance_strength = 1 / squared_distance * flag_runner.seeker_avoidance_factor
                seeker_avoid_direction.x += (flag_runner.position.x - next_seeker_position.x) * avoidance_strength
                seeker_avoid_direction.y += (flag_runner.position.y - next_seeker_position.y) * avoidance_strength

        # Avoid boundaries of the pitch
        boundary_epsilon = flag_runner.boundary_epsilon
        x_avoidance = 1 / ((flag_runner.position.x - state.boundaries_x[0])**2 + boundary_epsilon) - 1 / ((flag_runner.position.x - state.boundaries_x[1])**2 + boundary_epsilon)
        y_avoidance = 1 / ((flag_runner.position.y - state.boundaries_y[0])**2 + boundary_epsilon) - 1 / ((flag_runner.position.y - state.boundaries_y[1])**2 + boundary_epsilon)
        boundary_avoid_direction = Vector2(x_avoidance * flag_runner.boundary_avoidance_factor, y_avoidance * flag_runner.boundary_avoidance_factor)

        zone_direction = Vector2(0, 0)
        for axis, low, high in FlagRunnerLogic.zone(state):
            position = getattr(flag_runner.position, axis)
            too_low, too_high = low + ZONE_MARGIN - position, position - (high - ZONE_MARGIN)
            setattr(zone_direction, axis, ZONE_PULL / ZONE_MARGIN * (max(0.0, too_low) - max(0.0, too_high)))

        return Vector2(random_direction.x + midline_x_direction + seeker_avoid_direction.x + boundary_avoid_direction.x + zone_direction.x,
                       random_direction.y + seeker_avoid_direction.y + boundary_avoid_direction.y + zone_direction.y)

    def update_flag_runner_velocity(self, dt: float) -> None:
        """
        Update the flag runner's velocity based on its current direction and movement parameters.

        Same integration as BasicLogic.update_player_velocity: a direction longer than 1 is normalized,
        one shorter than min_dir counts as none. Max speed and acceleration are reduced by the fatigue (`stamina`).

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        if not self.state.flag_runner_on_pitch:
            return
        flag_runner = self.state.flag_runner
        stamina = self.stamina(self.state)
        max_speed, acceleration = stamina * flag_runner.max_speed, stamina * flag_runner.acceleration
        mag_dir = UtilityLogic._magnitude(flag_runner.direction)
        if mag_dir > 1:
            flag_runner.direction.x = flag_runner.direction.x / mag_dir
            flag_runner.direction.y = flag_runner.direction.y / mag_dir
        elif mag_dir < flag_runner.min_dir:
            flag_runner.direction.x = 0
            flag_runner.direction.y = 0
        flag_runner.velocity.x = flag_runner.velocity.x + ( - flag_runner.deacceleration_rate * flag_runner.velocity.x + flag_runner.direction.x * acceleration) * dt
        flag_runner.velocity.y = flag_runner.velocity.y + ( - flag_runner.deacceleration_rate * flag_runner.velocity.y + flag_runner.direction.y * acceleration) * dt
        speed = UtilityLogic._magnitude(flag_runner.velocity)
        if speed > max_speed:
            scale = max_speed / speed
            flag_runner.velocity.x = flag_runner.velocity.x * scale
            flag_runner.velocity.y = flag_runner.velocity.y * scale
        elif (speed < flag_runner.min_speed) and (mag_dir < flag_runner.min_dir):
            flag_runner.velocity.x = 0
            flag_runner.velocity.y = 0

    def update_flag_runner_position(self, dt: float) -> None:
        """
        Update the flag runner's position based on its current velocity and the time delta. It does not leave its `zone`.

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        if not self.state.flag_runner_on_pitch:
            return
        flag_runner = self.state.flag_runner
        self.hold_in_zone(self.zone(self.state), flag_runner, dt)
        flag_runner.position.x = flag_runner.position.x + flag_runner.velocity.x * dt
        flag_runner.position.y = flag_runner.position.y + flag_runner.velocity.y * dt

    def _check_seeker_flag_runner_interaction(self, dt: float) -> None:
        """
        Detect and resolve collisions between the seekers and the flag runner.

        On contact both take the mean of their velocities along the connecting line
        (UtilityLogic._resolve_elastic_entity_collisions).

        While a seeker is in contact with the flag runner: count the interaction time. It is reset without contact
        or when the seeker is knocked out.

        If the interaction time exceeds the threshold, a catch attempt is made based on the catch probability (`catch_probability`).
        If the catch attempt is successful, the flag is caught and the game state is updated accordingly.
        After every attempt the interaction time starts again at 0.

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        if not self.state.seeker_on_pitch or not self.state.flag_runner_on_pitch:
            return

        flag_runner = self.state.flag_runner
        for seeker in self.state.players.values():
            if seeker.role != PlayerRole.SEEKER:
                continue
            if seeker.is_knocked_out:
                seeker.flag_runner_interaction_time = 0.0  # reset if seeker is knocked out
                continue

            squared_distance = UtilityLogic._squared_distance(seeker.position, flag_runner.position)
            collision_dist_sq = (seeker.radius + flag_runner.radius) ** 2
            if squared_distance < collision_dist_sq:
                # Collision occurred
                UtilityLogic._resolve_elastic_entity_collisions(seeker, flag_runner)
                # seeker and flag runner are in contact, count the interaction time
                seeker.flag_runner_interaction_time += dt
            else:
                seeker.flag_runner_interaction_time = 0.0  # reset if not in contact
            if seeker.flag_runner_interaction_time > flag_runner.interaction_time_threshold:
                # seeker has been in contact with the flag runner for long enough to "catch" it
                self.logger.info(f'Seeker {seeker.id} starts a catch attempt trial after {seeker.flag_runner_interaction_time:.2f} seconds of contact.')
                # sample random number to determine if the seeker catches the flag runner
                if random.random() < self.catch_probability(self.state):
                    self.logger.info(f'Seeker {seeker.id} successfully caught the flag runner after {seeker.flag_runner_interaction_time:.2f} seconds of contact.')
                    self.resolve_flag_catch(seeker)
                seeker.flag_runner_interaction_time = 0.0


    def resolve_flag_catch(self, seeker: Player) -> None:
        """
        Resolve the flag catch after a seeker has caught the flag runner.

        The seeker's team gets 3 points. If it is not in the lead then, the game goes on in overtime
        until a team reaches the set score (the opponents' score + 3). Flag runner and seekers leave the pitch.

        Freezes the match for `flag_catch_continue_timer_total` game seconds so
        clients can show the catch-review message; `continue_after_flag_catch`
        runs the countdown and decides what happens when it expires.

        Args:
            seeker: The seeker who caught the flag
        """
        self.state.is_game_live = False
        self.state.flag_catched_team = seeker.team
        if self.stats is not None:
            self.stats.on_catch(seeker)
        self.state.flag_runner_on_pitch = False
        self.state.seeker_on_pitch = False
        # Restart the pause, so a catch in overtime gets its own full review time.
        self.state.flag_catch_continue_timer = self.state.flag_catch_continue_timer_total
        if self.state.flag_catched_team == self.state.team_0:
            self.state.score[0] += 3
            if self.state.score[0] <= self.state.score[1]:
                # overtime
                self.state.is_overtime = True
                self.state.set_score = self.state.score[1] + 3
        else:
            self.state.score[1] += 3
            if self.state.score[1] <= self.state.score[0]:
                # overtime
                self.state.is_overtime = True
                self.state.set_score = self.state.score[0] + 3

    def continue_after_flag_catch(self, dt: float) -> None:
        """
        Run the catch-resolution pause and decide how the match goes on.

        Clients render their catch message from `flag_catch_continue_timer`, so it
        is clamped at 0 instead of running negative.

        Args:
            dt: Delta game time (game time since last frame) in seconds
        """
        if self.state.flag_catched_team is None:
            return
        if self.state.is_game_over:
            # The match is over for good. Without this, an overtime goal that
            # later sets is_game_over/is_game_live=False (GameState.update_score)
            # would hit the `is_overtime` branch below on the very next tick and
            # flip is_game_live back to True, since flag_catched_team and the
            # already-elapsed pause timer still look exactly like they did right
            # after the original catch.
            return
        if self.state.flag_catch_continue_timer > 0:
            self.state.flag_catch_continue_timer = max(0.0, self.state.flag_catch_continue_timer - dt)
            return
        if self.state.is_overtime:
            # continue the game
            self.state.is_game_live = True
        else:
            # end the game
            self.state.is_game_over = True
    