"""Braking of computer players at the pitch boundary, so that they do not carry a live volleyball over the line."""
import math

from core.entities import Player, Vector2
from computer_player.computer_player_utility.kinematics import TICK_DT


class BoundaryBrake:
    """
    Limits the stick input of a player so that it can still stop inside the pitch.

    A player running at full speed needs about 0.6 m to stop with full counter input (2 m without input), and its
    input is only updated every computer player step. So per axis, the input towards a boundary line is reduced to the
    largest one after which, held for a whole step, braking still stops the player `margin` m in front of
    the line (negative: it brakes already). The player keeps its speed as long as possible, and a volleyball
    lying at the line is still in reach where it stops.

    Planned is with PLANNED_BRAKE, the counter input possible on both axes at once (corner). The rest up to full
    counter input is the reserve for a player pushed towards the line by others.
    """
    PLANNED_BRAKE = math.sqrt(0.5)
    TOLERANCE = 0.01 # m
    BISECTION_STEPS = 8

    def __init__(self, state, margin: float):
        """`margin`: m kept free between the player's edge and the boundary line; must be below 2 * volleyball radius."""
        self.state = state
        self.margin = margin

    def __call__(self, player: Player, dt: float) -> bool:
        """Adjust `player.direction`, held for `dt` game seconds. Returns whether it was changed."""
        if player.acceleration <= 0:
            return False
        ticks = max(1, round(dt / TICK_DT))
        # farther away than this from a line (upper bound of a step at full speed and the stopping distance), nothing can happen
        relevant_distance = player.max_speed * (ticks * TICK_DT + player.max_speed / player.acceleration)
        side_x, gap_x = self._closest_line(player.position.x, self.state.boundaries_x, player.radius)
        side_y, gap_y = self._closest_line(player.position.y, self.state.boundaries_y, player.radius)
        near_x, near_y = gap_x < relevant_distance, gap_y < relevant_distance
        if not near_x and not near_y:
            return False
        magnitude = max(1.0, math.hypot(player.direction.x, player.direction.y)) # normed like in BasicLogic
        x, y = player.direction.x / magnitude, player.direction.y / magnitude
        limited_x = side_x * self._limited_input(player, side_x * x, side_x * player.velocity.x, gap_x, ticks) if near_x else x
        limited_y = side_y * self._limited_input(player, side_y * y, side_y * player.velocity.y, gap_y, ticks) if near_y else y
        if limited_x == x and limited_y == y:
            return False
        magnitude = math.hypot(limited_x, limited_y)
        if magnitude > 1:
            # braking goes before the movement along the line
            brakes_x, brakes_y = near_x and side_x * limited_x < 0, near_y and side_y * limited_y < 0
            if brakes_x and not brakes_y:
                limited_y = math.copysign(math.sqrt(1 - limited_x ** 2), limited_y)
            elif brakes_y and not brakes_x:
                limited_x = math.copysign(math.sqrt(1 - limited_y ** 2), limited_x)
            else:
                limited_x, limited_y = limited_x / magnitude, limited_y / magnitude
        player.direction = Vector2(limited_x, limited_y)
        return True

    def _closest_line(self, position: float, boundaries, radius: float):
        """(side, gap) of the closer boundary line of one axis: side -1 (lower) or 1 (upper), gap in m the player may still move towards it."""
        lower_gap, upper_gap = position - boundaries[0], boundaries[1] - position
        side, gap = (-1, lower_gap) if lower_gap < upper_gap else (1, upper_gap)
        return side, max(0.0, gap - radius - self.margin)

    def _limited_input(self, player: Player, stick: float, velocity: float, gap: float, ticks: int) -> float:
        """Largest input towards the line (positive), at most `stick`, with which the player can still stop within `gap`; -1 (full counter input) if it cannot."""
        gap += self.TOLERANCE
        if self._advance(player, stick, velocity, ticks) <= gap:
            return stick
        low, high = -self.PLANNED_BRAKE, stick
        if high <= low or self._advance(player, low, velocity, ticks) > gap:
            return -1.0
        for _ in range(self.BISECTION_STEPS):
            middle = (low + high) / 2
            if self._advance(player, middle, velocity, ticks) <= gap:
                low = middle
            else:
                high = middle
        return low

    @staticmethod
    def _advance(player: Player, stick: float, velocity: float, ticks: int) -> float:
        """Farthest advance in m towards the line with input `stick` for `ticks` ticks, then braking, tick by tick like BasicLogic."""
        acceleration, deacceleration_rate, max_speed = player.acceleration, player.deacceleration_rate, player.max_speed
        advance = farthest = 0.0
        tick = 0
        while tick < ticks or velocity > 0:
            applied = stick if tick < ticks else -BoundaryBrake.PLANNED_BRAKE
            velocity = min(max_speed, velocity + (applied * acceleration - deacceleration_rate * velocity) * TICK_DT)
            advance += velocity * TICK_DT
            if advance > farthest:
                farthest = advance
            tick += 1
        return farthest
