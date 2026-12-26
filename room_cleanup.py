"""
Removes what nobody needs anymore: rooms without connections, and the oldest game logs and recordings.
Called by the WebSocket handlers and the game loop in main.py.
"""
import logging
import re
import time
from pathlib import Path
from typing import Collection

from config import Config
from game_replay import LOGS_DIR, REPLAYS_DIR

logger = logging.getLogger('quadball')

# How long a room survives without a connection, in real seconds. Page navigations (lobby -> room -> game),
# refreshes and lost connections leave a room empty for a while, so it is never deleted at once.
ROOM_ABANDON_GRACE_SECONDS = 5 * 60
TUTORIAL_ABANDON_GRACE_SECONDS = 30

# Files of the games of this server only: a log file of a room (older games: state logs that are not zipped,
# and cpu_moves), or the recording made of it.
_GAME_FILE_RE = re.compile(r'(room_([0-9a-f]{8})_\d{8}T\d{6})_(state\.jsonl(?:\.gz)?|cpu_moves\.jsonl|computer_player\.log|replay_v\d+\.bin\.gz)')
# Games of the last day stay in any case: another server may be running them, or somebody still wants the replay.
_MIN_AGE_SECONDS = 24 * 60 * 60


def _has_connections(room) -> bool:
    return bool(room.client_connections or room.lobby_connections)


def mark_room_abandoned(room) -> None:
    """Start the grace time of a room that just lost its last connection."""
    if not _has_connections(room) and room.abandoned_at is None:
        room.abandoned_at = time.monotonic()


def sweep_abandoned_rooms(lobby_manager) -> int:
    """Delete the rooms that have had no connection for longer than their grace time; returns how many."""
    now = time.monotonic()
    removed = 0
    for room_id, room in list(lobby_manager.rooms.items()):
        if _has_connections(room):
            room.abandoned_at = None
            continue
        if room.abandoned_at is None:
            room.abandoned_at = now
        elif now - room.abandoned_at > (TUTORIAL_ABANDON_GRACE_SECONDS if room.is_tutorial else ROOM_ABANDON_GRACE_SECONDS):
            del lobby_manager.rooms[room_id]
            room.room_jsonl_logger.close() # also detaches the room's computer player log handler
            removed += 1
            logger.info("Room removed (abandoned): %s", room_id)
    return removed


def limit_logs(active_room_ids: Collection[str], max_total_bytes: int | None = None,
               directories: tuple[Path, ...] = (LOGS_DIR, REPLAYS_DIR)) -> int:
    """
    Delete the oldest games from the logs and recordings until both together are within the limit.

    Only files named like those of a game are looked at. A game goes as a whole, and never one of the
    rooms in `active_room_ids` or one with a file written within the last day, even if the limit is
    exceeded then. Returns the number of deleted files.

    Args:
        active_room_ids: Ids of the rooms that exist right now.
        max_total_bytes: The limit; None for Config.LOG_MAX_TOTAL_MB. Without one there either, nothing is deleted.
        directories: Where to look, not in subdirectories.
    """
    if max_total_bytes is None:
        if Config.LOG_MAX_TOTAL_MB is None:
            return 0
        max_total_bytes = Config.LOG_MAX_TOTAL_MB * 1_000_000
    games: dict[str, dict] = {}
    total = 0
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            match = _GAME_FILE_RE.fullmatch(path.name)
            if match is None:
                continue
            try:
                info = path.stat()
            except OSError:
                continue
            game = games.setdefault(match[1], {'room_id': match[2], 'files': [], 'last_write': 0.0})
            game['files'].append((path, info.st_size))
            game['last_write'] = max(game['last_write'], info.st_mtime)
            total += info.st_size
    newest_deletable = time.time() - _MIN_AGE_SECONDS
    deleted = 0
    for game in sorted(games.values(), key=lambda game: game['last_write']):
        if total <= max_total_bytes or game['last_write'] > newest_deletable:
            break
        if game['room_id'] in active_room_ids:
            continue
        for path, size in game['files']:
            try:
                path.unlink()
            except OSError: # e.g. open in another program
                logger.warning("Could not delete the old log %s", path)
                continue
            total -= size
            deleted += 1
    if deleted:
        logger.info("Deleted %s old log files, %.0f MB are left", deleted, total / 1e6)
    return deleted
