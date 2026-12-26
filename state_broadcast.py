"""
What the game page is told about a game: the binary state of a tick and the constants it draws with.
Shared by the running games (main.py) and the replays (game_replay.py).
"""
import struct
from typing import Collection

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
    """The arguments of build_binary_state that are not part of the game state: (tackling_ids, tackled_ids, stalled_countdown)."""
    contact_logic = game_logic.physical_contact_logic
    stalled_countdown = game_logic.volleyball_logic.stalled_volleyball_countdown()
    # the tackles of this tick, unless the match is held (then no tick clears them)
    if not gs.is_game_live:
        return (), (), stalled_countdown
    return contact_logic.tackling_ids, contact_logic.tackled_ids, stalled_countdown


def build_binary_state(gs: GameState, tackling_ids: Collection[str], tackled_ids: Collection[str], stalled_countdown: int) -> bytes:
    """Build a compact binary representation of dynamic entities.

    `tackling_ids`, `tackled_ids` and `stalled_countdown` come from the game logic (see live_extras)
    or, for a replay, from the room log. Written as the state updates of a running game and as the
    frames of a replay (game_replay.py); decoded by parseBinaryState in network.js.

    Format (little-endian):
    - uint8: version (9)
    - uint8: player_count
    - uint8: ball_count
    - float16: game_time
    - uint8 score team 0, uint8 score team 1
    - for each player: float16 x, float16 y, float16 vx, float16 vy, uint8 flags
        flags bit0 = is_knocked_out, bit1 = has_ball, bit2 = dodgeball_immunity, bit3 = is_claiming,
        bit4 = is tackling an opponent, bit5 = is being tackled (both only for looks)
    - for each ball: float16 x, float16 y, float16 vx, float16 vy, uint8 holder_flag,
        uint8 state flags, uint8 possession (0=None, 1=team_0, 2=team_1)
        state flags bit0 = is_dead, bit1 = in turnover (flies to its receiver, cannot beat; only for looks)
    - uint8 delay-of-game bin, uint8 volleyball possession
    - uint8 flag seeker phase flags
        flags bit0 = flag_runner_on_pitch, bit1 = seeker_on_pitch
    - float16 flag runner x, y, vx, vy (zeros when there is no flag runner)
    - uint8 match flags
        flags bit0 = is_game_live, bit1 = is_game_over, bit2 = is_overtime
    - uint8 flag_catched_team (0=None, 1=team_0, 2=team_1)
    - float16 flag_catch_continue_timer (game seconds left of the catch pause)
    - uint8 set_score (255 = None)
    - uint8 third_dodgeball_team (0=None, 1=team_0, 2=team_1)
    - uint8 third dodgeball index into balls_order (255 = None)
    - uint8 stalled volleyball countdown (whole game seconds left, 0 = no countdown)

    For a running game the caller appends two more uint8 per client: the index of the player that
    client controls (255 = none) and the ticks charged of that player's throw
    (0 = not charging; version 9). These trailing bytes are the only per-client
    part of the payload, so the rest is built once per room per tick.

    Clients must use the `players_order` and `balls_order` arrays sent in the
    initial_state message to map these items to entity ids.

    Note: this uses the struct 'e' format (half-precision). Requires Python
    3.6+ where 'e' is supported by the `struct` module.
    """
    players = list(gs.players.values())
    balls = list(gs.balls.values())

    buf = bytearray()
    # header (version 8 adds the stalled volleyball countdown, version 9 the per-client throw charge)
    buf += struct.pack('<B', 9)
    buf += struct.pack('<B', len(players))
    buf += struct.pack('<B', len(balls))
    buf += struct.pack('<e', float(gs.game_time))
    # include current score for both teams as two uint8 values
    try:
        score_list = getattr(gs, 'score', None)
        if score_list and len(score_list) >= 2:
            s0 = int(score_list[0])
            s1 = int(score_list[1])
        else:
            s0 = 0
            s1 = 0
    except Exception:
        s0 = 0
        s1 = 0
    buf += struct.pack('<BB', s0, s1)

    # players: x,y,vx,vy + flags
    for p in players: # TODO: send only updates when changed, also in game-client
        px = float(getattr(p.position, 'x', 0.0))
        py = float(getattr(p.position, 'y', 0.0))
        vx = float(getattr(p.velocity, 'x', 0.0))
        vy = float(getattr(p.velocity, 'y', 0.0))
        buf += struct.pack('<eeee', px, py, vx, vy)
        flags = (1 if getattr(p, 'is_knocked_out', False) else 0) | ((1 if getattr(p, 'has_ball', False) else 0) << 1) | ((1 if getattr(p, 'dodgeball_immunity', False) else 0) << 2) | ((1 if getattr(p, 'is_claiming', False) else 0) << 3)
        flags |= ((1 if p.id in tackling_ids else 0) << 4) | ((1 if p.id in tackled_ids else 0) << 5)
        buf += struct.pack('<B', flags)

    # balls: x,y,vx,vy + holder_flag + state flags + possession_team
    for b in balls:
        bx = float(getattr(b.position, 'x', 0.0))
        by = float(getattr(b.position, 'y', 0.0))
        bvx = float(getattr(b.velocity, 'x', 0.0))
        bvy = float(getattr(b.velocity, 'y', 0.0))
        buf += struct.pack('<eeee', bx, by, bvx, bvy)
        buf += struct.pack('<B', 1 if getattr(b, 'holder_id', None) else 0)
        buf += struct.pack('<B', (1 if getattr(b, 'is_dead', None) else 0) | ((1 if getattr(b, 'turnover_to_player', None) is not None else 0) << 1))
        # encode possession team: 0=None, 1=team_0, 2=team_1
        poss_code = 0
        try:
            poss = getattr(b, 'possession_team', None)
            if poss == 0:
                poss_code = 1
            elif poss == 1:
                poss_code = 2
        except Exception:
            poss_code = 0
        buf += struct.pack('<B', int(poss_code))

    # compute and append an 8-bin delay-of-game indicator for volleyball
    try:
        # remaining time until delay-of-game limit
        delay_limit = float(getattr(gs, 'delay_of_game_time_limit', 0.0) or 0.0)
        volleyball = None
        # prefer GameState helper if available
        try:
            volleyball = gs.volleyball
        except Exception:
            volleyball = None
        v_delay = float(getattr(volleyball, 'delay_of_game_timer', 0.0) or 0.0) if volleyball else 0.0
        if delay_limit > 0.0:
            remaining = max(0.0, delay_limit - v_delay)
            frac = remaining / delay_limit
            # bin 0 means no significant delay (safe), 7 means near limit
            bin_index = int((1.0 - frac) * 8.0)
            if bin_index < 0:
                bin_index = 0
            if bin_index > 7:
                bin_index = 7
        else:
            bin_index = 0
    except Exception:
        bin_index = 0

    # encode volleyball possession: 0=None, 1=team_0, 2=team_1
    possession_code = 0
    try:
        if volleyball:
            poss = getattr(volleyball, 'possession_team', None)
            if poss == 0:
                possession_code = 1
            elif poss == 1:
                possession_code = 2
    except Exception:
        pass

    buf += struct.pack('<B', int(bin_index))
    buf += struct.pack('<B', int(possession_code))

    # flag seeker phase: visibility flags plus the flag runner's kinematics
    phase_flags = (1 if getattr(gs, 'flag_runner_on_pitch', False) else 0) | ((1 if getattr(gs, 'seeker_on_pitch', False) else 0) << 1)
    buf += struct.pack('<B', phase_flags)
    flag_runner = getattr(gs, 'flag_runner', None)
    if flag_runner is not None:
        buf += struct.pack(
            '<eeee',
            float(flag_runner.position.x),
            float(flag_runner.position.y),
            float(flag_runner.velocity.x),
            float(flag_runner.velocity.y),
        )
    else:
        buf += struct.pack('<eeee', 0.0, 0.0, 0.0, 0.0)

    # flag catch: everything the client needs to render the catch-review popup,
    # the game over box and the star on the catching team's score.
    match_flags = (
        (1 if getattr(gs, 'is_game_live', True) else 0)
        | ((1 if getattr(gs, 'is_game_over', False) else 0) << 1)
        | ((1 if getattr(gs, 'is_overtime', False) else 0) << 2)
    )
    buf += struct.pack('<B', match_flags)
    flag_catched_team = getattr(gs, 'flag_catched_team', None)
    if flag_catched_team == 0:
        catched_team_code = 1
    elif flag_catched_team == 1:
        catched_team_code = 2
    else:
        catched_team_code = 0
    buf += struct.pack('<B', catched_team_code)
    buf += struct.pack('<e', max(0.0, float(getattr(gs, 'flag_catch_continue_timer', 0.0) or 0.0)))
    set_score = getattr(gs, 'set_score', None)
    # 255 stands for "no set score yet"; a real set score is the other team's score at the flag catch plus 3.
    buf += struct.pack('<B', 255 if set_score is None else min(254, max(0, int(set_score))))
    # third dodgeball team: lets the client offer the claim action to its beaters
    third_dodgeball_team = getattr(gs, 'third_dodgeball_team', None) if getattr(gs, 'third_dodgeball', None) is not None else None
    if third_dodgeball_team == 0:
        third_dodgeball_team_code = 1
    elif third_dodgeball_team == 1:
        third_dodgeball_team_code = 2
    else:
        third_dodgeball_team_code = 0
    buf += struct.pack('<B', third_dodgeball_team_code)
    # which ball it is, for the claim line drawn to it
    third_dodgeball_id = getattr(gs, 'third_dodgeball', None)
    third_dodgeball_index = 255
    for index, ball in enumerate(balls):
        if ball.id == third_dodgeball_id:
            third_dodgeball_index = index
            break
    buf += struct.pack('<B', third_dodgeball_index)
    # stalled volleyball: seconds counted down next to the volleyball of a tackled carrier
    buf += struct.pack('<B', min(255, stalled_countdown))

    return bytes(buf)
