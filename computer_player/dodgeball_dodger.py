"""Sidestepping (or catching) of opponent dodgeballs, the last part of a computer player step, and the closest approach it is based on."""
import logging
import math
from typing import Dict, List, Optional, Tuple

from core.entities import Player, PlayerRole, Vector2
from core.game_logic.game_logic import GameLogic
from computer_player.computer_player_utility.kinematics import TICK_DT, decay_table
from computer_player.skill import DEFAULT_SKILLS, TeamSkill


class DodgeballDodger:
    """
    Sidestep opponent dodgeballs in flight.

    Runs after the base strategies and the moves and overrides the direction of a CPU player that a
    thrown opponent dodgeball would hit within `dodge_horizon` game seconds: the player runs
    perpendicular to the ball's path, away from it. The ball's path is a straight line with the
    exact speed decay; the player's own drift until the ball arrives is taken into account.

    A dodgeball is a threat while nobody holds it and it still belongs to the throwing team
    (it loses its possession team when it slows down to dead or is reflected off a teammate of the thrower
    or an immune player; after a beat it stays a threat). A dodgeball in turnover is none: it cannot beat, and its
    receiver would run away from it forever. Knocked out and immune players do not dodge.

    A beater without a ball runs straight against the dodgeball instead, to catch it, if that succeeds with a
    probability of at least `catch_threshold` (DodgeballLogic.catch_probability at the predicted contact).

    Skill levels (`skills`, per team): a team sidesteps only its `dodge_probability` share of the throws
    that would hit, decided once per player and throw (TeamSkill.dodges) when the throw first threatens the player.
    """
    def __init__(self,
                 logic: GameLogic,
                 dodge_horizon: Optional[float] = None, # game seconds; None: no dodging
                 dodge_buffer: float = 0.3, # m added to the hit distance (player radius + ball radius)
                 catch_threshold: Optional[float] = None, # probability; None: always sidestep
                 skills: Optional[Dict[int, TeamSkill]] = None, # per team; None: no handicap
                 logger: Optional[logging.Logger] = None):
        """Store the dodge horizon and buffer and the catch threshold."""
        self.logic = logic
        self.dodge_horizon = dodge_horizon
        self.dodge_buffer = dodge_buffer
        self.catch_threshold = catch_threshold
        self.skills = skills or DEFAULT_SKILLS
        self.logger = logger or logging.getLogger("computer_player")

    def __call__(self, players: List[Player]) -> None:
        """Override the direction of each of `players` (CPU steered) that is about to be hit."""
        if self.dodge_horizon is None:
            return
        threats = [
            dodgeball for dodgeball in self.logic.state.dodgeballs
            if dodgeball.holder_id is None and dodgeball.possession_team is not None and dodgeball.turnover_to_player is None
            and (dodgeball.velocity.x != 0 or dodgeball.velocity.y != 0)
        ]
        for team, skill in self.skills.items():
            # the next throw of a dodgeball is decided anew
            skill.forget_dodgeballs({dodgeball.id for dodgeball in threats if dodgeball.possession_team != team})
        if not threats:
            return
        for player in players:
            if player.is_knocked_out or player.dodgeball_immunity or (player.role == PlayerRole.SEEKER and not self.logic.state.seeker_on_pitch):
                continue
            for dodgeball in threats:
                if dodgeball.possession_team == player.team:
                    continue
                dodge_direction = self._dodge_direction(player, dodgeball)
                if dodge_direction is not None and self.skills[player.team].dodges(player.id, dodgeball.id):
                    catch_direction = self._catch_direction(player, dodgeball)
                    self.logger.debug("Player %s %s dodgeball %s", player.id, "dodges" if catch_direction is None else "tries to catch", dodgeball.id)
                    player.direction = catch_direction or dodge_direction
                    break

    def _dodge_direction(self, player: Player, dodgeball) -> Optional[Vector2]:
        """Unit direction perpendicular to the dodgeball's path, away from it, if the dodgeball would hit `player` soon."""
        approach = dodgeball_approach(player.position, player.velocity, player.deacceleration_rate, dodgeball)
        if approach is None:
            return None
        arrival_time, lateral, ux, uy = approach
        if arrival_time > self.dodge_horizon:
            return None
        if abs(lateral) > player.radius + dodgeball.radius + self.dodge_buffer:
            return None
        side = 1.0 if lateral >= 0 else -1.0
        return Vector2(-uy * side, ux * side)

    def _catch_direction(self, player: Player, dodgeball) -> Optional[Vector2]:
        """Unit direction straight against the dodgeball's path if a beater running there probably catches it, else None."""
        dodgeball_logic = self.logic.dodgeball_logic
        if self.catch_threshold is None or not dodgeball_logic.may_catch(player, dodgeball):
            return None
        speed = math.hypot(dodgeball.velocity.x, dodgeball.velocity.y)
        ux, uy = dodgeball.velocity.x / speed, dodgeball.velocity.y / speed
        # tick by tick in the order of GameLogic.update until the ball touches the player
        rx, ry = dodgeball.position.x - player.position.x, dodgeball.position.y - player.position.y
        vx, vy = player.velocity.x, player.velocity.y
        reach_sq = (player.radius + dodgeball.radius) ** 2
        for tick in range(1, math.ceil(self.dodge_horizon / TICK_DT) + 1):
            vx += (-player.deacceleration_rate * vx - ux * player.acceleration) * TICK_DT
            vy += (-player.deacceleration_rate * vy - uy * player.acceleration) * TICK_DT
            player_speed = math.hypot(vx, vy)
            if player_speed > player.max_speed:
                vx *= player.max_speed / player_speed
                vy *= player.max_speed / player_speed
                player_speed = player.max_speed
            speed *= 1 - dodgeball.deacceleration_rate * TICK_DT
            if speed < dodgeball.dead_velocity_threshold:
                return None # dead before the contact: a normal pickup
            rx += (ux * speed - vx) * TICK_DT
            ry += (uy * speed - vy) * TICK_DT
            if rx * rx + ry * ry < reach_sq:
                if player.catch_cooldown > tick * TICK_DT:
                    return None
                facing = Vector2(vx / player_speed, vy / player_speed) if player_speed > 1e-6 else player.facing
                probability = dodgeball_logic.catch_probability(
                    player, facing, Vector2(ux * speed, uy * speed), dodgeball.dead_velocity_threshold)
                return Vector2(-ux, -uy) if probability >= self.catch_threshold else None
        return None


def dodgeball_approach(position: Vector2, velocity: Vector2, deacceleration_rate: float, dodgeball) -> Optional[Tuple[float, float, float, float]]:
    """
    Closest approach of a free dodgeball to a player at `position` drifting with `velocity` (no new input).

    Returns (arrival time in game seconds along the ball's line, signed lateral distance to the line at
    that time (left positive), unit direction x, y of the ball), or None if the ball does not move, is
    already past the player or stops before reaching it. The ball's speed decays exactly as in BasicLogic.
    """
    speed = math.hypot(dodgeball.velocity.x, dodgeball.velocity.y)
    if speed == 0:
        return None
    ux, uy = dodgeball.velocity.x / speed, dodgeball.velocity.y / speed
    rx = position.x - dodgeball.position.x
    ry = position.y - dodgeball.position.y
    along = rx * ux + ry * uy
    if along <= 0:
        return None # behind the ball
    table = decay_table(dodgeball.deacceleration_rate)
    if table.c is None:
        arrival_time = along / speed
    else:
        fraction = along / (speed * table.c)
        if fraction >= 1:
            return None # stops before reaching the player
        arrival_time = math.log(1 - fraction) / math.log(table.q) * TICK_DT
    # player drift until the ball arrives, without new input
    tau_player = decay_table(deacceleration_rate).tau_at(arrival_time / TICK_DT)
    rx += velocity.x * tau_player
    ry += velocity.y * tau_player
    lateral = rx * -uy + ry * ux # signed distance to the ball's line (left positive)
    return arrival_time, lateral, ux, uy
