"""
What the game page is told about a game: the binary states of its ticks and the constants it draws with.
Shared by the running games (main.py) and the replays (game_replay.py).
"""
import struct
from typing import Collection, Optional

from config import Config
from core.game_state import GameState


def tick_time_seconds() -> float:
    """Game seconds per server tick."""
    return (1.0 / Config.FPS) * Config.GAME_TIME_TO_REAL_TIME_RATIO


def client_config() -> dict:
    """The part of the server's Config the clients need to draw to scale (`config` of initial_state)."""
    return {
        "pitch_length": Config.PITCH_LENGTH,
        "pitch_width": Config.PITCH_WIDTH,
        "keeper_zone_x": Config.KEEPER_ZONE_X,
        "hoop_radius": Config.HOOP_RADIUS * 2,  # convert to diameter-like value
        "hoop_thickness": Config.HOOP_THICKNESS,
        "player_radius": Config.PLAYER_RADIUS,
        "volleyball_radius": Config.VOLLEYBALL_RADIUS,
        "dodgeball_radius": Config.DODGEBALL_RADIUS,
        "dodgeball_dead_velocity_threshold": Config.DODGEBALL_DEAD_VELOCITY_THRESHOLD,
        "ball_deacceleration_rate": Config.BALL_DEACCELERATION_RATE,
        "flag_runner_radius": Config.FLAG_RUNNER_RADIUS,
        # lets the client turn game-time timers (e.g. flag_catch_continue_timer)
        # into real seconds for on-screen countdowns
        "game_time_to_real_time_ratio": Config.GAME_TIME_TO_REAL_TIME_RATIO,
    }


def live_extras(gs: GameState, game_logic) -> tuple[Collection[str], Collection[str], int]:
    """The arguments of StateEncoder.encode that are not part of the game state: (tackling_ids, tackled_ids, stalled_countdown)."""
    contact_logic = game_logic.physical_contact_logic
    stalled_countdown = game_logic.volleyball_logic.stalled_volleyball_countdown()
    # the tackles of this tick, unless the match is held (then no tick clears them)
    if not gs.is_game_live:
        return (), (), stalled_countdown
    return contact_logic.tackling_ids, contact_logic.tackled_ids, stalled_countdown


# Units of the state stream, the same as in client/js_game-client/state_stream.js
STREAM_VERSION = 10
POSITION_UNITS = 256        # per m
FIGURE_VELOCITY_UNITS = 64  # per m per game second, players and flag runner: up to 1.98
BALL_VELOCITY_UNITS = 28    # balls: up to 4.53, the fastest throw is Config.PLAYER_THROW_VELOCITY
TIME_UNITS = 1000           # per game second
TIMER_UNITS = 100           # per game second, of the flag catch pause

# Bits of the first byte of a frame
FRAME_FULL = 1
FRAME_RARE = 2
FRAME_TIME = 4
FRAME_CLIENT = 8
# Bits of an entity in a frame with changes
ENTITY_VELOCITY = 1
ENTITY_CORRECTION = 2
ENTITY_POSITION = 4
ENTITY_FLAGS = 8

_ENTITY_ROW = struct.Struct('<hhbbB')
_FULL_HEADER = struct.Struct('<BBBIIH')
_CORRECTION_TOLERANCE = 1   # position units


def _clamp(value: int, limit: int) -> int:
    return max(-limit, min(limit, value))


def _team_code(team) -> int:
    """0 = None, 1 = team 0, 2 = team 1."""
    return 1 if team == 0 else 2 if team == 1 else 0


def _delay_bin(gs: GameState) -> int:
    """How much of the delay of game limit is used up, in eighths (0-7)."""
    limit = float(gs.delay_of_game_time_limit or 0.0)
    if limit <= 0.0 or gs.volleyball is None:
        return 0
    return max(0, min(7, int(gs.volleyball.delay_of_game_timer / limit * 8.0)))


def _rare_values(gs: GameState, stalled_countdown: int) -> bytes:
    """The bytes that seldom change, see StateEncoder."""
    third_dodgeball_index = 255
    if gs.third_dodgeball is not None:
        for index, ball_id in enumerate(gs.balls):
            if ball_id == gs.third_dodgeball:
                third_dodgeball_index = index
                break
    timer = min(65535, round(max(0.0, float(gs.flag_catch_continue_timer or 0.0)) * TIMER_UNITS))
    return bytes((
        min(255, int(gs.score[0])),
        min(255, int(gs.score[1])),
        _delay_bin(gs),
        _team_code(gs.volleyball.possession_team) if gs.volleyball is not None else 0,
        bool(gs.flag_runner_on_pitch) | bool(gs.seeker_on_pitch) << 1 | bool(gs.is_flag_runner_one_armed()) << 2,
        bool(gs.is_game_live) | bool(gs.is_game_over) << 1 | bool(gs.is_overtime) << 2,
        _team_code(gs.flag_catched_team),
        # 255 stands for "no set score yet"; a real set score is the other team's score at the flag catch plus 3.
        255 if gs.set_score is None else min(254, max(0, int(gs.set_score))),
        # lets the client offer the claim action to the beaters of that team
        _team_code(gs.third_dodgeball_team) if gs.third_dodgeball is not None else 0,
        third_dodgeball_index,
        min(255, stalled_countdown),
        timer & 255,
        timer >> 8,
    ))


class StateEncoder:
    """
    Turns the states of a game into the binary frames for the clients, one per tick.

    A receiver first needs a full frame; after that the changes are enough, as long as it gets every
    frame in order. Both sides predict where everything is one tick later, so mostly only new
    velocities are sent. The decoder is client/js_game-client/state_stream.js.

    Frame (little-endian):
    - uint8 what it holds: bit0 = full frame, bit1 = rare values, bit2 = game time, bit3 = client bytes
    - full frame only: uint8 version, uint8 number of players, uint8 number of balls, uint32 and uint32
      prediction factors of figures and balls, uint16 length of a tick (TIME_UNITS)
    - rare values, if bit1: in a full frame all 13 bytes, else uint16 with a bit per changed byte, then those bytes.
        score of team 0, score of team 1; delay-of-game bin (0-7); volleyball possession;
        phase (bit0 = flag runner on pitch, bit1 = seekers on pitch, bit2 = flag runner uses one arm only, for looks);
        match (bit0 = is_game_live, bit1 = is_game_over, bit2 = is_overtime);
        flag_catched_team; set score (255 = None); third dodgeball team; its index into balls_order (255 = None);
        stalled volleyball countdown (whole game seconds left, 0 = none);
        flag catch pause left (2 bytes, TIMER_UNITS). Teams are 0 = None, 1 = team 0, 2 = team 1.
    - uint32 game time (TIME_UNITS), if bit2. Without it, a tick has passed if the game is live
    - players, balls, flag runner (always there, zeros without one):
      full frame: each int16 x, int16 y (POSITION_UNITS), int8 vx, int8 vy (*_VELOCITY_UNITS), uint8 flags.
      Else first 4 bits per entity (ENTITY_*, the first one in the lower half of a byte), then per entity
      what they announce: new velocity (2 int8), correction of the predicted position (2 int8) or a new
      position (2 int16), new flags (uint8)
        player flags bit0 = is_knocked_out, bit1 = has_ball, bit2 = dodgeball_immunity, bit3 = is_claiming,
            bit4 = is tackling an opponent, bit5 = is being tackled (both only for looks)
        ball flags bit0 = held, bit1 = is_dead, bit2 = in turnover (flies to its receiver, cannot beat; only
            for looks), bits 3-4 = possession team
    - client bytes, if bit3 (see with_client_bytes): uint8 index of the player the client controls (255 = none),
      uint8 ticks charged of that player's throw (0 = not charging)

    Prediction: while the game is live, position += (velocity * factor + 32768) >> 16 per tick, with the
    new velocity. It is off by at most _CORRECTION_TOLERANCE, otherwise a correction is sent.

    Clients must use the `players_order` and `balls_order` arrays sent in the initial_state message to map
    the entities to ids.
    """

    def __init__(self, time_tolerance: float = 0.02):
        """`time_tolerance`: game seconds the predicted game time may be off before it is sent."""
        tick = tick_time_seconds()
        self._figure_factor = round(tick * POSITION_UNITS / FIGURE_VELOCITY_UNITS * 65536)
        self._ball_factor = round(tick * POSITION_UNITS / BALL_VELOCITY_UNITS * 65536)
        self._tick_time = round(tick * TIME_UNITS)
        self._time_tolerance = round(time_tolerance * TIME_UNITS)
        # What a receiver of all frames knows: per entity [x, y, vx, vy, flags], in the units of the stream
        self._ids: Optional[tuple] = None
        self._entities: list[list[int]] = []
        self._rare = b''
        self._time = 0

    def encode(self, gs: GameState, tackling_ids: Collection[str], tackled_ids: Collection[str],
               stalled_countdown: int) -> tuple[Optional[bytes], bool]:
        """
        Take over the next state; call it once per tick.

        `tackling_ids`, `tackled_ids` and `stalled_countdown` come from the game logic (see live_extras)
        or, for a replay, from the room log.

        Returns:
            (the frame with the changes, whether anything changed). The frame is None if everybody needs a
            full one (full_frame): for the first state, and when players or balls were added or removed.
        """
        rare = _rare_values(gs, stalled_countdown)
        time = round(gs.game_time * TIME_UNITS)
        entities = self._targets(gs, tackling_ids, tackled_ids)
        ids = (tuple(gs.players), tuple(gs.balls))
        if ids != self._ids:
            self._ids, self._entities, self._rare, self._time = ids, entities, rare, time
            return None, True

        is_live = gs.is_game_live
        content = 0
        head = bytearray()
        if rare != self._rare:
            content |= FRAME_RARE
            changed = [index for index in range(len(rare)) if rare[index] != self._rare[index]]
            head += sum(1 << index for index in changed).to_bytes(2, 'little')
            head += bytes([rare[index] for index in changed])
            self._rare = rare
        if is_live:
            self._time += self._tick_time
        if abs(time - self._time) > self._time_tolerance:
            content |= FRAME_TIME
            head += time.to_bytes(4, 'little')
            self._time = time

        bits = []
        rows = bytearray()
        first_ball = len(gs.players)
        flag_runner = first_ball + len(gs.balls)
        for index, target in enumerate(entities):
            factor = (self._ball_factor if first_ball <= index < flag_runner else self._figure_factor) if is_live else 0
            bits.append(self._encode_entity(self._entities[index], target, factor, rows))
        if len(bits) % 2:
            bits.append(0)
        masks = bytes([low | high << 4 for low, high in zip(bits[::2], bits[1::2])])
        return bytes((content,)) + head + masks + rows, bool(content or rows or is_live)

    @staticmethod
    def _encode_entity(known: list[int], target: list[int], factor: int, rows: bytearray) -> int:
        """Move `known` on to `target` like the receiver does; append what that needs to `rows` and return its bits."""
        x, y, vx, vy, flags = target
        bits = 0
        if vx != known[2] or vy != known[3]:
            bits = ENTITY_VELOCITY
            rows += bytes((vx & 255, vy & 255))
            known[2] = vx
            known[3] = vy
        predicted_x = known[0] + (vx * factor + 32768 >> 16)
        predicted_y = known[1] + (vy * factor + 32768 >> 16)
        dx = x - predicted_x
        dy = y - predicted_y
        if -_CORRECTION_TOLERANCE <= dx <= _CORRECTION_TOLERANCE and -_CORRECTION_TOLERANCE <= dy <= _CORRECTION_TOLERANCE:
            known[0] = predicted_x
            known[1] = predicted_y
        else:
            if -128 <= dx < 128 and -128 <= dy < 128:
                bits |= ENTITY_CORRECTION
                rows += bytes((dx & 255, dy & 255))
            else:
                bits |= ENTITY_POSITION
                rows += struct.pack('<hh', x, y)
            known[0] = x
            known[1] = y
        if flags != known[4]:
            bits |= ENTITY_FLAGS
            rows.append(flags)
            known[4] = flags
        return bits

    @staticmethod
    def _targets(gs: GameState, tackling_ids: Collection[str], tackled_ids: Collection[str]) -> list[list[int]]:
        """[x, y, vx, vy, flags] of players, balls and flag runner in the units of the stream."""
        def row(entity, velocity_units: int, flags: int) -> list[int]:
            position, velocity = entity.position, entity.velocity
            return [
                _clamp(round(position.x * POSITION_UNITS), 32767), _clamp(round(position.y * POSITION_UNITS), 32767),
                _clamp(round(velocity.x * velocity_units), 127), _clamp(round(velocity.y * velocity_units), 127), flags,
            ]

        rows = [
            row(player, FIGURE_VELOCITY_UNITS,
                bool(player.is_knocked_out) | bool(player.has_ball) << 1 | bool(player.dodgeball_immunity) << 2
                | bool(player.is_claiming) << 3 | (player_id in tackling_ids) << 4 | (player_id in tackled_ids) << 5)
            for player_id, player in gs.players.items()
        ]
        rows += [
            row(ball, BALL_VELOCITY_UNITS,
                bool(ball.holder_id) | bool(getattr(ball, 'is_dead', False)) << 1
                | (ball.turnover_to_player is not None) << 2 | _team_code(ball.possession_team) << 3)
            for ball in gs.balls.values()
        ]
        rows.append(row(gs.flag_runner, FIGURE_VELOCITY_UNITS, 0) if gs.flag_runner is not None else [0] * 5)
        return rows

    def full_frame(self) -> bytes:
        """The state encoded last, for a receiver without the frames before."""
        n_balls = len(self._ids[1])
        return (
            bytes((FRAME_FULL | FRAME_RARE | FRAME_TIME,))
            + _FULL_HEADER.pack(STREAM_VERSION, len(self._ids[0]), n_balls, self._figure_factor, self._ball_factor, self._tick_time)
            + self._rare + self._time.to_bytes(4, 'little')
            + b''.join(_ENTITY_ROW.pack(*entity) for entity in self._entities)
        )


def with_client_bytes(frame: bytes, client_bytes: bytes) -> bytes:
    """`frame` with the two bytes for one client (see StateEncoder), everything else is the same for all."""
    return bytes((frame[0] | FRAME_CLIENT,)) + frame[1:] + client_bytes
