"""State of one game: entities, score, clocks and rule states, shared by the game logic, the computer players and the server."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import json
from .entities import Player, Ball, Hoop, Vector2, PlayerRole, BallType, VolleyBall, DodgeBall, FlagRunner

@dataclass
class ThrowCharge:
    """A throw being charged: the ball leaves once `ticks` reaches `release_ticks`, or earlier when a human lets go."""
    ball_id: str
    release_ticks: int                          # ticks of charging until the throw is released
    ticks: int = 0                              # ticks charged so far (ProcessActionLogic.charged_strength_ratio)
    direction: Optional[Vector2] = None         # throw direction; follows_player: the last steering beyond the dead zone; set to the thrown direction at the release
    follows_player: bool = False                # humans: thrown in the direction the player steers at the release
    # computer players: what the throw is aimed at again at the release (ProcessActionLogic.throw_reaimer), `direction` if that fails
    target_id: Optional[str] = None             # player to meet
    target_position: Optional[Vector2] = None   # or a point (hoop, spot to put a dodgeball down)
    aim_error: float = 0.0                      # radians the throw misses the exact aim by (skill level)

    def copy(self) -> 'ThrowCharge':
        return ThrowCharge(self.ball_id, self.release_ticks, self.ticks,
                           self.direction.copy() if self.direction is not None else None,
                           self.follows_player, self.target_id,
                           self.target_position.copy() if self.target_position is not None else None, self.aim_error)

@dataclass
class GameState:
    """
    Central repository for all game data.

    Lengths are in m and times in game seconds. The defaults of the rule parameters are only fallbacks:
    GameRoom (main.py) sets them from Config.
    """
    is_game_live: bool = True
    is_game_over: bool = False
    boundaries_x: List[float] = field(default_factory=lambda: [0.0, 60])
    boundaries_y: List[float] = field(default_factory=lambda: [0.0, 33])
    keeper_zone_x_0: float = 19.0
    keeper_zone_x_1: float = 41.0
    midline_x: float = 30.0
    team_0 = 0
    team_1 = 1
    players: Dict[str, Player] = field(default_factory=dict)  # player_id -> Player
    keeper_team_0: Player = None
    keeper_team_1: Player = None
    balls: Dict[str, Ball] = field(default_factory=dict)       # ball_id -> Ball
    volleyball: VolleyBall = None
    dodgeballs: List[DodgeBall] = field(default_factory=list)
    hoops: Dict[str, Hoop] = field(default_factory=dict)       # hoop_id -> Hoop
    flag_runner: FlagRunner = None
    score: List[int] = field(default_factory=lambda: [0, 0])  # [team0, team1]
    max_player_radius: float = 0.35                           # Largest player radius, bounds the search for ball-player contacts
    squared_distances_player_player_dicts: Dict[str, Dict[str, float]] = field(default_factory=dict)   # Nested dict for faster lookups: {entity_id: {other_entity_id: squared_distance}}
    squared_distances_ball_ball_dicts: Dict[str, Dict[str, float]] = field(default_factory=dict)     # Nested dict for ball-ball distances: {ball_id: {other_ball_id: squared_distance}}
    squared_distances_ball_player_dicts: Dict[str, Dict[str, float]] = field(default_factory=dict)   # Nested dict for player-ball distances: {ball_id: {player_id: squared_distance}}
    squared_distances_player_player: Dict[str, List[Tuple[str, float]]] = field(default_factory=dict)          # Dictionary mapping player_id -> list of (other_player_id, squared_distance) tuples, nearest first
    squared_distances_ball_player: Dict[str, List[Tuple[str, float]]] = field(default_factory=dict)          # Dictionary mapping ball_id -> list of (player_id, squared_distance) tuples, nearest first
    min_squared_distance_player_player_calculation: float = 4 # upper limit despite its name: only calculate and store distances for player pairs that are within this squared distance to save on calculations and memory, since distant players won't interact with each other
    game_time: float = 0.0                                    # Game seconds elapsed
    delay_of_game_time_limit: float = 10.0                     # Limit of VolleyBall.delay_of_game_timer (m, not seconds) before a delay of game warning or penalty
    delay_of_game_velocity_x_threshold: float = 0.5              # Forward velocity (m per game second) the volleyball must exceed to avoid delay of game
    max_delay_of_game_warnings: int = 1                        # Number of warnings before penalty per team
    delay_of_game_warnings: Dict[int|str, int] = field(default_factory=lambda: {0: 0, 1: 0})  # Track warnings for each team
    no_delay_of_game_opponent_chaser_squared_distance_threshold: float = 4   # No delay of game with an opponent chaser/keeper this close to the volleyball
    no_delay_of_game_opponent_beater_squared_distance_threshold: float = 16  # Same for loaded opponent beaters; no effect, beater-volleyball distances are not calculated
    stalled_volleyball_time_limit: float = 10.0                # Game seconds a tackled carrier keeps the volleyball before it goes to the closest opponent chaser/keeper
    stalled_volleyball_countdown: float = 5.0                  # Last game seconds of the stalled volleyball limit counted down on the client
    stalled_volleyball_tackle_grace: float = 2.0               # Game seconds without a new tackle after which the carrier counts as no longer tackled
    turnover_throw_block_time: float = 3.0                     # Game seconds a player receiving a turnover ball cannot throw it
    throw_blocked_until: Dict[str, float] = field(default_factory=dict)  # player id -> game time until which throwing is blocked
    throw_charge_full_ticks: int = 10                          # ticks of charging until a throw has full strength
    throw_charges: Dict[str, ThrowCharge] = field(default_factory=dict)  # player id -> throw being charged
    stalled_turnover_tackle_immunity_time: float = 1.5         # Game seconds the player receiving a stalled volleyball turnover cannot be tackled
    is_stalled_turnover_pending: bool = False                  # True while the volleyball in turnover was turned over for being stalled
    tackle_immune_until: Dict[str, float] = field(default_factory=dict)  # player id -> game time until which the player cannot be tackled
    reset_drive_start_grace: float = 3.0                       # Game seconds after the start of a drive in which its initiator may move the volleyball back across restrictor lines without a reset
    alive_keeper_boundary_protection_time: float = 6.0         # Game seconds a keeper who made the volleyball alive cannot carry it out of bounds
    boundary_protected_until: Dict[str, float] = field(default_factory=dict)  # player id -> game time until which the player cannot carry the volleyball out of bounds
    third_dodgeball: str = None # id of the dead third dodgeball while the other two are with one team, else None
    third_dodgeball_team: str = None # team (0 or 1) which is assigned the third dodgeball
    potential_third_dodgeball_interference_kwargs: Dict[str, str] = field(default_factory=lambda: {'player_id': None, 'dodgeball_id': None}) # player and third dodgeball of a possible interference, which is none if a beat attempt succeeds in time
    beat_attempt_time_limit: float = 10.0                     # Game seconds a beat attempt may take before a potential interference is penalized
    flag_runner_floor_seconds: int = 1140  # Game seconds before flag runner can enter
    seeker_floor_seconds: int = 1200  # Game seconds before seeker can enter
    flag_runner_on_pitch: bool = False                         # Flag runner enters after flag_runner_floor_seconds
    seeker_on_pitch: bool = False                         # Seeker enters after seeker_floor_seconds
    is_overtime: bool = False                          # True if game is in overtime
    set_score: Optional[int] = None                           # Score that wins the overtime, None before the overtime
    flag_catched_team: Optional[int|str] = None               # Team that catched the flag
    flag_catch_continue_timer: float = 60                     # Game seconds left of the catch-resolution pause
    flag_catch_continue_timer_total: float = 60                # Length of that pause, so clients can stage their catch message on it
    dodgeball_catch_max_velocity: float = 0.0                  # Meters per game second, an opponent dodgeball this fast is never caught by a beater; 0: no catches
    dodgeball_catch_max_angle_deg: float = 90.0                # Same for a dodgeball coming from at least this angle to the way the beater faces
    dodgeball_catch_velocity_exponent: float = 2.0             # Exponent of the velocity part of the catch probability (DodgeballLogic.catch_probability)
    seekers_entered_time: Optional[float] = None               # Game time at which the seekers entered, None while they are not on pitch
    flag_runner_fatigue_per_minute: float = 0.0                # Share of its speed and acceleration the flag runner loses (and of the catch probability it gains) per game minute with the seekers on pitch
    flag_runner_midline_handicap_seconds: float = 300.0        # Game seconds after the seekers entered from which the flag runner stays close to the midline
    flag_runner_one_arm_handicap_seconds: float = 600.0        # Same for using one arm only
    flag_runner_runner_line_handicap_seconds: float = 900.0    # Same for also staying close to the volleyball runner starting line
    flag_runner_handicap_distance: float = 1.5                 # m, how far "close" is
    volleyball_runner_starting_y: float = 8.25                 # y of the volleyball runner starting line
    
    def add_player(self, player: Player) -> None:
        """Add a player to the game state. A keeper also becomes the keeper of their team."""
        self.players[player.id] = player
        if player.role == PlayerRole.KEEPER:
            if player.team == self.team_0:
                self.keeper_team_0 = player
            elif player.team == self.team_1:
                self.keeper_team_1 = player
    
    def remove_player(self, player_id: str) -> None:
        """Remove a player from the game state."""
        if player_id in self.players:
            del self.players[player_id]
            if self.keeper_team_0.id == player_id:
                self.keeper_team_0 = None
            elif self.keeper_team_1.id == player_id:
                self.keeper_team_1 = None
    
    def get_player(self, player_id: str) -> Optional[Player]:
        """Retrieve a player by ID."""
        return self.players.get(player_id)
    
    def get_players_by_team(self, team: int) -> List[Player]:
        """Get all players on a specific team."""
        return [p for p in self.players.values() if p.team == team]
    
    def get_players_by_role(self, role: PlayerRole, team: Optional[int] = None) -> List[Player]:
        """Get players with a specific role, optionally filtered by team."""
        players = [p for p in self.players.values() if p.role == role]
        if team is not None:
            players = [p for p in players if p.team == team]
        return players
    
    def add_ball(self, ball: Ball) -> None:
        """Add a ball to `balls` only. Use add_volleyball or add_dodgeball for the balls of a game."""
        self.balls[ball.id] = ball

    def add_volleyball(self, volleyball: VolleyBall) -> None:
        """Add the volleyball to the game state."""
        self.volleyball = volleyball
        self.balls[volleyball.id] = volleyball

    def add_dodgeball(self, dodgeball: DodgeBall) -> None:
        """Add a dodgeball to the game state."""
        self.dodgeballs.append(dodgeball)
        self.balls[dodgeball.id] = dodgeball
    
    def get_ball(self, ball_id: str) -> Optional[Ball]:
        """Retrieve a ball by ID."""
        return self.balls.get(ball_id)

    def add_flag_runner(self, flag_runner: FlagRunner) -> None:
        """Add a flag runner to the game state."""  
        self.flag_runner = flag_runner

    def update_score(self, team: int, points: int) -> None:
        """Add points to a team's score. Ends the game if the team reaches the set score in overtime."""
        if team in [0, 1]:
            self.score[team] += points
        # check if set score is reached and game is over
        if self.is_overtime and self.score[team] >= self.set_score:
            self.is_game_over = True
            self.is_game_live = False
    
    def block_turnover_throw(self, player_id: str) -> None:
        """Block throwing for a player who just picked up a turnover ball."""
        self.throw_blocked_until[player_id] = self.game_time + self.turnover_throw_block_time

    def grant_stalled_turnover_tackle_immunity(self, player_id: str) -> None:
        """Protect a player who just picked up a stalled volleyball turnover from tackles."""
        self.tackle_immune_until[player_id] = self.game_time + self.stalled_turnover_tackle_immunity_time

    def grant_boundary_protection(self, player_id: str) -> None:
        """Keep a keeper who just made the volleyball alive from carrying it out of bounds."""
        self.boundary_protected_until[player_id] = self.game_time + self.alive_keeper_boundary_protection_time

    def is_in_own_keeper_zone(self, player: Player) -> bool:
        """True while any part of the player is inside their team's keeper zone."""
        if player.team == self.team_0:
            return self.keeper_zone_x_0 >= player.position.x - player.radius
        return self.keeper_zone_x_1 <= player.position.x + player.radius

    def is_protected_keeper(self, player: Player) -> bool:
        """
        True for a keeper in their own keeper zone holding the volleyball in their first
        possession since the latest volleyball possession of the opponents. Cannot be tackled.
        """
        volleyball = self.volleyball
        if volleyball is None or player.role != PlayerRole.KEEPER or volleyball.holder_id != player.id:
            return False
        if volleyball.drive.protected_keeper_id != player.id:
            return False
        return self.is_in_own_keeper_zone(player)

    def update_game_time(self, dt: float) -> None:
        """
        Update elapsed game time and let the flag runner and the seekers enter once their floor times are reached.

        Args:
            dt: Game seconds since the last update.
        """
        self.game_time += dt
        # nobody enters by time in overtime
        if self.is_overtime:
            return
        if self.game_time >= self.flag_runner_floor_seconds:
            self.flag_runner_on_pitch = True
        if self.game_time >= self.seeker_floor_seconds:
            self.seeker_on_pitch = True
        if not self.seeker_on_pitch:
            self.seekers_entered_time = None
        elif self.seekers_entered_time is None:
            self.seekers_entered_time = self.game_time

    def seeker_phase_seconds(self) -> float:
        """Game seconds since the seekers entered, 0 while they are not on pitch."""
        if not self.seeker_on_pitch or self.seekers_entered_time is None:
            return 0.0
        return max(0.0, self.game_time - self.seekers_entered_time)

    def is_flag_runner_one_armed(self) -> bool:
        """Whether the flag runner may use one arm only by now."""
        return self.flag_runner_on_pitch and self.seeker_phase_seconds() >= self.flag_runner_one_arm_handicap_seconds

    def update_player(self, player: Player) -> None:
        """
        Replace the player with the same id and update the keepers of the teams. Unknown ids are ignored.

        The old role and team are read from the stored player, so they must not have been changed in place before.
        """
        if player.id in self.players:
            previous_player = self.players[player.id]
            if previous_player.role == PlayerRole.KEEPER:
                if previous_player.team == self.team_0:
                    self.keeper_team_0 = None
                elif previous_player.team == self.team_1:
                    self.keeper_team_1 = None
            if player.role == PlayerRole.KEEPER:
                if player.team == self.team_0:
                    self.keeper_team_0 = player
                elif player.team == self.team_1:
                    self.keeper_team_1 = player
            self.players[player.id] = player

    def copy(self) -> 'GameState':
        """
        Return a copy with own players, balls and flag runner. Needs a volleyball.

        Not a full deep copy: the boundaries, the hoops and the score list are shared with the original.
        `volleyball` and `dodgeballs` are other objects than the entries in `balls`. The keepers, the squared
        distances and the distance thresholds are not copied and have their default values.
        """
        return GameState(
            is_game_live=self.is_game_live,
            is_game_over=self.is_game_over,
            boundaries_x=self.boundaries_x,
            boundaries_y=self.boundaries_y,
            keeper_zone_x_0=self.keeper_zone_x_0,
            keeper_zone_x_1=self.keeper_zone_x_1,
            midline_x=self.midline_x,
            players={pid: player.copy() for pid, player in self.players.items()},
            balls={bid: ball.copy() for bid, ball in self.balls.items()},
            volleyball=self.volleyball.copy(),
            dodgeballs=[dodgeball.copy() for dodgeball in self.dodgeballs],
            hoops=self.hoops,
            flag_runner=self.flag_runner.copy() if self.flag_runner is not None else None,
            flag_runner_on_pitch=self.flag_runner_on_pitch,
            score=self.score,
            max_player_radius=self.max_player_radius,
            game_time=self.game_time,
            delay_of_game_time_limit=self.delay_of_game_time_limit,
            delay_of_game_velocity_x_threshold=self.delay_of_game_velocity_x_threshold,
            max_delay_of_game_warnings=self.max_delay_of_game_warnings,
            delay_of_game_warnings=self.delay_of_game_warnings.copy(),
            stalled_volleyball_time_limit=self.stalled_volleyball_time_limit,
            stalled_volleyball_countdown=self.stalled_volleyball_countdown,
            stalled_volleyball_tackle_grace=self.stalled_volleyball_tackle_grace,
            turnover_throw_block_time=self.turnover_throw_block_time,
            throw_blocked_until=self.throw_blocked_until.copy(),
            throw_charge_full_ticks=self.throw_charge_full_ticks,
            throw_charges={player_id: charge.copy() for player_id, charge in self.throw_charges.items()},
            stalled_turnover_tackle_immunity_time=self.stalled_turnover_tackle_immunity_time,
            is_stalled_turnover_pending=self.is_stalled_turnover_pending,
            tackle_immune_until=self.tackle_immune_until.copy(),
            reset_drive_start_grace=self.reset_drive_start_grace,
            alive_keeper_boundary_protection_time=self.alive_keeper_boundary_protection_time,
            boundary_protected_until=self.boundary_protected_until.copy(),
            third_dodgeball=self.third_dodgeball,
            third_dodgeball_team=self.third_dodgeball_team,
            potential_third_dodgeball_interference_kwargs=(
                self.potential_third_dodgeball_interference_kwargs.copy()
                if self.potential_third_dodgeball_interference_kwargs is not None
                else None
            ),
            beat_attempt_time_limit=self.beat_attempt_time_limit,
            seeker_on_pitch=self.seeker_on_pitch,
            set_score=self.set_score,
            seeker_floor_seconds=self.seeker_floor_seconds,
            flag_runner_floor_seconds=self.flag_runner_floor_seconds,
            is_overtime=self.is_overtime,
            flag_catched_team=self.flag_catched_team,
            flag_catch_continue_timer=self.flag_catch_continue_timer,
            flag_catch_continue_timer_total=self.flag_catch_continue_timer_total,
            dodgeball_catch_max_velocity=self.dodgeball_catch_max_velocity,
            dodgeball_catch_max_angle_deg=self.dodgeball_catch_max_angle_deg,
            dodgeball_catch_velocity_exponent=self.dodgeball_catch_velocity_exponent,
            seekers_entered_time=self.seekers_entered_time,
            flag_runner_fatigue_per_minute=self.flag_runner_fatigue_per_minute,
            flag_runner_midline_handicap_seconds=self.flag_runner_midline_handicap_seconds,
            flag_runner_one_arm_handicap_seconds=self.flag_runner_one_arm_handicap_seconds,
            flag_runner_runner_line_handicap_seconds=self.flag_runner_runner_line_handicap_seconds,
            flag_runner_handicap_distance=self.flag_runner_handicap_distance,
            volleyball_runner_starting_y=self.volleyball_runner_starting_y
        )

    def __copy__(self) -> 'GameState':
        return self.copy()

    def __deepcopy__(self, memo: dict[int, object]) -> 'GameState':
        copied = self.copy()
        memo[id(self)] = copied
        return copied
    
    def serialize_dynamic_attributes(self) -> dict:
        """
        Serialize only the dynamic attributes (modified by game_logic) of the game state.
        In addition the squared distance dictionaries are not included. Their main purpose is to speed up calculations in game_logic,
        but they do not contain any additional information.
        The throw charges, the throw and tackle block times, the boundary protection and is_stalled_turnover_pending are not included either.

        This allows more efficient logging. The values are the live objects, not copies.
        """
        # RoomJsonlLogger encodes this dict positionally and RoomJsonlStateReader decodes it by
        # these same keys. Append new keys at the end: removing or moving a key invalidates
        # already written state logs.
        return {
            "is_game_live": self.is_game_live,
            "is_game_over": self.is_game_over,
            # "boundaries_x": self.boundaries_x,
            # "boundaries_y": self.boundaries_y,
            # "keeper_zone_x_0": self.keeper_zone_x_0,
            # "keeper_zone_x_1": self.keeper_zone_x_1,
            # "midline_x": self.midline_x,
            # "team_0": self.team_0,
            # "team_1": self.team_1,
            "players": self.players,
            "balls": self.balls,
            "volleyball": self.volleyball,
            "dodgeballs": self.dodgeballs,
            "score": self.score,
            "game_time": self.game_time,
            "delay_of_game_warnings": self.delay_of_game_warnings,
            "third_dodgeball": self.third_dodgeball,
            "third_dodgeball_team": self.third_dodgeball_team,
            "potential_third_dodgeball_interference_kwargs": self.potential_third_dodgeball_interference_kwargs,
            "seeker_on_pitch": self.seeker_on_pitch,
            "set_score": self.set_score,
            # Appended at the end on purpose: RoomJsonlLogger encodes this dict positionally,
            # so inserting anywhere else would misalign already written state logs.
            "flag_runner": self.flag_runner,
            "flag_runner_on_pitch": self.flag_runner_on_pitch,
            "is_overtime": self.is_overtime,
            "flag_catched_team": self.flag_catched_team,
            "flag_catch_continue_timer": self.flag_catch_continue_timer
        }

    def serialize_to_broadcast(self) -> dict:
        """
        Convert the parts of the game state the clients need to a JSON-serializable dict.

        Sent once per connection in the initial_state message; the updates of each tick are binary.
        """
        return {
            "is_game_live": self.is_game_live,
            "is_game_over": self.is_game_over,
            "players": {pid: p.serialize() for pid, p in self.players.items()},
            "balls": {bid: b.serialize() for bid, b in self.balls.items()},
            "hoops": {hid: h.serialize() for hid, h in self.hoops.items()},
            "flag_runner": self.flag_runner.serialize() if self.flag_runner is not None else None,
            "score": self.score,
            "game_time": self.game_time,
            "flag_runner_on_pitch": self.flag_runner_on_pitch,
            "seeker_on_pitch": self.seeker_on_pitch,
            "set_score": self.set_score,
            "is_overtime": self.is_overtime,
            "flag_catched_team": self.flag_catched_team,
            "flag_catch_continue_timer": self.flag_catch_continue_timer,
            # Static, but the client needs it to know where half of the pause is.
            "flag_catch_continue_timer_total": self.flag_catch_continue_timer_total
            # "game_phase": self.game_phase
        }