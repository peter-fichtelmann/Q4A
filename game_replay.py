"""
Recordings of finished games for the replay room (client/replay/), rebuilt from the room logs.

A recording is gzipped: uint32 (little-endian) length of the JSON header, the header, then one frame
per tick, each after its length as uint16. They are the binary states of a running game (StateEncoder in
state_broadcast.py): a full one first, then only the changes. The client decodes them all at the start,
so that it can jump to any of them. The header holds
    initial          the fields of the initial_state message that do not change: game_state, players_order,
                     balls_order, looks, config, tick_time_seconds
    names            [{frame, team_names, human_names}], valid from that frame on
    events           [{frame, type, ...}] in order of time. For the timeline: goal and catch (team, score),
                     flag_runner, seekers, overtime (set_score), game_over (score), penalty_turnover (rule).
                     reset, inbounding and delay_of_game_warning are only announced. Referee calls keep the fields sent to the clients.
    stats            [{frame, teams: {0, 1}, players, users}], the statistics from that frame on: the numbers of
                     GameRoom.stats_message, first all of them, then only the values that changed
    frame_count

The recording ends when the game is over, and the pause after a flag catch, in which nothing moves,
is cut to CATCH_PAUSE_SECONDS. Logs from before the event records have no names, referee calls or tackles.
The statistics are counted from the states (replay_stats.py).

Rebuilding takes seconds, so the server does it in a process of its own (python -m game_replay
<state log> <recording>) and keeps the result in game_data/replays.
"""
import asyncio
import gzip
import json
import logging
import os
import re
import struct
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Dict, Optional

from config import Config
from room_jsonl_logger import RoomJsonlStateReader
from replay_stats import ReplayStats, changed_values
from state_broadcast import StateEncoder, client_config, tick_time_seconds

logger = logging.getLogger('quadball')

LOGS_DIR = Path('game_data') / 'logs'
REPLAYS_DIR = Path('game_data') / 'replays'
# Part of the file names: raise it when the format changes, so that older recordings are rebuilt.
FORMAT_VERSION = 3
CATCH_PAUSE_SECONDS = 2.0  # real seconds
# Game seconds the clock may be off. The logs have the time in steps of up to 1 s, so without this it would
# have to be sent with nearly every frame.
TIME_TOLERANCE = 0.6
STATS_INTERVAL_SECONDS = 1.0  # real seconds, between the statistics while nothing but times and distances changes
BUILD_TIMEOUT_SECONDS = 300
EXIT_CODE_NOT_OVER = 3
ROOM_ID_RE = re.compile(r'[0-9a-f]{8}')

# One build at a time: they take a whole processor core, which the running games need too.
_build_lock: Optional[asyncio.Lock] = None


class ReplayError(Exception):
    """No recording can be delivered; `code` goes to the client, `status` is the HTTP status."""

    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code = code
        self.status = status


class GameNotOverError(Exception):
    """The log ends before the game does."""


# ==================== REBUILDING A GAME ====================

def _state_events(before: Optional[dict], now: dict) -> list[dict]:
    """The events between two consecutive ticks, given what _event_facts found in them."""
    if before is None:
        return []
    events = []
    is_catch = now['caught'] is not None and before['caught'] is None
    if is_catch:
        events.append({'type': 'catch', 'team': now['caught'], 'score': now['score']})
    else:
        for team in (0, 1):
            if now['score'][team] > before['score'][team]:
                events.append({'type': 'goal', 'team': team, 'score': now['score']})
    if now['runner'] and not before['runner']:
        events.append({'type': 'flag_runner'})
    if now['seekers'] and not before['seekers']:
        events.append({'type': 'seekers'})
    # overtime is decided with the catch and starts when play goes on
    if now['overtime'] and now['live'] and not before['live']:
        events.append({'type': 'overtime', 'set_score': now['set_score']})
    if now['over'] and not before['over']:
        events.append({'type': 'game_over', 'score': now['score']})
    return events


def _event_facts(state) -> dict:
    return {
        'score': list(state.score),
        'caught': state.flag_catched_team,
        'runner': bool(state.flag_runner_on_pitch),
        'seekers': bool(state.seeker_on_pitch),
        'overtime': bool(state.is_overtime),
        'set_score': state.set_score,
        'live': bool(state.is_game_live),
        'over': bool(state.is_game_over),
    }


def build_replay(log_path) -> bytes:
    """The recording (not zipped) of the game in a state log. Raises GameNotOverError when it was not finished."""
    reader = RoomJsonlStateReader(log_path)
    pause_frames = round(CATCH_PAUSE_SECONDS * Config.FPS)
    initial = None
    names: list[dict] = []
    events: list[dict] = []
    frames: list[bytes] = []
    encoder = StateEncoder(TIME_TOLERANCE)
    extras = {'tackling': (), 'tackled': (), 'stalled_countdown': 0}
    looks: dict = {}
    facts = None
    held_frames = 0  # ticks the match has been stopped for
    events_read = 0
    stats: Optional[ReplayStats] = None
    stats_changes: list[dict] = []
    last_numbers = None
    stats_interval = round(STATS_INTERVAL_SECONDS * Config.FPS)

    for _, state in reader.iter_game_states():
        if initial is None:
            initial = {
                'game_state': state.serialize_to_broadcast(),
                'players_order': list(state.players),
                'balls_order': list(state.balls),
                'config': client_config(),
                'tick_time_seconds': tick_time_seconds(),
            }
            # the serialized entities refer to values that go on changing
            initial = json.loads(json.dumps(initial))
            stats = ReplayStats(state)

        previous_facts, facts = facts, _event_facts(state)
        held_frames = 0 if facts['live'] else held_frames + 1
        is_kept = held_frames <= pause_frames or facts['over']
        # what happens in a tick that is cut belongs to the next one that is kept
        frame = len(frames)

        for _, event in reader.events[events_read:]:
            if event['type'] == 'extras':
                extras = event
                stats.has_tackles = True
            elif event['type'] == 'names':
                looks = event['looks']
                stats.set_names(event)
                names.append({'frame': frame, 'team_names': event['team_names'], 'human_names': event['human_names']})
            else:
                events.append({**event, 'frame': frame})
        events_read = len(reader.events)
        events.extend({**event, 'frame': frame} for event in _state_events(previous_facts, facts))

        has_counted = stats.tick(state, extras['tackling'], extras['tackled'])
        if last_numbers is None or has_counted or facts['over'] or frame - stats_changes[-1]['frame'] >= stats_interval:
            message = stats.message()
            numbers = {'teams': dict(enumerate(message['teams'])), 'players': message['players'], 'users': message['users']}
            stats_changes.append({'frame': frame, **changed_values(last_numbers, numbers)})
            last_numbers = numbers

        if is_kept:
            changes, _ = encoder.encode(state, extras['tackling'], extras['tackled'], extras['stalled_countdown'])
            if changes is None and frames:
                raise ValueError('The players or balls changed during the game')
            frames.append(encoder.full_frame() if changes is None else changes)
        if facts['over']:
            break

    if facts is None or not facts['over']:
        raise GameNotOverError(str(log_path))

    initial['looks'] = looks
    header = json.dumps({
        'initial': initial, 'names': names, 'events': events, 'stats': stats_changes,
        'frame_count': len(frames),
    }, separators=(',', ':')).encode('utf-8')
    return struct.pack('<I', len(header)) + header + b''.join(struct.pack('<H', len(frame)) + frame for frame in frames)


# ==================== DELIVERING IT ====================

def _find_log(room_id: str) -> Optional[Path]:
    """The latest state log of a room."""
    # the time stamp in the names sorts by time; the logs of older games are not zipped
    logs = [path for name in ('state.jsonl', 'state.jsonl.gz') for path in LOGS_DIR.glob(f'room_{room_id}_*_{name}')]
    return max(logs, key=lambda path: path.name, default=None)


def _build_file(log_path: Path, replay_path: Path) -> None:
    """Rebuild the game in another process, so that the running games do not stall."""
    replay_path.parent.mkdir(parents=True, exist_ok=True)
    # moved into place when complete, so that a build that was interrupted leaves no half recording
    partial_path = replay_path.with_name(f'{replay_path.name}.{uuid.uuid4().hex}.part')
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'game_replay', str(log_path), str(partial_path)],
            capture_output=True, text=True, timeout=BUILD_TIMEOUT_SECONDS)
        if result.returncode == EXIT_CODE_NOT_OVER:
            raise ReplayError('game_not_over', 409)
        if result.returncode != 0:
            logger.error('Building the replay of %s failed: %s', log_path, result.stderr)
            raise ReplayError('replay_failed', 500)
        os.replace(partial_path, replay_path)
    except subprocess.TimeoutExpired:
        logger.error('Building the replay of %s took too long', log_path)
        raise ReplayError('replay_failed', 500)
    finally:
        partial_path.unlink(missing_ok=True)


async def get_replay_file(room_id: str, log_path: Optional[Path] = None) -> Path:
    """
    Path of the recording (gzip) of a finished game; built on the first call.

    `log_path`: its state log if known, else the latest one of the room id. Raises ReplayError.
    """
    global _build_lock
    if not ROOM_ID_RE.fullmatch(room_id):
        raise ReplayError('replay_not_found', 404)
    if log_path is None:
        log_path = await asyncio.to_thread(_find_log, room_id)
    if log_path is None:
        raise ReplayError('replay_not_found', 404)
    name = log_path.name.removesuffix('.gz').removesuffix('_state.jsonl')
    replay_path = REPLAYS_DIR / f'{name}_replay_v{FORMAT_VERSION}.bin.gz'
    if _build_lock is None:
        _build_lock = asyncio.Lock()
    if not replay_path.exists():
        async with _build_lock:
            if not replay_path.exists():  # built while waiting
                await asyncio.to_thread(_build_file, log_path, replay_path)
    return replay_path


def main() -> None:
    log_path, replay_path = sys.argv[1:]
    try:
        data = build_replay(log_path)
    except GameNotOverError:
        sys.exit(EXIT_CODE_NOT_OVER)
    with gzip.open(replay_path, 'wb', compresslevel=6) as file:
        file.write(data)


if __name__ == '__main__':
    main()
