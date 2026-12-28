"""
Entities of a game (players, balls, hoops, flag runner), held by the GameState and modified by the game logic.

Lengths are in m, times in game seconds and velocities in m per game second (see Config).
"""
from dataclasses import dataclass, field
from typing import Any, Optional, Tuple
from enum import Enum
import json

class PlayerRole(Enum):
    """Enumeration of player roles in quadball."""
    KEEPER = "keeper"
    CHASER = "chaser"
    BEATER = "beater"
    SEEKER = "seeker"

class BallType(Enum):
    """Types of balls in quadball."""
    VOLLEYBALL = "volleyball"  # Quaffle
    DODGEBALL = "dodgeball"    # Bludger

@dataclass
class Vector2:
    """Simple 2D vector for positions, velocities and directions (x along the pitch length, y along its width)."""
    x: float
    y: float
    
    def __add__(self, other: 'Vector2') -> 'Vector2':
        return Vector2(self.x + other.x, self.y + other.y)
    
    def __sub__(self, other: 'Vector2') -> 'Vector2':
        return Vector2(self.x - other.x, self.y - other.y)
    
    def __mul__(self, scalar: float) -> 'Vector2':
        return Vector2(self.x * scalar, self.y * scalar)
    
    def to_tuple(self) -> Tuple[float, float]:
        return (self.x, self.y)

    def copy(self) -> 'Vector2':
        return Vector2(self.x, self.y)

    def __copy__(self) -> 'Vector2':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> 'Vector2':
        copied = self.copy()
        memo[id(self)] = copied
        return copied

    def reflect(self, normal: 'Vector2', reflect_loss: float = 0.0) -> 'Vector2':
        """
        Return this vector mirrored at the plane with the given normal.

        Args:
            normal: Unit normal of the plane.
            reflect_loss: Fraction (0 to 1) of the length that is lost.
        """
        dot_product = self.x * normal.x + self.y * normal.y
        return Vector2(
            (self.x - 2 * dot_product * normal.x) * (1 - reflect_loss),
            (self.y - 2 * dot_product * normal.y) * (1 - reflect_loss)
        )

    @staticmethod
    def from_tuple(t: Tuple[float, float]) -> 'Vector2':
        return Vector2(t[0], t[1])
    
    def to_dict(self) -> dict:
        return {"x": self.x, "y": self.y}
    
    @staticmethod
    def from_dict(d: dict) -> 'Vector2':
        return Vector2(d["x"], d["y"])

@dataclass
class Player:
    """Represents a player in the game."""
    id: str                                    # Unique player identifier
    team: int                                   # Team 0 or 1
    role: PlayerRole                          # Keeper, Chaser, Beater, Seeker
    position: Vector2                         # Current position on field
    previous_position: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Position before the latest position update
    direction: Vector2 = field(default_factory=lambda: Vector2(0, 0))   # Current movement input, length 0 to 1
    velocity: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Meters per game second
    radius: float = 0.3                  # Collision radius in meters
    is_knocked_out: bool = False             # True if knocked out by dodgeball
    has_ball: bool = False                    # Id of the held ball (str), False or None without a ball; test it for truth only
    max_speed: float = 2               # Meters per game second
    min_speed: float = 0.3               # Meters per game second; slower than this without input, the player stops
    acceleration: float = 1              # Velocity gained per game second at full input
    deacceleration_rate: float = 0.5          # Ratio of speed lost per game second
    min_dir: float = 0.2 # of 1, a shorter direction input counts as none
    throw_velocity: float = 8         # Meters per game second of a throw with full strength
    catch_cooldown: float = 0.0        # Game seconds until can catch ball again
    dodgeball_immunity: bool = False      # Temporary immunity to being knocked out by dodgeballs
    inbounding: None|str = None       # id of the ball the player is inbounding, None if not inbounding
    in_contact_player_ids: list[str] = field(default_factory=list)   # player ids where the player is in physical contact
    tackling_player_ids: list[str] = field(default_factory=list) # player ids where the player is tackling or being tackled by
    is_receiving_turnover_ball: bool = False  # True if player is currently receiving a dodgeball turnover (not set for the volleyball)
    flag_runner_interaction_time: float = 0.0  # only for seekers: game seconds of unbroken contact with the flag runner since the last catch attempt
    is_claiming: bool = False  # only for beaters: True while claiming the third dodgeball (runs to it, immune, free way)
    is_holding_tackle: bool = False  # True while the player tries to tackle every frame (CPU: set on CPU moves, human: while the tackle action is held)
    min_throw_velocity: float = 2     # Meters per game second of an uncharged throw
    is_tackled: bool = False  # True if the player holds a ball and was tackled in the last tick: throws at half velocity
    facing: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Unit vector of the latest running direction, kept while standing; (0, 0) before the first run (new fields last: the room log reads the fields by their order)

    def serialize(self) -> dict:
        """Convert player to JSON-serializable dict for the clients (GameState.serialize_to_broadcast)."""
        return {
            "id": self.id,
            "team": self.team,
            "role": self.role.value,
            "position": self.position.to_dict(),
            "direction": self.direction.to_dict(),
            "velocity": self.velocity.to_dict(),
            "is_knocked_out": self.is_knocked_out,
            "has_ball": self.has_ball,
            "dodgeball_immunity": self.dodgeball_immunity,
            "flag_runner_interaction_time": self.flag_runner_interaction_time,
            "is_claiming": self.is_claiming
        }
    
    def serialize_dynamic_attributes(self) -> dict:
        """
        Convert the attributes changed by the game logic to a dict for the room log.

        The log is encoded positionally: append new keys at the end only.
        """
        return {
            "position": self.position.to_dict(),
            "previous_position": self.previous_position.to_dict(),
            "direction": self.direction.to_dict(),
            "velocity": self.velocity.to_dict(),
            "is_knocked_out": self.is_knocked_out,
            "has_ball": self.has_ball,
            "catch_cooldown": self.catch_cooldown,
            "dodgeball_immunity": self.dodgeball_immunity,
            "inbounding": self.inbounding,
            "in_contact_player_ids": self.in_contact_player_ids,
            "tackling_player_ids": self.tackling_player_ids,
            "is_receiving_turnover_ball": self.is_receiving_turnover_ball,
            "flag_runner_interaction_time": self.flag_runner_interaction_time,
            "is_claiming": self.is_claiming
        }

    def copy(self) -> 'Player':
        """Return an independent copy with its own vectors and lists."""
        return Player(
            id=self.id,
            team=self.team,
            role=self.role,
            position=self.position.copy(),
            previous_position=self.previous_position.copy(),
            direction=self.direction.copy(),
            velocity=self.velocity.copy(),
            radius=self.radius,
            is_knocked_out=self.is_knocked_out,
            has_ball=self.has_ball,
            max_speed=self.max_speed,
            min_speed=self.min_speed,
            acceleration=self.acceleration,
            deacceleration_rate=self.deacceleration_rate,
            min_dir=self.min_dir,
            throw_velocity=self.throw_velocity,
            min_throw_velocity=self.min_throw_velocity,
            catch_cooldown=self.catch_cooldown,
            dodgeball_immunity=self.dodgeball_immunity,
            inbounding=self.inbounding,
            in_contact_player_ids=self.in_contact_player_ids.copy(),
            tackling_player_ids=self.tackling_player_ids.copy(),
            is_receiving_turnover_ball=self.is_receiving_turnover_ball,
            flag_runner_interaction_time=self.flag_runner_interaction_time,
            is_claiming=self.is_claiming,
            is_holding_tackle=self.is_holding_tackle,
            is_tackled=self.is_tackled,
            facing=self.facing.copy()
        )

    def __copy__(self) -> 'Player':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> 'Player':
        copied = self.copy()
        memo[id(self)] = copied
        return copied
    

@dataclass
class Ball:
    """Common attributes of the volleyball and the dodgeballs (see VolleyBall and DodgeBall)."""
    id: str                           # Unique ball identifier
    ball_type: BallType              # Type of ball
    radius: float                    # Collision radius in meters
    position: Vector2                # Current position
    previous_position: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Position before the latest position update
    velocity: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Meters per game second
    deacceleration_rate: float = 0.0          # Ratio of speed lost per game second while not held
    possession_team: str|int|None = None                   # Team who possessed the ball last; None for a dodgeball means it is dead (cannot beat)
    holder_id: Optional[str] = None  # Player ID if held, None if free
    previous_thrower_id: Optional[str] = None  # Player ID who last threw the ball
    reflect_velocity_loss: float = 0.3  # Ratio (0 to 1) of velocity lost when a dodgeball is reflected by a player
    turnover_to_player: Optional[str] = None  # Player ID who ball is turned over to, if any

    def serialize(self) -> dict:
        """Convert ball to JSON-serializable dict for the clients (GameState.serialize_to_broadcast)."""
        return {
            "id": self.id,
            "ball_type": self.ball_type.value,
            "position": self.position.to_dict(),
            "velocity": self.velocity.to_dict(),
            "holder_id": self.holder_id
        }
    
    def serialize_dynamic_attributes(self) -> dict:
        """Convert the attributes changed by the game logic to a dict for the room log (append new keys at the end only)."""
        return {
            "position": self.position.to_dict(),
            "previous_position": self.previous_position.to_dict(),
            "velocity": self.velocity.to_dict(),
            "possession_team": self.possession_team,
            "holder_id": self.holder_id,
            "previous_thrower_id": self.previous_thrower_id,
            "turnover_to_player": self.turnover_to_player,
        }

    def copy(self) -> 'Ball':
        """Return an independent copy with its own vectors."""
        return Ball(
            id=self.id,
            ball_type=self.ball_type,
            radius=self.radius,
            position=self.position.copy(),
            previous_position=self.previous_position.copy(),
            velocity=self.velocity.copy(),
            deacceleration_rate=self.deacceleration_rate,
            possession_team=self.possession_team,
            holder_id=self.holder_id,
            previous_thrower_id=self.previous_thrower_id,
            reflect_velocity_loss=self.reflect_velocity_loss,
            turnover_to_player=self.turnover_to_player,
        )

    def __copy__(self) -> 'Ball':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> 'Ball':
        copied = self.copy()
        memo[id(self)] = copied
        return copied


@dataclass
class VolleyballDrive:
    """
    Volleyball possession of one team since the latest volleyball possession of the opponents.

    Holds the state of the rules bound to a drive: the protected keeper (first keeper
    possession of the drive) and the resets (volleyball moved back across a restrictor line).
    """
    team: str|int|None = None                     # team of the drive, None before the first possession
    start_time: float = 0.0                        # game time of the first possession of the drive
    possessions: int = 0                           # pickups by the drive team since the drive started
    keeper_has_possessed: bool = False             # whether the drive team's keeper already held the volleyball
    protected_keeper_id: Optional[str] = None      # keeper holding the volleyball in their first possession of the drive
    resets: int = 0                                # restrictor lines the volleyball crossed backward
    line_sides: dict = field(default_factory=dict) # restrictor line -> 1 completely in front, -1 completely behind
    is_loose_exempt: bool = False                  # loose volleyball made loose by a defender: its crossings are no resets

    def copy(self) -> 'VolleyballDrive':
        """Return an independent copy with its own line_sides dict."""
        return VolleyballDrive(
            team=self.team,
            start_time=self.start_time,
            possessions=self.possessions,
            keeper_has_possessed=self.keeper_has_possessed,
            protected_keeper_id=self.protected_keeper_id,
            resets=self.resets,
            line_sides=self.line_sides.copy(),
            is_loose_exempt=self.is_loose_exempt,
        )


class VolleyBall(Ball):
    """Represents the quaffle (volleyball) in quadball."""
    def __init__(self,
                id: str,
                radius: float,
                position: Vector2,
                crossed_hoop: Optional[Tuple[str, float]] = None,  # (hoop_id, y_position) if crossed a hoop
                inbounder: None|str = None,       # id of the player inbounding the ball, None if it is not being inbounded
                is_dead: Optional[bool] = False,
                delay_of_game_timer: float = 0.0,
                stalled_timer: float = 0.0,
                time_since_carrier_tackled: float = float('inf'),
                drive: Optional[VolleyballDrive] = None,
                **ball_kwargs
                ):
        super().__init__(
            id=id,
            radius=radius,
            position=position,
            ball_type=BallType.VOLLEYBALL,
            **ball_kwargs
        )
        self.crossed_hoop = crossed_hoop
        self.inbounder = inbounder
        self.is_dead = is_dead  # True after a goal until the keeper of the scored on team makes it alive
        self.delay_of_game_timer = delay_of_game_timer  # m the volleyball stays behind the required advance, not seconds (see Config.DELAY_OF_GAME_TIME_LIMIT)
        self.stalled_timer = stalled_timer  # game seconds the current carrier has been held in tackles
        self.time_since_carrier_tackled = time_since_carrier_tackled  # game seconds since the carrier was last tackled
        self.drive = drive if drive is not None else VolleyballDrive()  # possession of one team, for protected keeper and resets

    def copy(self) -> 'VolleyBall':
        """Return an independent copy with its own vectors and drive."""
        return VolleyBall(
            id=self.id,
            radius=self.radius,
            position=self.position.copy(),
            crossed_hoop=self.crossed_hoop,
            inbounder=self.inbounder,
            is_dead=self.is_dead,
            delay_of_game_timer=self.delay_of_game_timer,
            stalled_timer=self.stalled_timer,
            time_since_carrier_tackled=self.time_since_carrier_tackled,
            drive=self.drive.copy(),
            previous_position=self.previous_position.copy(),
            velocity=self.velocity.copy(),
            deacceleration_rate=self.deacceleration_rate,
            possession_team=self.possession_team,
            holder_id=self.holder_id,
            previous_thrower_id=self.previous_thrower_id,
            reflect_velocity_loss=self.reflect_velocity_loss,
            turnover_to_player=self.turnover_to_player,
        )

    def serialize_dynamic_attributes(self):
        """
        Convert the attributes changed by the game logic to a dict for the room log (append new keys at the end only).

        The stalled timers and the drive are not part of the log.
        """
        return {
            "position": self.position.to_dict(),
            "previous_position": self.previous_position.to_dict(),
            "velocity": self.velocity.to_dict(),
            "possession_team": self.possession_team,
            "holder_id": self.holder_id,
            "previous_thrower_id": self.previous_thrower_id,
            "turnover_to_player": self.turnover_to_player,
            "crossed_hoop": self.crossed_hoop,
            "inbounder": self.inbounder,
            "is_dead": self.is_dead,
            "delay_of_game_timer": self.delay_of_game_timer,
        }


class DodgeBall(Ball):
    """Represents a dodgeball (bludger) in quadball."""
    def __init__(self,
                id: str,
                radius: float,
                position: Vector2,
                beat_attempt_time: float = 0.0,
                dead_velocity_threshold: float = 0.0,
                **ball_kwargs
                ):
        super().__init__(
            id=id,
            radius=radius,
            position=position,
            ball_type=BallType.DODGEBALL,
            **ball_kwargs
        )
        self.beat_attempt_time = beat_attempt_time  # game seconds since the beat attempt of a throw started, 0 without one (see DodgeballLogic)
        self.dead_velocity_threshold = dead_velocity_threshold  # m per game second, a slower free dodgeball becomes dead (loses its possession_team)

    def copy(self) -> 'DodgeBall':
        """Return an independent copy with its own vectors."""
        return DodgeBall(
            id=self.id,
            radius=self.radius,
            position=self.position.copy(),
            beat_attempt_time=self.beat_attempt_time,
            dead_velocity_threshold=self.dead_velocity_threshold,
            previous_position=self.previous_position.copy(),
            velocity=self.velocity.copy(),
            deacceleration_rate=self.deacceleration_rate,
            possession_team=self.possession_team,
            holder_id=self.holder_id,
            previous_thrower_id=self.previous_thrower_id,
            reflect_velocity_loss=self.reflect_velocity_loss,
            turnover_to_player=self.turnover_to_player,
        )
    
    def serialize_dynamic_attributes(self):
        """Convert the attributes changed by the game logic to a dict for the room log (append new keys at the end only)."""
        return {
            "position": self.position.to_dict(),
            "previous_position": self.previous_position.to_dict(),
            "velocity": self.velocity.to_dict(),
            "possession_team": self.possession_team,
            "holder_id": self.holder_id,
            "previous_thrower_id": self.previous_thrower_id,
            "turnover_to_player": self.turnover_to_player,
            "beat_attempt_time": self.beat_attempt_time,
        }


@dataclass
class Hoop:
    """Represents a goal hoop."""
    id: str              # Unique hoop identifier
    team: int           # Team this hoop belongs to (the defending team)
    position: Vector2    # Center position of hoop
    radius: float        # Radius of the hoop opening in meters (in y direction)
    thickness: float = 0.1  # Thickness of hoop ring in meters
    
    def serialize(self) -> dict:
        """Convert hoop to JSON-serializable dict."""
        return {
            "id": self.id,
            "team": self.team,
            "position": self.position.to_dict(),
            "radius": self.radius,
            "thickness": self.thickness
        }

    def copy(self) -> 'Hoop':
        """Return an independent copy with its own position."""
        return Hoop(
            id=self.id,
            team=self.team,
            position=self.position.copy(),
            radius=self.radius,
            thickness=self.thickness,
        )

    def __copy__(self) -> 'Hoop':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> 'Hoop':
        copied = self.copy()
        memo[id(self)] = copied
        return copied

@dataclass
class Referee:
    """Represents a referee in the game. Only used as the base class of FlagRunner, there are no referees on the pitch."""
    id: str              # Unique referee identifier
    position: Vector2    # Current position on field
    direction: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Current movement direction
    velocity: Vector2 = field(default_factory=lambda: Vector2(0, 0))  # Current movement velocity
    max_speed: float = 2.0  # Maximum speed in meters per game second
    min_speed: float = 0.3  # Minimum speed in meters per game second
    radius: float = 0.5  # Collision radius in meters
    acceleration: float = 1              # Velocity gained per game second at full direction length
    deacceleration_rate: float = 0.5          # Ratio of speed lost per game second
    min_dir: float = 0.2 # of 1, a shorter direction counts as none
    
    def serialize(self) -> dict:
        """Convert referee to JSON-serializable dict."""
        return {
            "id": self.id,
            "position": self.position.to_dict(),
            "direction": self.direction.to_dict(),
            "velocity": self.velocity.to_dict(),
            "max_speed": self.max_speed,
            "min_speed": self.min_speed,
            "radius": self.radius,
            "acceleration": self.acceleration,
            "deacceleration_rate": self.deacceleration_rate,
            "min_dir": self.min_dir
        }

    def serialize_dynamic_attributes(self) -> dict:
        """Convert the attributes changed by the game logic to a dict for the room log (append new keys at the end only)."""
        return {
            "position": self.position.to_dict(),
            "direction": self.direction.to_dict(),
            "velocity": self.velocity.to_dict(),
        }

    def copy(self) -> 'Referee':
        """Return an independent copy with its own vectors."""
        return Referee(
            id=self.id,
            position=self.position.copy(),
            direction=self.direction.copy(),
            velocity=self.velocity.copy(),
            max_speed=self.max_speed,
            min_speed=self.min_speed,
            radius=self.radius,
            acceleration=self.acceleration,
            deacceleration_rate=self.deacceleration_rate,
            min_dir=self.min_dir
        )

    def __copy__(self) -> 'Referee':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> 'Referee':
        copied = self.copy()
        memo[id(self)] = copied
        return copied


class FlagRunner(Referee):
    """Represents the flag runner. It moves on its own and is caught by the seekers (see FlagRunnerLogic)."""
    def __init__(self,
                id: str,
                position: Vector2,
                direction: Optional[Vector2] = None,
                velocity: Optional[Vector2] = None,
                max_speed: float = 2.0,
                min_speed: float = 0.3,
                radius: float = 0.5,
                acceleration: float = 1,
                deacceleration_rate: float = 0.5,
                min_dir: float = 0.2,
                random_direction_factor: float = 0.2,
                seeker_avoidance_factor: float = 1.0,
                boundary_avoidance_factor: float = 1.0,
                boundary_epsilon: float = 1e-5,
                interaction_time_threshold: float = 1.0,
                catch_probability: float = 0.05
                ):
        super().__init__(
            id=id,
            position=position,
            # fresh vectors per instance, otherwise every flag runner would share (and mutate) the same defaults
            direction=direction if direction is not None else Vector2(0, 0),
            velocity=velocity if velocity is not None else Vector2(0, 0),
            max_speed=max_speed,
            min_speed=min_speed,
            radius=radius,
            acceleration=acceleration,
            deacceleration_rate=deacceleration_rate,
            min_dir=min_dir
        )
        self.random_direction_factor = random_direction_factor  # how much randomness is added to the flag runner's direction
        self.seeker_avoidance_factor = seeker_avoidance_factor  # how strongly the flag runner avoids seekers
        self.boundary_avoidance_factor = boundary_avoidance_factor  # how strongly the flag runner avoids pitch boundaries
        self.boundary_epsilon = boundary_epsilon  # prevents division by zero in boundary avoidance
        self.interaction_time_threshold = interaction_time_threshold  # game seconds of unbroken contact with the flag runner a seeker needs for one catch attempt
        self.catch_probability = catch_probability  # probability that a catch attempt succeeds

    def copy(self) -> 'FlagRunner':
        """Return an independent copy with its own vectors."""
        return FlagRunner(
            id=self.id,
            position=self.position.copy(),
            direction=self.direction.copy(),
            velocity=self.velocity.copy(),
            max_speed=self.max_speed,
            min_speed=self.min_speed,
            radius=self.radius,
            acceleration=self.acceleration,
            deacceleration_rate=self.deacceleration_rate,
            min_dir=self.min_dir,
            random_direction_factor=self.random_direction_factor,
            seeker_avoidance_factor=self.seeker_avoidance_factor,
            boundary_avoidance_factor=self.boundary_avoidance_factor,
            boundary_epsilon=self.boundary_epsilon,
            interaction_time_threshold=self.interaction_time_threshold,
            catch_probability=self.catch_probability
        )