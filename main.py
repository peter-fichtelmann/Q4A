"""
FastAPI server of the game: serves the client pages, keeps the rooms in memory, handles the lobby
and game WebSockets, and runs the game loop (rules, computer players, state broadcast) of every room.
"""
from typing import Any, Dict, List, Optional
import asyncio
import contextlib
import gzip
import random
import re
import uuid
import json
import math
import mimetypes
import secrets
from fastapi import FastAPI, Header, WebSocket, WebSocketDisconnect, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path
from starlette.datastructures import Headers
from datetime import datetime, timedelta
import os
import struct
import time
from collections import deque

# Import your game modules
from core.game_state import GameState
from core.entities import Player, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType, Hoop, FlagRunner
from core.game_logic.game_logic import GameLogic
from core.game_startup import GameStartup
from core.match_stats import MatchStats
from computer_player.computer_player import ComputerPlayer, RandomComputerPlayer
from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator
from computer_player.computer_player_utility.interception_calculator import InterceptionCalculator
from computer_player.computer_player_utility.throw_assist import ThrowAssist
from config import Config
from room_jsonl_logger import RoomJsonlLogger
from state_broadcast import StateEncoder, client_config, live_extras, tick_time_seconds, with_client_bytes
import game_replay
from room_cleanup import limit_logs, mark_room_abandoned, sweep_abandoned_rooms
from tutorial import setup_tutorial_room
import player_switch
from name_filter import check_name, clean_name, warm_up as warm_up_name_filter
from voice.name_recorder import record_name
import logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger('quadball')

@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the game loop shared by all rooms and load the name filter in the background; stop the loop at shutdown."""
    game_loop = asyncio.create_task(game_loop_manager())
    start_log_limit()
    # Load the blacklist (and the profanity model when enabled, scikit-learn takes seconds) off the event loop,
    # so the first name change does not stall the games.
    asyncio.get_running_loop().run_in_executor(None, warm_up_name_filter)
    yield
    game_loop.cancel()


app = FastAPI(title="Quadball Game Server", lifespan=lifespan)

class RevalidatedStaticFiles(StaticFiles):
    """
    Static files the browser must revalidate (ETag -> cheap 304) before every use.

    Without Cache-Control browsers cache heuristically, by the age of Last-Modified: a module
    unchanged for weeks is reused for days, while a just-edited module importing it is fetched
    fresh. The mismatched pair then breaks at runtime (e.g. a new network.js calling a function
    the cached audio.js does not export yet).
    """

    COMPRESSED_SUFFIXES = (".js", ".css", ".html", ".json", ".svg")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._compressed: Dict[str, tuple[str, bytes]] = {} # file path -> (its ETag, gzipped content)

    async def get_response(self, path, scope):
        """The file response with `Cache-Control: no-cache` added, text files gzipped if the browser takes that."""
        response = await super().get_response(path, scope)
        if isinstance(response, FileResponse) and str(response.path).endswith(self.COMPRESSED_SUFFIXES):
            headers = Headers(scope=scope)
            if scope["method"] == "GET" and "range" not in headers and "gzip" in headers.get("accept-encoding", ""):
                response = await self._gzipped(response)
            response.headers["Vary"] = "Accept-Encoding"
        response.headers["Cache-Control"] = "no-cache"
        return response

    async def _gzipped(self, response: FileResponse) -> Response:
        """`response` with gzipped content, which is kept until the file changes."""
        file_path, etag = str(response.path), response.headers["etag"]
        known_etag, content = self._compressed.get(file_path, (None, b""))
        if known_etag != etag:
            content = await asyncio.to_thread(lambda: gzip.compress(Path(file_path).read_bytes()))
            self._compressed[file_path] = (etag, content)
        return Response(content, media_type=response.media_type, headers={
            "Content-Encoding": "gzip", "ETag": etag, "Last-Modified": response.headers["last-modified"],
        })


# Python knows it only from version 3.13 on
mimetypes.add_type("image/webp", ".webp")
# Serve static files
app.mount("/client", RevalidatedStaticFiles(directory="client"), name="client")

DEFAULT_TEAM_NAMES = ("Team A", "Team B")
MAX_PLAYER_NAME_LENGTH = 32
MAX_TEAM_NAME_LENGTH = 24
MAX_APPEARANCE_ENTRIES = 60
# Close codes of the game WebSocket, see network.js
WS_CLOSE_ROOM_NOT_FOUND = 4404
WS_CLOSE_UNAUTHORIZED = 4401
AUTH_TIMEOUT_SECONDS = 10 # real time a new game connection has to send its token
LANGUAGE_POLICY_ERROR = "That name goes against our language policy: foul language, slurs and hate symbols are not allowed. Please choose another one."


# Startup role -> positions that can take it: the designated runners, and the player starting in the
# opponents' half. Every team has one player per role.
STARTUP_ROLE_POSITIONS = {
    "volleyball_runner": ("chaser", "keeper"),
    "dodgeball_runner": ("beater",),
    "offensive": ("chaser", "keeper"),
}


def validate_display_name(raw, max_length: int) -> tuple[Optional[str], Optional[dict]]:
    """(cleaned name, None) for an acceptable player/team name, else (None, update_failed fields for the client).

    Call it in a worker thread: the first check loads the blacklist and, when it is enabled, the
    profanity model, which takes seconds.
    """
    name = clean_name(raw, max_length)
    if not name:
        return None, {"error": "The name must not be empty."}
    if check_name(name) is not None:
        # "language_policy" makes the client show its red policy banner
        return None, {"error": LANGUAGE_POLICY_ERROR, "reason": "language_policy"}
    return name, None


async def wanted_identity(message: dict) -> tuple[Optional[str], Optional[dict]]:
    """The name and look a player brings along to a room (`name`, `appearance` of the message), None for what is missing or not acceptable."""
    name, appearance = message.get("name"), message.get("appearance")
    if name is not None:
        name, _ = await asyncio.to_thread(validate_display_name, name, MAX_PLAYER_NAME_LENGTH)
    return name, appearance if is_valid_appearance(appearance) else None


def is_valid_appearance(appearance: Any) -> bool:
    """
    True for the look of a player as the room lobby sends it: feature name -> position of its slider
    (-1 to 1) or chosen value (a colour like "#7a4a28" or a hairstyle), or None for the random look.

    This only keeps out what is not of that form. The names and values are known to the client alone
    (createLook in broadcast/faces.js), which ignores the ones it does not know.
    """
    if appearance is None:
        return True
    if not isinstance(appearance, dict) or len(appearance) > MAX_APPEARANCE_ENTRIES:
        return False
    for name, value in appearance.items():
        if not re.fullmatch(r"[A-Za-z]{1,20}", name):
            return False
        if isinstance(value, str):
            if not re.fullmatch(r"#?[A-Za-z0-9]{1,16}", value):
                return False
        elif type(value) not in (int, float) or not -1 <= value <= 1:
            return False
    return True


# ==================== DATA MODELS ====================

class Room(BaseModel):
    """Lobby data of a room as a pydantic model. The server does not use it, it keeps rooms as GameRoom."""
    room_id: str
    passkey: str
    creator_id: str
    creator_name: str
    players: Dict[str, Dict] = {}
    game_started: bool = False
    max_players: int = 12
    created_at: datetime = None
    
    class Config:
        arbitrary_types_allowed = True

class GameRoom:
    """
    A single room: lobby state (players, slots, team names, skill levels), connections, game state,
    game logic and computer player.
    """
    def __init__(self, room_id: str, passkey: str, creator_id: str, creator_name: str):
        """
        Set up the pitch with hoops, balls, seekers and flag runner; the other players are added when the game starts.

        `creator_id` is the lobby connection id of the creator (not a player id). `passkey` is only
        stored, no route checks it.
        """
        self.room_id = room_id
        self.passkey = passkey
        # Whether the main lobby lists the room; private ones are joined by room id or invite link.
        self.is_public: bool = False
        # Room id of the rematch somebody asked for after the game, None before.
        self.rematch_room_id: Optional[str] = None
        self.creator_id = creator_id
        self.creator_name = creator_name
        # Tracks which player entry belongs to the room creator.
        self.creator_player_id: Optional[str] = None
        self.players: Dict[str, Dict] = {}
        # Player id -> secret that proves to be this player. Everybody in the room sees the ids, so
        # a token goes to its own player only and must not get into `players` or a broadcast.
        self.player_tokens: Dict[str, str] = {}
        # Ticks in a row that raised an exception, see game_loop_manager.
        self.failed_ticks = 0
        # Players without a lobby connection before the start -> time.monotonic() when that was noticed.
        self.lobby_away_since: Dict[str, float] = {}
        self.game_started = False
        self.max_players = 12
        self.created_at = datetime.now()
        self.cpu_player_ids: List[str] = []
        self.player_counter: int = 0
        # Which entity each connection currently steers: connection player_id -> player id.
        # Seeded with the identity mapping on game start; changed by player switches and
        # in-game slot moves.
        # This is the single source of truth for "human-driven", so anything not a
        # value in here is CPU-driven.
        self.controlled_player_by_player: Dict[str, str] = {}
        # Game websocket client_id -> connection player_id, needed to address the
        # per-client controlled-player index in the state broadcast.
        self.game_client_player_ids: Dict[str, str] = {}
        # Binary states of the ticks for all clients. A client gets a full state first and then the changes only:
        # client_id -> the two bytes of its own it got last, with an entry once it has the full state.
        self.state_encoder = StateEncoder()
        self.client_state_bytes: Dict[str, bytes] = {}
        # client_id -> the tactics message it got last and the number of the last defence call it got or missed (broadcast_tactics)
        self.client_tactics: Dict[str, Optional[dict]] = {}
        self.client_defence_calls: Dict[str, Optional[int]] = {}
        # Ticks since the clients got a state, see broadcast_state
        self.ticks_without_state: int = 0
        # player id -> index in `players_order`, built once on game start.
        self.player_index_by_id: Dict[str, int] = {}
        # Tutorial rooms turn this off until the switch is demonstrated.
        self.player_switch_enabled: bool = True
        # Tutorial rooms only allow claiming the third dodgeball in the steps that teach it.
        self.claiming_enabled: bool = True
        # Slot layout for room lobby drag/drop. value is player_id or None.
        self.slot_assignments: Dict[str, Optional[str]] = self._build_slot_assignments()
        # Look of the computer player of a slot (see is_valid_appearance), slots without an entry have a
        # random one. Humans have theirs in `players`, so it moves with them.
        self.slot_appearances: Dict[str, dict] = {}
        # Player id -> {"key", "appearance"} for the clients' 3D views, set when the game starts. The key
        # (slot of a computer player, id of a human) seeds the random look, as in the room lobby.
        self.looks: Dict[str, dict] = {}
        # Display names of team 0 and team 1, editable in the room lobby.
        self.team_names: List[str] = list(DEFAULT_TEAM_NAMES)
        # Skill level of the computer players of team 0 and team 1 (a key of
        # skill_kwargs['levels']), set in the room lobby, also while a game runs.
        self.cpu_skill: List[str] = [Config.COMPUTER_PLAYER_DEFAULT_SKILL] * 2
        # Slot of each startup role (STARTUP_ROLE_POSITIONS) for team 0 and team 1, set in the room lobby.
        self.startup_roles: List[Dict[str, str]] = [
            {
                "volleyball_runner": self._slot_id(team_label, "keeper", 1),
                "dodgeball_runner": self._slot_id(team_label, "beater", 1),
                "offensive": self._slot_id(team_label, "chaser", 3),
            }
            for team_label in ("team_a", "team_b")
        ]
        # Real seconds to choose a starting position and to confirm being ready, None: no limit.
        self.startup_time_limit: Optional[int] = Config.STARTUP_TIME_LIMIT
        # Line-up before the game runs (GameStartup); None before the start and in tutorial rooms
        # outside the step that explains it.
        self.startup: Optional[GameStartup] = None
        # Last `startup` message broadcast, to send a new one only when it changes.
        self.last_startup_message: Optional[dict] = None

        # Game state for this room
        self.game_state = GameState()
        self.game_state.boundaries_x = [0, Config.PITCH_LENGTH]
        self.game_state.boundaries_y = [0, Config.PITCH_WIDTH]
        self.game_state.keeper_zone_x_0 = Config.KEEPER_ZONE_X
        self.game_state.keeper_zone_x_1 = Config.PITCH_LENGTH - Config.KEEPER_ZONE_X
        self.game_state.midline_x = Config.PITCH_LENGTH / 2
        self.game_state.seeker_floor_seconds = Config.SEEKER_FLOOR_SECONDS
        self.game_state.flag_runner_floor_seconds = Config.FLAG_RUNNER_FLOOR_SECONDS
        self.game_state.flag_runner_fatigue_per_minute = Config.FLAG_RUNNER_FATIGUE_PER_MINUTE
        self.game_state.flag_runner_midline_handicap_seconds = Config.FLAG_RUNNER_MIDLINE_HANDICAP_SECONDS
        self.game_state.flag_runner_one_arm_handicap_seconds = Config.FLAG_RUNNER_ONE_ARM_HANDICAP_SECONDS
        self.game_state.flag_runner_runner_line_handicap_seconds = Config.FLAG_RUNNER_RUNNER_LINE_HANDICAP_SECONDS
        self.game_state.flag_runner_handicap_distance = Config.FLAG_RUNNER_HANDICAP_DISTANCE
        self.game_state.volleyball_runner_starting_y = Config.VOLLEYBALL_RUNNER_STARTING_Y
        self.game_state.min_squared_distance_player_player_calculation = Config.MIN_SQUARED_DISTANCE_PLAYER_PLAYER_CALCULATION
        self.game_state.delay_of_game_time_limit = Config.DELAY_OF_GAME_TIME_LIMIT
        self.game_state.delay_of_game_velocity_x_threshold = Config.DELAY_OF_GAME_VELOCITY_X_THRESHOLD
        self.game_state.max_delay_of_game_warnings = Config.MAX_DELAY_OF_GAME_WARNINGS
        self.game_state.no_delay_of_game_opponent_chaser_squared_distance_threshold = Config.NO_DELAY_OF_GAME_OPPONENT_CHASER_SQUARED_DISTANCE_THRESHOLD
        self.game_state.no_delay_of_game_opponent_beater_squared_distance_threshold = Config.NO_DELAY_OF_GAME_OPPONENT_BEATER_SQUARED_DISTANCE_THRESHOLD
        self.game_state.stalled_volleyball_time_limit = Config.STALLED_VOLLEYBALL_TIME_LIMIT
        self.game_state.stalled_volleyball_countdown = Config.STALLED_VOLLEYBALL_COUNTDOWN
        self.game_state.stalled_volleyball_tackle_grace = Config.STALLED_VOLLEYBALL_TACKLE_GRACE
        self.game_state.turnover_throw_block_time = Config.TURNOVER_THROW_BLOCK_TIME
        self.game_state.throw_charge_full_ticks = Config.THROW_CHARGE_FULL_TICKS
        self.game_state.stalled_turnover_tackle_immunity_time = Config.STALLED_TURNOVER_TACKLE_IMMUNITY_TIME
        self.game_state.reset_drive_start_grace = Config.RESET_DRIVE_START_GRACE
        self.game_state.alive_keeper_boundary_protection_time = Config.ALIVE_KEEPER_BOUNDARY_PROTECTION_TIME
        self.game_state.beat_attempt_time_limit = Config.BEAT_ATTEMPT_TIME_LIMIT
        self.game_state.dodgeball_catch_max_velocity = Config.DODGEBALL_CATCH_MAX_VELOCITY
        self.game_state.dodgeball_catch_max_angle_deg = Config.DODGEBALL_CATCH_MAX_ANGLE_DEG
        self.game_state.dodgeball_catch_velocity_exponent = Config.DODGEBALL_CATCH_VELOCITY_EXPONENT
        self.game_state.flag_catch_continue_timer = Config.FLAG_CATCH_CONTINUE_TIMER
        self.game_state.flag_catch_continue_timer_total = Config.FLAG_CATCH_CONTINUE_TIMER
        self.game_logic = GameLogic(self.game_state, log_level=Config.GAME_LOGIC_UPDATE_LOG_LEVEL)
        self.install_throw_direction_provider()
        self.client_connections: Dict[str, WebSocket] = {}
        self.player_to_client: Dict[str, str] = {}
        # Lobby websocket connections (for waiting-room updates)
        self.lobby_connections: Dict[str, WebSocket] = {}
        # Bandwidth counters (bytes/messages sent by server for this room)
        self.bytes_sent_total: int = 0
        self.messages_sent_total: int = 0
        # recent sends for rolling-rate calculation: deque of (timestamp, bytes)
        self.recent_sends: deque[tuple] = deque()
        # how long to keep history (seconds); older entries are dropped when the bandwidth_rate route is called
        self.max_history_seconds: int = 120
        # broadcasts to this room so far, reported by the bandwidth route
        self._broadcast_count = 0
        # per-room update tick counter (increments each game_logic.update call)
        self.game_tick_count: int = 0
        # one-shot profiling window state
        self.step_profile_started: bool = False
        self.step_profile_finished: bool = False
        # computer-player step profiling counters/state (counts make_move calls)
        self.cpu_move_tick_count: int = 0
        self.cpu_step_profile_started: bool = False
        self.cpu_step_profile_finished: bool = False

        self._initialize_pitch()
        self._initialize_flag_seeker_entities()
        # self.computer_player_class: ComputerPlayer = RandomComputerPlayer # initializing computer player later
        self.computer_player_class: ComputerPlayer = ComputerPlayerOrchestrator
        self.computer_player: ComputerPlayer = None # initialized later
        # Tutorial rooms use a scripted computer player driven by a TutorialDirector
        self.is_tutorial: bool = False
        self.tutorial_director = None
        self.room_jsonl_logger = RoomJsonlLogger(self)
        # Connection player ids that currently have the in-game settings menu open.
        # The game is paused for everybody while this is non-empty.
        self.settings_open_by: set = set()
        self.paused: bool = False
        # Entity a connection's slot refers to once an in-game slot move put it on a
        # different entity than its own id; absent means "its own entity".
        self.slot_entity_by_player: Dict[str, str] = {}
        # Connection player ids that turned the throw assist off (it is on by default).
        self.throw_assist_off_by: set = set()
        # Last human_names map broadcast, to send a new one only when it changes.
        self.last_human_names: Dict[str, str] = {}
        # Player id -> lobby slot at the start of the game, for the names of the players in the statistics
        self.slot_by_entity: Dict[str, str] = {}
        # Players of the humans that have not opened the game page since the start, and when
        # (time.monotonic()) their players go to the computer; None until the game loop sets it.
        self.awaited_players: set = set()
        self.awaited_until: Optional[float] = None
        # time.monotonic() when the room lost its last connection, None while it has one (room_cleanup.py)
        self.abandoned_at: Optional[float] = None

    @staticmethod
    def _slot_id(team_label: str, role: str, index: int) -> str:
        """Id of a lobby slot, e.g. "team_a_chaser_1" (team_a is team 0, team_b team 1, `index` starts at 1)."""
        return f"{team_label}_{role}_{index}"

    def get_cpu_controlled_player_ids(self) -> List[str]:
        """Every player in the game state that no connection currently steers.

        Recomputed per computer-player tick so it follows player switches, and it
        includes the seekers (they have always been CPU-driven, they were just
        never part of `cpu_player_ids`).
        """
        controlled = set(self.controlled_player_by_player.values())
        return [player_id for player_id in self.game_state.players if player_id not in controlled]

    def get_controlled_player_id(self, connection_player_id: str) -> str:
        """The entity a connection steers right now (its own player unless switched)."""
        return self.controlled_player_by_player.get(connection_player_id, connection_player_id)

    def human_names(self) -> Dict[str, str]:
        """Entity id -> name of the human steering it right now, for the clients' name labels."""
        return {
            entity_id: str(self.players[pid].get("name") or "")
            for pid, entity_id in self.controlled_player_by_player.items()
            if pid in self.players
        }

    def install_throw_direction_provider(self) -> None:
        """Let charged throws of human-steered players aim with their throw assist (call after (re)building game_logic)."""
        self.game_logic.process_action_logic.throw_direction_provider = self.human_throw_direction

    def human_throw_direction(self, player: Player, steered: Vector2, strength_ratio: float) -> Optional[Vector2]:
        """Direction of a charged throw by `player`, steered in the direction `steered`, at the release: rotated onto the intended
        pass/beat/shot if a connection steers it with the throw assist on, otherwise None (the steered direction)."""
        connection_player_id = next(
            (pid for pid, entity_id in self.controlled_player_by_player.items() if entity_id == player.id), None)
        if connection_player_id is None or connection_player_id in self.throw_assist_off_by or not player.has_ball:
            return None
        return ThrowAssist(self.game_state, InterceptionCalculator(self.game_logic)).assisted_direction(player, steered, strength_ratio)

    def _build_slot_assignments(self) -> Dict[str, Optional[str]]:
        """Empty slots for the chasers, keepers and beaters of both teams (seekers have no slot)."""
        slots: Dict[str, Optional[str]] = {}
        counts = {
            "chaser": (Config.N_CHASERS_TEAM_0, Config.N_CHASERS_TEAM_1),
            "keeper": (Config.N_KEEPERS_TEAM_0, Config.N_KEEPERS_TEAM_1),
            "beater": (Config.N_BEATERS_TEAM_0, Config.N_BEATERS_TEAM_1),
        }
        for role, (n_left, n_right) in counts.items():
            for i in range(1, int(n_left) + 1):
                slots[self._slot_id("team_a", role, i)] = None
            for i in range(1, int(n_right) + 1):
                slots[self._slot_id("team_b", role, i)] = None
        return slots

    def set_startup_role(self, slot_id: str, startup_role: str) -> tuple[bool, str]:
        """
        Give a startup role (a key of STARTUP_ROLE_POSITIONS) to the player of a slot instead of the one who has it.

        Every team has exactly one slot per role and a slot has at most one role: if this slot had
        another one, the two slots swap. Returns (success, reason) like set_player_slot.
        """
        if slot_id not in self.slot_assignments:
            return False, "Invalid slot"
        _, team_label, position, _ = slot_id.split("_")
        if position not in STARTUP_ROLE_POSITIONS.get(startup_role, ()):
            return False, "This position cannot take that starting role"
        roles = self.startup_roles[0 if team_label == "a" else 1]
        previous_slot = roles[startup_role]
        for other_role, other_slot in roles.items():
            if other_slot == slot_id:
                roles[other_role] = previous_slot
        roles[startup_role] = slot_id
        return True, "ok"

    def entity_by_slot(self) -> Dict[str, str]:
        """Slot id -> id of the player on the pitch: the human in the slot, else the next computer player of its team and position."""
        cpu_ids = list(self.cpu_player_ids)
        entities: Dict[str, str] = {}
        for slot_id, player_id in self.slot_assignments.items():
            if player_id is None:
                _, team_label, position, _ = slot_id.split("_")
                team = 0 if team_label == "a" else 1
                player_id = next((pid for pid in cpu_ids if self.players[pid]["team"] == team and self.players[pid]["role"] == position), None)
                if player_id is None:
                    continue
                cpu_ids.remove(player_id)
            entities[slot_id] = player_id
        return entities

    def set_appearance(self, player_id: str, slot_id: str, appearance: Optional[dict]) -> tuple[bool, str]:
        """
        Set the look of the player in a slot, None for the random one. Everybody can edit their own look
        and those of the computer players. Returns (success, reason) like set_player_slot.
        """
        if slot_id not in self.slot_assignments:
            return False, "Invalid slot"
        if not is_valid_appearance(appearance):
            return False, "Invalid appearance"
        occupant = self.slot_assignments[slot_id]
        if occupant == player_id:
            self.players[player_id]["appearance"] = appearance
        elif occupant is not None:
            return False, "Only the players themselves can change their appearance"
        elif appearance is None:
            self.slot_appearances.pop(slot_id, None)
        else:
            self.slot_appearances[slot_id] = appearance
        return True, "ok"

    def build_looks(self) -> Dict[str, dict]:
        """`looks` for the players on the pitch, once all of them exist."""
        looks = {}
        for slot_id, entity_id in self.entity_by_slot().items():
            if self.slot_assignments[slot_id] is None:
                looks[entity_id] = {"key": slot_id, "appearance": self.slot_appearances.get(slot_id)}
            else:
                looks[entity_id] = {"key": entity_id, "appearance": self.players[entity_id].get("appearance")}
        return looks

    def create_startup(self, roles: List[Dict[str, str]], time_limit: Optional[float]) -> None:
        """Line the players up for the start of the game. `roles`: startup role -> player id, for team 0 and team 1."""
        self.last_startup_message = None
        self.startup = GameStartup(
            self.game_logic,
            volleyball_runners={team: roles[team]["volleyball_runner"] for team in (0, 1)},
            dodgeball_runners={team: roles[team]["dodgeball_runner"] for team in (0, 1)},
            offensive_players={team: roles[team]["offensive"] for team in (0, 1)},
            time_limit=time_limit,
            runner_line_y=Config.VOLLEYBALL_RUNNER_STARTING_Y,
            runner_zone_x=Config.STARTUP_RUNNER_ZONE_X,
            runner_midline_distance=Config.STARTUP_RUNNER_MIDLINE_DISTANCE,
            keeper_line_distance=Config.STARTUP_KEEPER_LINE_DISTANCE,
            opponent_distance=Config.STARTUP_OPPONENT_DISTANCE,
            call_interval=Config.STARTUP_CALL_INTERVAL,
            quiet_time=Config.STARTUP_QUIET_TIME,
        )

    def count_stats(self) -> None:
        """Count the match statistics from now on, for the current game logic."""
        self.slot_by_entity = {entity_id: slot_id for slot_id, entity_id in self.entity_by_slot().items()}
        self.game_logic.set_stats(MatchStats(
            self.game_state,
            lambda: {entity_id: user_id for user_id, entity_id in self.controlled_player_by_player.items()},
            Config.STATS_FLAG_RUNNER_DISTANCE,
        ))

    def stats_message(self) -> Optional[dict]:
        """
        The `match_stats` message: MatchStats.message(), with the `number` of each player within their
        team and position (None for seekers) and the `name` of each user. None if nothing is counted.
        """
        if self.game_logic.stats is None:
            return None
        message = {"type": "match_stats", **self.game_logic.stats.message()}
        for player_id, line in message["players"].items():
            slot_id = self.slot_by_entity.get(player_id)
            line["number"] = int(slot_id.rsplit("_", 1)[1]) if slot_id is not None else None
        for user_id, line in message["users"].items():
            line["name"] = str(self.players.get(user_id, {}).get("name") or "")
        return message

    def release_absent_players(self) -> None:
        """Hand the players of humans who never came to the game page to the computer, some time after the start."""
        if not self.awaited_players or self.is_tutorial:
            return
        if self.awaited_until is None:
            self.awaited_until = time.monotonic() + Config.ABSENT_PLAYER_TIME_LIMIT
        elif time.monotonic() >= self.awaited_until:
            for player_id in self.awaited_players:
                player_switch.release_to_connection_player(self, player_id)
            self.awaited_players.clear()

    def is_starting_up(self) -> bool:
        """True while the players line up and the game does not run yet."""
        return self.startup is not None and self.startup.is_active

    def update_startup(self, dt_game: float, dt_real: float) -> Optional[dict]:
        """Advance the startup by one tick. Returns the `startup` message if it changed, else None."""
        connected = set(self.game_client_player_ids.values())
        human_ids = set(self.controlled_player_by_player.values())
        connected_ids = {entity_id for pid, entity_id in self.controlled_player_by_player.items() if pid in connected}
        self.startup.update(dt_game, dt_real, human_ids, connected_ids)
        message = self.startup.message()
        if message == self.last_startup_message:
            return None
        self.last_startup_message = message
        return message

    @property
    def seeker_minutes(self) -> int:
        """Game minutes until the seekers enter."""
        seconds = self.game_state.seeker_floor_seconds
        if math.isinf(seconds): # the scenes of the tutorial keep them out for good
            seconds = Config.SEEKER_FLOOR_SECONDS
        return round(seconds / 60)

    def set_seeker_minutes(self, minutes: int) -> None:
        """Let the seekers enter after this many game minutes, the flag runner shortly before them as always."""
        self.game_state.seeker_floor_seconds = minutes * 60
        self.game_state.flag_runner_floor_seconds = minutes * 60 - (Config.SEEKER_FLOOR_SECONDS - Config.FLAG_RUNNER_FLOOR_SECONDS)

    def add_player(self, name: Optional[str] = None, appearance: Optional[dict] = None, player_id: Optional[str] = None) -> str:
        """Add a human as a spectator; returns the player id. Without a name they are "player N"."""
        player_id = player_id or str(uuid.uuid4())
        self.players[player_id] = {
            "id": player_id,
            "name": name or self.next_default_player_name(),
            "team": None,
            "role": "spectator",
            "appearance": appearance,
        }
        self.player_tokens[player_id] = secrets.token_urlsafe(24)
        return player_id

    def is_player(self, player_id: Any, token: Any) -> bool:
        """Whether `token` is the one of this player of the room."""
        if not isinstance(player_id, str) or not isinstance(token, str) or player_id not in self.players:
            return False
        expected = self.player_tokens.get(player_id)
        return expected is not None and secrets.compare_digest(expected.encode(), token.encode("utf-8", "replace"))

    def remove_players_who_left(self) -> bool:
        """
        Before the start, remove the players who have not been in the room lobby for a while, so that
        they do not block a position. If the creator is one of them, somebody else who is there takes
        over. Returns whether anything changed.
        """
        if self.game_started or self.is_tutorial or not self.lobby_connections:
            return False
        now = time.monotonic()
        gone = []
        for player_id in self.players:
            if player_id in self.player_to_client:
                self.lobby_away_since.pop(player_id, None)
            elif now - self.lobby_away_since.setdefault(player_id, now) > Config.LOBBY_ABSENCE_TIME_LIMIT:
                gone.append(player_id)
        for player_id in gone:
            self.set_player_slot(player_id, None)
            del self.players[player_id]
            self.player_tokens.pop(player_id, None)
            del self.lobby_away_since[player_id]
        if self.creator_player_id in gone:
            self.creator_player_id = next((player_id for player_id in self.players if player_id in self.player_to_client), None)
            if self.creator_player_id is not None:
                self.creator_name = self.players[self.creator_player_id]["name"]
        return bool(gone)

    def lobby_state(self) -> dict:
        """What the room lobby shows; part of every message that brings or changes it."""
        return {
            "players": self.lobby_players(),
            "slots": self.slot_assignments,
            "team_names": self.team_names,
            "cpu_skill": self.cpu_skill,
            "startup_roles": self.startup_roles,
            "startup_time_limit": self.startup_time_limit,
            "slot_appearances": self.slot_appearances,
            "is_public": self.is_public,
            "seeker_minutes": self.seeker_minutes,
            "creator_player_id": self.creator_player_id,
            "game_started": self.game_started,
        }

    def lobby_players(self) -> List[Dict]:
        """Players shown in the room lobby: humans only, never the CPU fillers."""
        cpu_ids = set(self.cpu_player_ids)
        return [p for pid, p in self.players.items() if pid not in cpu_ids]

    def has_replay(self) -> bool:
        """Whether the game can be watched in the replay room once it is over: it needs the room log."""
        return self.room_jsonl_logger.enabled and not self.is_tutorial

    def pause_state_message(self) -> dict:
        """The `game_paused` message; `by` lists the names of the players with the settings menu open."""
        names = [self.players[pid]["name"] for pid in self.settings_open_by if pid in self.players]
        return {"type": "game_paused", "paused": self.paused, "by": names}

    def refresh_paused(self) -> bool:
        """Recompute `paused` from the open settings menus; True when it changed."""
        paused = bool(self.settings_open_by)
        if paused == self.paused:
            return False
        self.paused = paused
        return True

    def home_entity_id(self, connection_player_id: str) -> str:
        """Entity the connection's lobby slot stands for: its own player, or another one after an in-game slot move."""
        return self.slot_entity_by_player.get(connection_player_id, connection_player_id)

    def move_player_slot_in_game(self, player_id: str, target_slot: Optional[str]) -> tuple[bool, str]:
        """Slot change after the game started.

        Entities are fixed once the game runs, so a move re-points the connection at a
        free (CPU-driven) entity of the target team and role; the entity it leaves goes
        back to the CPU. `None` makes the player a spectator.

        Returns (success, reason); the reason is shown to the player on failure.
        """
        if player_id not in self.players:
            return False, "Player not found"
        if target_slot is not None:
            if target_slot not in self.slot_assignments:
                return False, "Invalid slot"
            occupying = self.slot_assignments[target_slot]
            if occupying is not None and occupying != player_id:
                return False, "Target slot is occupied"
            if occupying == player_id:
                return True, "ok"

        state = self.game_state
        old_id = self.controlled_player_by_player.get(player_id)
        new_entity = None
        if target_slot is not None:
            parts = target_slot.split("_")
            if len(parts) != 4:
                return False, "Invalid slot format"
            team = 0 if parts[1] == "a" else 1
            role = PlayerRole(parts[2])
            taken = set(self.controlled_player_by_player.values())
            candidates = [
                p for p in state.players.values()
                if p.team == team and p.role == role and (p.id not in taken or p.id == old_id)
            ]
            if not candidates:
                return False, "No free player at that position right now"
            new_entity = next((p for p in candidates if p.id == old_id), candidates[0])

        old_entity = state.get_player(old_id) if old_id else None
        if new_entity is None:
            self.controlled_player_by_player.pop(player_id, None)
            self.slot_entity_by_player.pop(player_id, None)
        else:
            self.controlled_player_by_player[player_id] = new_entity.id
            self.slot_entity_by_player[player_id] = new_entity.id
            player_switch.apply_human_tuning(new_entity)
            player_switch.stop(new_entity)
        if old_entity is not None and (new_entity is None or old_entity.id != new_entity.id):
            player_switch.apply_cpu_tuning(old_entity)
            player_switch.stop(old_entity)

        for slot_id, assigned in self.slot_assignments.items():
            if assigned == player_id:
                self.slot_assignments[slot_id] = None
        info = self.players[player_id]
        if target_slot is None:
            info["team"] = None
            info["role"] = "spectator"
        else:
            self.slot_assignments[target_slot] = player_id
            info["team"] = new_entity.team
            info["role"] = new_entity.role.value
        return True, "ok"

    def can_rename_team(self, player_id: str, team: int) -> bool:
        """The room creator may rename both teams, everyone else only the team they play for."""
        if player_id == self.creator_player_id:
            return True
        player = self.players.get(player_id)
        return player is not None and player.get("team") == team

    def next_default_player_name(self) -> str:
        """Name for the next human entering the room: "player 1", "player 2", ..."""
        self.player_counter += 1
        return f"player {self.player_counter}"

    def find_player_slot(self, player_id: str) -> Optional[str]:
        """Slot id the player sits in, or None for a spectator."""
        for slot_id, assigned_player_id in self.slot_assignments.items():
            if assigned_player_id == player_id:
                return slot_id
        return None

    def set_player_slot(self, player_id: str, target_slot: Optional[str]) -> tuple[bool, str]:
        """
        Slot change before the game starts (see move_player_slot_in_game for a running game).

        Sets the player's team and role from the slot; `None` makes them a spectator.
        Returns (success, reason); the reason is shown to the player on failure.
        """
        if target_slot is not None and target_slot not in self.slot_assignments:
            return False, "Invalid slot"

        current_slot = self.find_player_slot(player_id)
        if target_slot is not None:
            occupying = self.slot_assignments.get(target_slot)
            if occupying is not None and occupying != player_id:
                return False, "Target slot is occupied"

        if current_slot is not None:
            self.slot_assignments[current_slot] = None

        if target_slot is not None:
            self.slot_assignments[target_slot] = player_id

        player = self.players.get(player_id)
        if not player:
            return False, "Player not found"

        if target_slot is None:
            player["team"] = None
            player["role"] = "spectator"
            return True, "ok"

        parts = target_slot.split("_")
        # Expected format: team_a_chaser_1 or team_b_keeper_1
        if len(parts) != 4:
            return False, "Invalid slot format"

        team = 0 if parts[1] == "a" else 1
        role = parts[2]
        player["team"] = team
        player["role"] = role
        return True, "ok"

    
    def _initialize_pitch(self):
        """Initialize game field with hoops"""
        # Add hoops for team 0
        self.game_state.hoops["hoop_0_left"] = Hoop(
            id="hoop_0_left", team=0, position=Vector2(Config.HOOP_X, Config.PITCH_WIDTH / 2 + Config.HOOP_DISTANCES), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        self.game_state.hoops["hoop_0_center"] = Hoop(
            id="hoop_0_center", team=0, position=Vector2(Config.HOOP_X, Config.PITCH_WIDTH / 2), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        self.game_state.hoops["hoop_0_right"] = Hoop(
            id="hoop_0_right", team=0, position=Vector2(Config.HOOP_X, Config.PITCH_WIDTH / 2 - Config.HOOP_DISTANCES), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        
        # Add hoops for team 1
        self.game_state.hoops["hoop_1_left"] = Hoop(
            id="hoop_1_left", team=1, position=Vector2(Config.PITCH_LENGTH - Config.HOOP_X, Config.PITCH_WIDTH / 2 + Config.HOOP_DISTANCES), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        self.game_state.hoops["hoop_1_center"] = Hoop(
            id="hoop_1_center", team=1, position=Vector2(Config.PITCH_LENGTH - Config.HOOP_X, Config.PITCH_WIDTH / 2), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        self.game_state.hoops["hoop_1_right"] = Hoop(
            id="hoop_1_right", team=1, position=Vector2(Config.PITCH_LENGTH - Config.HOOP_X, Config.PITCH_WIDTH / 2 - Config.HOOP_DISTANCES), thickness=Config.HOOP_THICKNESS, radius=Config.HOOP_RADIUS
        )
        
        # Add quaffle
        volleyball = VolleyBall(
            id="volleyball",
            position=Vector2(Config.PITCH_LENGTH / 2, Config.PITCH_WIDTH / 2),
            radius=Config.VOLLEYBALL_RADIUS,
            deacceleration_rate=Config.BALL_DEACCELERATION_RATE,
            reflect_velocity_loss=Config.BALL_REFLECT_VELOCITY_LOSS
        )
        self.game_state.add_volleyball(volleyball)

        # Add 3 bludgers
        for i, position in enumerate([
            (Config.PITCH_LENGTH / 2, Config.VOLLEYBALL_RUNNER_STARTING_Y),
            (Config.KEEPER_ZONE_X, Config.PITCH_WIDTH / 2), 
            (Config.PITCH_LENGTH - Config.KEEPER_ZONE_X, Config.PITCH_WIDTH / 2)
            ]):
            dodgeball = DodgeBall(
                id=f"dodgeball_{i}",
                position=Vector2(position[0], position[1]),
                radius=Config.DODGEBALL_RADIUS,
                deacceleration_rate=Config.BALL_DEACCELERATION_RATE,
                reflect_velocity_loss=Config.BALL_REFLECT_VELOCITY_LOSS,
                dead_velocity_threshold=Config.DODGEBALL_DEAD_VELOCITY_THRESHOLD
            )
            self.game_state.add_dodgeball(dodgeball)

    def _initialize_flag_seeker_entities(self):
        """Add the seekers and the flag runner used in the flag seeker phase.

        Seekers are never part of the room slot layout, so they are created here
        instead of on game start and stay out of `self.players` (the lobby list).
        Both teams line up along the far touchline, spreading outwards from the
        midline so team 0 and team 1 seekers never overlap.
        """
        seeker_y = self.game_state.boundaries_y[1] - Config.PLAYER_RADIUS
        for team, n_seekers in ((0, Config.N_SEEKERS_TEAM_0), (1, Config.N_SEEKERS_TEAM_1)):
            x_sign = -1 if team == 0 else 1
            for i in range(1, int(n_seekers) + 1):
                seeker_x = self.game_state.midline_x + x_sign * 2 * i * Config.PLAYER_RADIUS
                self.game_state.add_player(Player(
                    id=f"seeker_{team}_{i}",
                    team=team,
                    role=PlayerRole.SEEKER,
                    radius=Config.PLAYER_RADIUS,
                    position=Vector2(seeker_x, seeker_y),
                    max_speed=Config.PLAYER_MAX_SPEED,
                    min_speed=Config.COMPUTER_PLAYER_MIN_SPEED,
                    acceleration=Config.PLAYER_ACCELERATION,
                    deacceleration_rate=Config.PLAYER_DEACCELERATION_RATE,
                    min_dir=Config.COMPUTER_PLAYER_MIN_DIR,
                    throw_velocity=Config.PLAYER_THROW_VELOCITY,
                    min_throw_velocity=Config.PLAYER_MIN_THROW_VELOCITY,
                ))

        self.game_state.add_flag_runner(FlagRunner(
            id="flag_runner",
            position=Vector2(self.game_state.midline_x, Config.PITCH_WIDTH / 2),
            radius=Config.FLAG_RUNNER_RADIUS,
            max_speed=Config.FLAG_RUNNER_MAX_SPEED,
            min_speed=Config.FLAG_RUNNER_MIN_SPEED,
            acceleration=Config.FLAG_RUNNER_ACCELERATION,
            deacceleration_rate=Config.FLAG_RUNNER_DEACCELERATION_RATE,
            min_dir=Config.FLAG_RUNNER_MIN_DIR,
            random_direction_factor=Config.FLAG_RUNNER_RANDOM_DIRECTION_FACTOR,
            seeker_avoidance_factor=Config.FLAG_RUNNER_SEEKER_AVOIDANCE_FACTOR,
            boundary_avoidance_factor=Config.FLAG_RUNNER_BOUNDARY_AVOIDANCE_FACTOR,
            boundary_epsilon=Config.FLAG_RUNNER_BOUNDARY_EPSILON,
            interaction_time_threshold=Config.FLAG_RUNNER_INTERACTION_TIME_THRESHOLD,
            catch_probability=Config.FLAG_RUNNER_CATCH_PROBABILITY
        ))

    def add_cpu_player(self, team: int, role: str):
        """
        Add a computer player to `players` and the game state, at a random spot 10-25 m from the
        high-x end of the pitch (for both teams).

        Unlike humans, computer players have no dead zone (`min_dir`) and no minimum speed.
        """
        cpu_id = str(uuid.uuid4())
        self.cpu_player_ids.append(cpu_id)
        self.players[cpu_id] = {
            "id": cpu_id,
            "name": f"CPUFadd_{cpu_id[:4]}",
            "team": team,
            "role": role
        }
        self.game_state.add_player(Player(
            id=cpu_id,
            team=team,
            role=PlayerRole(role),
            radius=Config.PLAYER_RADIUS,
            position=Vector2(
                random.uniform(Config.PITCH_LENGTH - 25, Config.PITCH_LENGTH - 10) if team == 0 else random.uniform(Config.PITCH_LENGTH - 25, Config.PITCH_LENGTH - 10),
                random.uniform(10, Config.PITCH_WIDTH - 10)
            ),
            max_speed=Config.PLAYER_MAX_SPEED,
            min_speed=Config.COMPUTER_PLAYER_MIN_SPEED, # important difference to normal player
            acceleration=Config.PLAYER_ACCELERATION,
            deacceleration_rate=Config.PLAYER_DEACCELERATION_RATE,
            min_dir=Config.COMPUTER_PLAYER_MIN_DIR, # important difference to normal player
            throw_velocity=Config.PLAYER_THROW_VELOCITY,
            min_throw_velocity=Config.PLAYER_MIN_THROW_VELOCITY,
        ))

# ==================== LOBBY STATE ====================

class LobbyManager:
    """All rooms of the server by room id. They only live in memory."""

    def __init__(self):
        self.rooms: Dict[str, GameRoom] = {}
        self.waiting_connections: Dict[str, Dict] = {}  # temp storage for connections
    
    def create_room(self, creator_id: str, creator_name: str) -> tuple[str, str]:
        """Create a new room, returns (room_id, passkey); the passkey is always empty"""
        room_id = str(uuid.uuid4())[:8]
        # We no longer require a passkey; keep the field for compatibility but leave empty
        passkey = ""

        room = GameRoom(room_id, passkey, creator_id, creator_name)
        self.rooms[room_id] = room
        return room_id, passkey
    
    def get_room(self, room_id: str) -> Optional[GameRoom]:
        """Get room by ID"""
        return self.rooms.get(room_id)
    
    def join_room(self, room_id: str, passkey: Optional[str] = None) -> bool:
        """Join room by id. Passkey is ignored for now (kept for compatibility)."""
        room = self.rooms.get(room_id)
        return room is not None
    
    def rematch(self, room: GameRoom, player_id: str) -> GameRoom:
        """
        Bring a player of a finished game into the room of its rematch, on the position they had if it is free.

        The first one opens that room, with the settings of the old one, and becomes its creator.
        """
        rematch_room = self.rooms.get(room.rematch_room_id)
        player = room.players[player_id]
        if rematch_room is None:
            room_id, _ = self.create_room(room.creator_id, player["name"])
            room.rematch_room_id = room_id
            rematch_room = self.rooms[room_id]
            rematch_room.creator_player_id = player_id
            rematch_room.is_public = room.is_public
            rematch_room.player_counter = room.player_counter
            rematch_room.team_names = list(room.team_names)
            rematch_room.cpu_skill = list(room.cpu_skill)
            rematch_room.startup_roles = [dict(roles) for roles in room.startup_roles]
            rematch_room.startup_time_limit = room.startup_time_limit
            rematch_room.slot_appearances = dict(room.slot_appearances)
            rematch_room.set_seeker_minutes(room.seeker_minutes)
        if player_id not in rematch_room.players:
            rematch_room.add_player(player["name"], player.get("appearance"), player_id)
            rematch_room.player_tokens[player_id] = room.player_tokens[player_id] # the browser keeps using it
            slot = room.find_player_slot(player_id)
            if slot is not None and not rematch_room.game_started:
                rematch_room.set_player_slot(player_id, slot) # refused if somebody else has it
        return rematch_room

    def list_available_rooms(self) -> list:
        """List the rooms one can join from the lobby: public, with somebody in them, not started and not full"""
        available = []
        for room_id, room in self.rooms.items():
            if room.is_tutorial or not room.is_public or not room.lobby_connections:
                continue
            if not room.game_started and len(room.players) < room.max_players:
                available.append({
                    "room_id": room_id,
                    "creator_name": room.creator_name,
                    "players_count": len(room.players),
                    "max_players": room.max_players
                })
        return available

lobby_manager = LobbyManager()

# ==================== HTTP ROUTES ====================

@app.get("/")
async def root():
    """Serve lobby page"""
    return FileResponse("client/lobby.html")


@app.get("/license")
async def license_text():
    """Serve the license of the game with those of the sounds and libraries in it, linked in the credits."""
    return FileResponse("LICENSE", media_type="text/plain; charset=utf-8")


@app.get("/tutorial")
async def tutorial_room_page():
    """Serve the tutorial room, where one picks a part of the tutorial."""
    return FileResponse("client/tutorial.html")


@app.get("/room")
async def room_lobby_page():
    """Serve dedicated room lobby page."""
    return FileResponse("client/room.html")

@app.get("/game")
async def game():
    """Serve game page"""
    return FileResponse("client/game.html")

@app.get("/replay")
async def replay_room_page():
    """Serve the replay room, where one watches a finished game (?room=<room id>)."""
    return FileResponse("client/replay.html")


@app.get("/api/replays/{room_id}")
async def replay_data(room_id: str):
    """
    The recording of a finished game (format in game_replay.py), rebuilt from the room log.

    Works without the room as well, e.g. after a restart. Errors are {"error": code}, with the codes
    replay_not_found, game_not_over and replay_failed.
    """
    log_path = None
    room = lobby_manager.get_room(room_id)
    if room is not None:
        if not room.has_replay():
            return JSONResponse({"error": "replay_not_found"}, status_code=404)
        if not room.game_state.is_game_over:
            return JSONResponse({"error": "game_not_over"}, status_code=409)
        room.room_jsonl_logger.flush()
        log_path = room.room_jsonl_logger.state_path
    try:
        path = await game_replay.get_replay_file(room_id, log_path)
    except game_replay.ReplayError as error:
        return JSONResponse({"error": error.code}, status_code=error.status)
    return FileResponse(path, media_type="application/octet-stream",
                        headers={"Content-Encoding": "gzip", "Cache-Control": "no-cache"})


@app.get("/api/rooms")
async def list_rooms():
    """List available rooms: public, with somebody in them, not started and not full."""
    return {"rooms": lobby_manager.list_available_rooms()}


@app.get("/api/rooms/{room_id}/spoken_name/{player_id}")
async def spoken_name(room_id: str, player_id: str, language: str = "en", x_player_token: str = Header("")):
    """
    Donatella says the name of a trainee (Ogg audio), only for the trainee; 204 when the server
    has no voice (see voice/name_recorder.py).
    """
    room = lobby_manager.get_room(room_id)
    if room is None or not room.is_tutorial or not room.is_player(player_id, x_player_token):
        return Response(status_code=404)
    sound = await asyncio.to_thread(record_name, room.players[player_id]["name"], language)
    if sound is None:
        return Response(status_code=204)
    return Response(sound, media_type="audio/ogg", headers={"Cache-Control": "no-store"})


@app.get("/api/rooms/{room_id}/bandwidth")
async def room_bandwidth(room_id: str):
    """Return bandwidth usage statistics for a room.

    Returns the total bytes and messages broadcast to the game clients of this room
    (each client counts), or an error field if the room does not exist.
    """
    room = lobby_manager.get_room(room_id)
    if not room:
        return {"error": "room_not_found"}
    return {
        "room_id": room_id,
        "bytes_sent_total": getattr(room, 'bytes_sent_total', 0),
        "messages_sent_total": getattr(room, 'messages_sent_total', 0),
        "broadcast_count": getattr(room, '_broadcast_count', 0),
        "connected_clients": len(getattr(room, 'client_connections', {})),
        "recent_history_seconds": getattr(room, 'max_history_seconds', 0)
    }


@app.get("/api/rooms/{room_id}/bandwidth_rate")
async def room_bandwidth_rate(room_id: str, window: Optional[float] = 5.0):
    """Return bandwidth rate for last `window` seconds (bytes/sec and messages/sec).

    Query param `window` is seconds (float). Defaults to 5.0 seconds; only the last 120 seconds are kept.
    """
    room = lobby_manager.get_room(room_id)
    if not room:
        return {"error": "room_not_found"}

    now = time.time()
    window_seconds = float(window) if window is not None else 5.0
    threshold = now - window_seconds

    # purge old entries beyond max_history_seconds to keep deque bounded
    try:
        max_age = getattr(room, 'max_history_seconds', 120)
        cutoff = now - max_age
        while room.recent_sends and room.recent_sends[0][0] < cutoff:
            room.recent_sends.popleft()
    except Exception:
        pass

    bytes_in_window = 0
    msgs_in_window = 0
    for ts, b in room.recent_sends:
        if ts >= threshold:
            bytes_in_window += b
            msgs_in_window += 1

    bytes_per_sec = bytes_in_window / window_seconds if window_seconds > 0 else 0.0
    msgs_per_sec = msgs_in_window / window_seconds if window_seconds > 0 else 0.0

    return {
        "room_id": room_id,
        "window_seconds": window_seconds,
        "bytes_last_window": bytes_in_window,
        "bytes_per_second": bytes_per_sec,
        "messages_last_window": msgs_in_window,
        "messages_per_second": msgs_per_sec,
        "connected_clients": len(getattr(room, 'client_connections', {}))
    }

# ==================== WEBSOCKET HANDLERS ====================

@app.websocket("/ws/lobby")
async def websocket_lobby(websocket: WebSocket):
    """
    Lobby connection, used by the lobby page and the room page (JSON messages only).

    Client messages (`type`): create_room, create_tutorial_room, list_rooms, join_room,
    attach_room_lobby (the room page reattaches after navigating), set_room_slot, update_player,
    update_team_name, set_cpu_skill, set_startup_role, set_room_settings,
    set_appearance, start_game.

    room_created and join_successful bring the secret `player_token`, which attach_room_lobby has to
    send. All messages about a player are only accepted on a connection that created, joined or
    attached as this player.

    Server messages: room_created, rooms_list, join_successful / join_failed,
    attach_successful / attach_failed, start_successful / start_failed, update_failed, and
    players_updated to everybody in the room lobby after a change.
    """
    await websocket.accept()
    client_id = str(uuid.uuid4())
    own_players: set[tuple[str, str]] = set() # (room id, player id) this connection may act for

    try:
        while True:
            try:
                data = await websocket.receive_text()
            except WebSocketDisconnect:
                # Client disconnected normally
                break
            except Exception as e:
                logger.exception("Error receiving text from websocket for client=%s: %s", client_id, e)
                break

            try:
                message = json.loads(data)
            except Exception as e:  
                logger.exception("Failed to parse JSON from client=%s: %s data=%s", client_id, e, data)
                # skip invalid message and continue
                continue

            if not isinstance(message, dict):
                continue
            message_type = message.get("type")

            if message_type not in ("create_room", "create_tutorial_room", "list_rooms", "join_room", "attach_room_lobby"):
                ids = (message.get("room_id"), message.get("player_id"))
                if not all(isinstance(value, str) for value in ids) or ids not in own_players:
                    await websocket.send_json({
                        "type": "start_failed" if message_type == "start_game" else "update_failed",
                        "error": "Player not found in room",
                    })
                    continue

            if message_type in ("create_room", "create_tutorial_room"):
                room_id, passkey = lobby_manager.create_room(client_id, "player 1")
                # Add the creator as a player in the room so they appear in the waiting list
                room = lobby_manager.get_room(room_id)
                if message_type == "create_tutorial_room":
                    setup_tutorial_room(room)
                creator_player_id = room.add_player(*await wanted_identity(message))
                room.creator_name = room.players[creator_player_id]["name"]
                room.creator_player_id = creator_player_id

                # Track this websocket as a lobby connection for the room and map player->client
                room.lobby_connections[client_id] = websocket
                room.player_to_client[creator_player_id] = client_id
                own_players.add((room_id, creator_player_id))

                await websocket.send_json({
                    "type": "room_created",
                    "room_id": room_id,
                    "passkey": passkey,
                    "player_id": creator_player_id,
                    "player_token": room.player_tokens[creator_player_id],
                    **room.lobby_state(),
                    "tutorial": room.is_tutorial,
                })
            
            elif message_type == "list_rooms":
                rooms = lobby_manager.list_available_rooms()
                await websocket.send_json({
                    "type": "rooms_list",
                    "rooms": rooms
                })
            
            elif message_type == "join_room":
                room_id = message.get("room_id")
                passkey = message.get("passkey")
                
                if lobby_manager.join_room(room_id, passkey):
                    room = lobby_manager.get_room(room_id)
                    # Add player to room
                    player_id = room.add_player(*await wanted_identity(message))
                    # Track this websocket as a lobby connection for the room and map player->client
                    room.lobby_connections[client_id] = websocket
                    room.player_to_client[player_id] = client_id
                    own_players.add((room_id, player_id))

                    await websocket.send_json({
                        "type": "join_successful",
                        "room_id": room_id,
                        "player_id": player_id,
                        "player_token": room.player_tokens[player_id],
                        **room.lobby_state(),
                    })
                    # Notify other lobby connections in the room about the new player
                    await broadcast_lobby(room, {
                        "type": "players_updated",
                        "room_id": room_id,
                        **room.lobby_state(),
                    })
                else:
                    await websocket.send_json({
                        "type": "join_failed",
                        "error": "Invalid room ID or passkey"
                    })

            elif message_type == "attach_room_lobby":
                # Reattach a websocket after navigating to /room page.
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "attach_failed", "error": "Room not found"})
                    continue

                if not room.is_player(player_id, message.get("player_token")):
                    await websocket.send_json({"type": "attach_failed", "error": "Player not found in room"})
                    continue

                own_players.add((room_id, player_id))
                room.lobby_connections[client_id] = websocket
                room.player_to_client[player_id] = client_id

                await websocket.send_json({
                    "type": "attach_successful",
                    "room_id": room_id,
                    "player_id": player_id,
                    "is_creator": player_id == getattr(room, "creator_player_id", None),
                    **room.lobby_state(),
                })

            elif message_type == "set_room_slot":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                target_slot = message.get("target_slot")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "update_failed", "error": "Room not found"})
                    continue

                if player_id not in room.players:
                    await websocket.send_json({"type": "update_failed", "error": "Player not found in room"})
                    continue

                if room.game_started:
                    if room.is_tutorial:
                        await websocket.send_json({"type": "update_failed", "error": "Positions are fixed in the tutorial"})
                        continue
                    success, reason = room.move_player_slot_in_game(player_id, target_slot)
                else:
                    success, reason = room.set_player_slot(player_id, target_slot)
                if not success:
                    await websocket.send_json({"type": "update_failed", "error": reason})
                    continue

                await broadcast_lobby(room, {
                    "type": "players_updated",
                    "room_id": room_id,
                    **room.lobby_state(),
                })

                if room.game_started:
                    # The game is usually paused while slots change, so there is no state
                    # update to carry the new controlled player: tell the client directly.
                    controlled_id = room.get_controlled_player_id(player_id) if player_id in room.controlled_player_by_player else None
                    for game_cid, game_pid in list(room.game_client_player_ids.items()):
                        game_ws = room.client_connections.get(game_cid)
                        if game_pid == player_id and game_ws is not None:
                            try:
                                await game_ws.send_json({"type": "controlled_player", "controlled_player_id": controlled_id})
                            except Exception:
                                pass
                    await broadcast_tactics(room) # maybe those of the other team

            elif message_type == "update_player":
                # Rename a player. Team and role only change with set_room_slot, which checks them.
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "update_failed", "error": "Room not found"})
                    continue
                name, name_error = await asyncio.to_thread(validate_display_name, message.get("name", ""), MAX_PLAYER_NAME_LENGTH)
                if name_error:
                    await websocket.send_json({"type": "update_failed", **name_error, "field": "name"})
                    continue
                player = room.players.get(player_id)
                if player is None:
                    await websocket.send_json({"type": "update_failed", "error": "Player not found in room"})
                    continue

                player["name"] = name
                if player_id == room.creator_player_id:
                    room.creator_name = name
                await broadcast_lobby(room, {
                    "type": "players_updated",
                    "room_id": room_id,
                    **room.lobby_state(),
                })

            elif message_type == "update_team_name":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                team = message.get("team")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "update_failed", "error": "Room not found"})
                    continue
                if team not in (0, 1):
                    await websocket.send_json({"type": "update_failed", "error": "Invalid team", "field": "team_name"})
                    continue
                if not room.can_rename_team(player_id, team):
                    await websocket.send_json({"type": "update_failed", "error": "Only the room creator or players of that team can rename it", "field": "team_name"})
                    continue
                team_name, name_error = await asyncio.to_thread(validate_display_name, message.get("name", ""), MAX_TEAM_NAME_LENGTH)
                if name_error:
                    await websocket.send_json({"type": "update_failed", **name_error, "field": "team_name"})
                    continue

                room.team_names[team] = team_name
                await broadcast_lobby(room, {
                    "type": "players_updated",
                    "room_id": room_id,
                    **room.lobby_state(),
                })
                if room.game_started:
                    await broadcast_to_room(room, {"type": "team_names", "team_names": room.team_names})

            elif message_type == "set_cpu_skill":
                # Skill level of one team's computer players. Anyone in the room may set it
                # for either team, before and during the game.
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                team = message.get("team")
                level = message.get("level")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "update_failed", "error": "Room not found", "field": "cpu_skill"})
                    continue
                if player_id not in room.players:
                    await websocket.send_json({"type": "update_failed", "error": "Player not found in room", "field": "cpu_skill"})
                    continue
                # type checks first: JSON may carry 1.0, true or a list here
                if type(team) is not int or team not in (0, 1):
                    await websocket.send_json({"type": "update_failed", "error": "Invalid team", "field": "cpu_skill"})
                    continue
                if not isinstance(level, str) or level not in Config.COMPUTER_PLAYER_KWARGS['skill_kwargs']['levels']:
                    await websocket.send_json({"type": "update_failed", "error": "Invalid computer skill level", "field": "cpu_skill"})
                    continue

                room.cpu_skill[team] = level
                if room.computer_player is not None:
                    room.computer_player.set_skill(team, level)
                await broadcast_lobby(room, {
                    "type": "players_updated",
                    "room_id": room_id,
                    **room.lobby_state(),
                })

            elif message_type in ("set_startup_role", "set_room_settings", "set_appearance"):
                # Who starts where (anyone in the room, for either team), the room settings
                # (room creator only: startup_time_limit, seeker_minutes, is_public) and the look of a player, all until the game starts.
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                room = lobby_manager.get_room(room_id)

                if not room:
                    await websocket.send_json({"type": "update_failed", "error": "Room not found"})
                    continue
                success, reason = True, "ok"
                if player_id not in room.players:
                    success, reason = False, "Player not found in room"
                elif room.game_started:
                    success, reason = False, "The game has already started"
                elif message_type == "set_startup_role":
                    success, reason = room.set_startup_role(str(message.get("slot")), str(message.get("startup_role")))
                elif message_type == "set_appearance":
                    success, reason = room.set_appearance(player_id, str(message.get("slot")), message.get("appearance"))
                elif player_id != room.creator_player_id:
                    success, reason = False, "Only the room creator can change these settings"
                else:
                    # only the settings in the message change
                    time_limit = message.get("startup_time_limit", room.startup_time_limit)
                    seeker_minutes = message.get("seeker_minutes", room.seeker_minutes)
                    is_public = message.get("is_public", room.is_public)
                    low, high = Config.STARTUP_TIME_LIMIT_RANGE
                    if not (time_limit is None or (type(time_limit) is int and low <= time_limit <= high)):
                        success, reason = False, "Invalid time limit"
                    elif type(seeker_minutes) is not int or seeker_minutes not in Config.SEEKER_FLOOR_MINUTES_CHOICES or type(is_public) is not bool:
                        success, reason = False, "Invalid room settings"
                    else:
                        room.startup_time_limit = time_limit
                        room.set_seeker_minutes(seeker_minutes)
                        room.is_public = is_public
                if not success:
                    await websocket.send_json({"type": "update_failed", "error": reason, "field": message_type})
                    continue

                await broadcast_lobby(room, {
                    "type": "players_updated",
                    "room_id": room_id,
                    **room.lobby_state(),
                })

            elif message_type == "start_game":
                # Room creator requests to start the game
                room_id = message.get("room_id")
                requester_player_id = message.get("player_id")
                room = lobby_manager.get_room(room_id)
                if not room:
                    await websocket.send_json({"type": "start_failed", "error": "Room not found"})
                elif requester_player_id != getattr(room, "creator_player_id", None):
                    await websocket.send_json({"type": "start_failed", "error": "Only the room creator can start the game"})
                elif getattr(room, "game_started", False):
                    # Idempotent re-start: the game is already running (e.g. the tutorial
                    # navigated back to the room page and pressed Start again). Do NOT
                    # re-initialize entities/logic — just hand the client back to the game.
                    for cid, ws in list(room.lobby_connections.items()):
                        pids = [pid for pid, mapped_cid in room.player_to_client.items() if mapped_cid == cid]
                        pid = pids[0] if pids else None
                        try:
                            await ws.send_json({
                                "type": "start_successful",
                                "room_id": room_id,
                                "player_id": pid,
                                "players": room.lobby_players(),
                            })
                        except Exception:
                            pass
                else:
                    # Ensure the creator has a player entry; create one if missing
                    creator_player_id = None
                    if getattr(room, "creator_player_id", None) in room.players:
                        creator_player_id = room.creator_player_id
                    else:
                        for pid, pdata in room.players.items():
                            # fallback heuristic for older rooms
                            if pdata.get("name") == room.creator_name:
                                creator_player_id = pid
                                break

                    if not creator_player_id:
                        creator_player_id = str(uuid.uuid4())
                        room.players[creator_player_id] = {
                            "id": creator_player_id,
                            "name": room.creator_name,
                            "team": 0,
                            "role": "chaser"
                        }
                    room.creator_player_id = creator_player_id

                    # add human player entities from current slot assignment
                    human_players_by_team: Dict[int, List[str]] = {0: [], 1: []}
                    for pid, pdata in room.players.items():
                        team = pdata.get("team")
                        try:
                            team = int(team)
                        except Exception:
                            team = None
                        role = pdata.get("role")
                        if team in (0, 1) and role in ("chaser", "keeper", "beater"):
                            human_players_by_team[int(team)].append(pid)

                    for team, player_ids in human_players_by_team.items():
                        for idx, pid in enumerate(player_ids):
                            pdata = room.players.get(pid)
                            if pdata is None:
                                continue
                            role = pdata.get("role", "chaser")
                            try:
                                existing_player = room.game_state.get_player(pid)
                                if existing_player is not None:
                                    existing_player.team = team
                                    existing_player.role = PlayerRole(role)
                                    room.game_state.update_player(existing_player)
                                else:
                                    player_entity = Player(
                                        id=pid,
                                        team=team,
                                        role=PlayerRole(role),
                                        radius=Config.PLAYER_RADIUS,
                                        position=Vector2(
                                            5 if team == 0 else (Config.PITCH_LENGTH - 5),
                                            Config.PITCH_WIDTH / 2 + (idx * 1.5),
                                        ),
                                        max_speed=Config.PLAYER_MAX_SPEED,
                                        min_speed=Config.PLAYER_MIN_SPEED,
                                        acceleration=Config.PLAYER_ACCELERATION,
                                        deacceleration_rate=Config.PLAYER_DEACCELERATION_RATE,
                                        min_dir=Config.PLAYER_MIN_DIR,
                                        throw_velocity=Config.PLAYER_THROW_VELOCITY,
                                        min_throw_velocity=Config.PLAYER_MIN_THROW_VELOCITY,
                                    )
                                    room.game_state.add_player(player_entity)
                            except Exception:
                                pass

                    # add computer players for all missing players
                    n_players_per_role_per_team = {
                        0: {
                            "chaser": 0,
                            "keeper": 0,
                            "beater": 0
                        },
                        1: {
                            "chaser": 0,
                            "keeper": 0,
                            "beater": 0
                        }
                    }
                    for player_id, player_data in room.players.items():
                        team = player_data.get("team")
                        try:
                            team = int(team)
                        except Exception:
                            team = None
                        role = player_data.get("role")
                        if team in (0, 1) and role in n_players_per_role_per_team[int(team)]:
                            n_players_per_role_per_team[int(team)][role] += 1

                    if n_players_per_role_per_team[0]["chaser"] < Config.N_CHASERS_TEAM_0:
                        for _ in range(Config.N_CHASERS_TEAM_0 - n_players_per_role_per_team[0]["chaser"]):
                            room.add_cpu_player(team=0, role="chaser")
                    if n_players_per_role_per_team[1]["chaser"] < Config.N_CHASERS_TEAM_1:
                        for _ in range(Config.N_CHASERS_TEAM_1 - n_players_per_role_per_team[1]["chaser"]):
                            room.add_cpu_player(team=1, role="chaser")
                    if n_players_per_role_per_team[0]["keeper"] < Config.N_KEEPERS_TEAM_0:
                        for _ in range(Config.N_KEEPERS_TEAM_0 - n_players_per_role_per_team[0]["keeper"]):
                            room.add_cpu_player(team=0, role="keeper")
                    if n_players_per_role_per_team[1]["keeper"] < Config.N_KEEPERS_TEAM_1:
                        for _ in range(Config.N_KEEPERS_TEAM_1 - n_players_per_role_per_team[1]["keeper"]):
                            room.add_cpu_player(team=1, role="keeper")
                    if n_players_per_role_per_team[0]["beater"] < Config.N_BEATERS_TEAM_0:
                        for _ in range(Config.N_BEATERS_TEAM_0 - n_players_per_role_per_team[0]["beater"]):
                            room.add_cpu_player(team=0, role="beater")
                    if n_players_per_role_per_team[1]["beater"] < Config.N_BEATERS_TEAM_1:
                        for _ in range(Config.N_BEATERS_TEAM_1 - n_players_per_role_per_team[1]["beater"]):
                            room.add_cpu_player(team=1, role="beater")

                    room.game_state.max_player_radius = max(player.radius for player in room.game_state.players.values())

                    # Freeze the entity order. `players_order` in initial_state is taken from
                    # this map so the two can never diverge, and no player is added or removed
                    # once the game has started.
                    room.player_index_by_id = {pid: i for i, pid in enumerate(room.game_state.players)}
                    room.looks = room.build_looks()
                    # Every human slot player starts out controlling its own entity.
                    room.controlled_player_by_player = {
                        pid: pid
                        for team_player_ids in human_players_by_team.values()
                        for pid in team_player_ids
                        if pid in room.game_state.players
                    }

                    room.awaited_players = set(room.controlled_player_by_player)

                    room.game_started = True
                    # reinitialize game logic system with all players and balls
                    room.game_logic = GameLogic(room.game_state, log_level=Config.GAME_LOGIC_UPDATE_LOG_LEVEL)
                    room.install_throw_direction_provider()

                    # initialize computer player. The controlled ids are passed per make_move
                    # call, since which players the CPU drives changes with player switches.
                    room.computer_player = room.computer_player_class(
                        room.game_logic,
                        computer_player_log_level=Config.COMPUTER_PLAYER_LOG_LEVEL,
                        logger_name=room.room_jsonl_logger.computer_player_logger_name,
                        skill_levels=list(room.cpu_skill),
                        **Config.COMPUTER_PLAYER_KWARGS
                    )

                    if not room.is_tutorial:
                        room.count_stats()

                    # The players line up first; the game loop starts the game after that. The tutorial
                    # stages its own scenes.
                    if not room.is_tutorial:
                        entities = room.entity_by_slot()
                        room.create_startup(
                            [{role: entities[slot] for role, slot in roles.items()} for roles in room.startup_roles],
                            room.startup_time_limit,
                        )

                    # Broadcast start to all lobby connections in the room so every client
                    # receives their assigned player_id (if any) and can open the game page.
                    try:
                        for cid, ws in list(room.lobby_connections.items()):
                            # find player_id(s) associated with this client id
                            pids = [pid for pid, mapped_cid in room.player_to_client.items() if mapped_cid == cid]
                            # choose first player id if present, else None
                            pid = pids[0] if pids else None
                            try:
                                await ws.send_json({
                                    "type": "start_successful",
                                    "room_id": room_id,
                                    "player_id": pid,
                                    "players": room.lobby_players()
                                })
                            except Exception:
                                # ignore send failures; cleanup will happen on disconnect
                                pass
                    except Exception:
                        # Fallback: at least reply to requester
                        await websocket.send_json({
                            "type": "start_successful",
                            "room_id": room_id,
                            "player_id": creator_player_id,
                            "players": room.lobby_players()
                        })
    
    except WebSocketDisconnect:
        pass
    finally:
        # Clean up lobby connection mappings for this websocket/client.
        # Runs on graceful close too (the receive loop breaks instead of raising).
        try:
            for r in list(lobby_manager.rooms.values()):
                if hasattr(r, 'lobby_connections') and client_id in r.lobby_connections:
                    try:
                        del r.lobby_connections[client_id]
                    except KeyError:
                        pass

                # remove any player->client mappings that pointed to this client_id
                to_remove = [pid for pid, cid in getattr(r, 'player_to_client', {}).items() if cid == client_id]
                for pid in to_remove:
                    try:
                        del r.player_to_client[pid]
                    except KeyError:
                        pass

                mark_room_abandoned(r)
        except Exception:
            pass


async def broadcast_lobby(room: GameRoom, message: dict):
    """Send a message to all lobby websocket connections for a room."""
    disconnected = set()
    for cid, ws in list(room.lobby_connections.items()):
        try:
            await ws.send_json(message)
        except Exception:
            disconnected.add(cid)

    for cid in disconnected:
        try:
            del room.lobby_connections[cid]
        except KeyError:
            pass

async def receive_game_auth(websocket: WebSocket, room: GameRoom, player_id: str) -> bool:
    """Wait for the first message of a game connection; whether it has the token of the player."""
    try:
        message = json.loads(await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_SECONDS))
    except (asyncio.TimeoutError, WebSocketDisconnect, KeyError, ValueError):
        return False
    return isinstance(message, dict) and message.get("type") == "auth" and room.is_player(player_id, message.get("token"))


@app.websocket("/ws/game/{room_id}/{player_id}")
async def websocket_game(websocket: WebSocket, room_id: str, player_id: str):
    """
    Game connection of one player or spectator of a room.

    The first client message must be {"type": "auth", "token": <player_token of the lobby>}.

    Client messages: binary frames with the steering direction (two little-endian float16, x and y),
    and JSON with `type` player_input (the same direction), throw_start, throw_end, claim,
    switch_player, set_defence_tactic, set_seeker_tactic, request_move, throw_assist, get_match_stats, rematch (after the game), settings_open, settings_close or tutorial_step (tutorial rooms only).

    Server messages: initial_state once, then a binary state update per game tick (layout in
    StateEncoder, state_broadcast.py). JSON in between: game_paused, human_names, team_names, controlled_player,
    switch_player_failed, match_stats (GameRoom.stats_message, only to who asked), rematch (the room to go to), rematch_available, startup (GameStartup.message, while the players line up), the referee calls
    penalty_turnover, inbounding and reset, tactics and defence_call (not to everybody, see broadcast_tactics), and tutorial_event. During the startup, throw_start
    confirms the starting position or being ready.
    """
    await websocket.accept()

    room = lobby_manager.get_room(room_id)
    if not room:
        # the client stops reconnecting on this code
        await websocket.close(code=WS_CLOSE_ROOM_NOT_FOUND, reason="Room not found")
        return
    if not await receive_game_auth(websocket, room, player_id):
        with contextlib.suppress(RuntimeError): # the client may be gone already
            await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason="Not a player of this room")
        return

    client_id = str(uuid.uuid4())
    room.client_connections[client_id] = websocket
    room.game_client_player_ids[client_id] = player_id
    room.abandoned_at = None
    room.awaited_players.discard(player_id)
    is_spectator = room.players.get(player_id, {}).get("role") == "spectator"
    if not is_spectator:
        steered_id = player_switch.take_back(room, player_id)
        if steered_id is not None:
            steered_player = room.game_state.players[steered_id]
            player_switch.apply_human_tuning(steered_player)
            steered_player.is_holding_tackle = False # the CPU may have steered it until now
    # A page that is loaded anew has no menu open, even if the old connection is not closed yet.
    room.settings_open_by.discard(player_id)
    if room.refresh_paused():
        await broadcast_to_room(room, room.pause_state_message())

    try:
        # Send initial game state. This is the one broadcast carrying full player
        # information; the per-tick updates only carry the controlled player index.
        await websocket.send_json({
            "type": "initial_state",
                "game_state": room.game_state.serialize_to_broadcast(),
                # send ordered id lists so clients can map binary updates to entities
                "players_order": list(room.player_index_by_id) or list(room.game_state.players.keys()),
                "balls_order": list(room.game_state.balls.keys()),
                # which entity this client steers right now, so the first frame is
                # correct without waiting for a binary state update
                "controlled_player_id": room.controlled_player_by_player.get(player_id),
                "is_tutorial": room.is_tutorial,
                # whether the game over box can offer the replay
                "has_replay": room.has_replay(),
                "rematch_available": room.rematch_room_id in lobby_manager.rooms,
                "paused": room.pause_state_message(),
                "team_names": room.team_names,
                "human_names": room.human_names(),
                # how the players look in the 3D views
                "looks": room.looks,
                # the line-up before the game, None once it runs
                "startup": room.startup.message() if room.is_starting_up() else None,
                # charge bars of a throw at full strength (one per tick)
                "throw_charge_full_ticks": room.game_state.throw_charge_full_ticks,
                # send the fixed game tick duration once so the client can extrapolate between updates
                "tick_time_seconds": tick_time_seconds(),
            "players": list(room.players.values()),
            # expose a small subset of server-side config so clients render to scale
            "config": client_config()
        })

        while True:
            try:
                raw = await websocket.receive()
            except WebSocketDisconnect:
                # Client disconnected normally
                break
            except Exception as e:
                logger.exception("Error receiving from websocket for room=%s player=%s: %s", room_id, player_id, e)
                break
            if raw.get('type') == 'websocket.disconnect':
                break
            # Text messages remain JSON commands
            if raw.get('type') == 'websocket.receive' and 'text' in raw and raw['text'] is not None:
                try:
                    message = json.loads(raw['text'])
                except Exception:
                    continue

                message_type = message.get("type")

                # Input always targets the entity this connection currently steers,
                # which is its own player until it switches to a teammate.
                controlled_player_id = room.get_controlled_player_id(player_id)

                if message_type in ("settings_open", "settings_close"):
                    if not room.is_tutorial:
                        if message_type == "settings_open":
                            room.settings_open_by.add(player_id)
                        else:
                            room.settings_open_by.discard(player_id)
                        if room.refresh_paused():
                            await broadcast_to_room(room, room.pause_state_message())
                        elif room.paused:
                            # someone else opened it too: refresh the "paused by" names
                            await broadcast_to_room(room, room.pause_state_message())
                    continue

                if message_type == "get_match_stats":
                    stats_message = room.stats_message()
                    if stats_message is not None:
                        await websocket.send_json(stats_message)
                    continue

                if message_type == "rematch":
                    if room.game_state.is_game_over and not room.is_tutorial and player_id in room.players:
                        rematch_room = lobby_manager.rematch(room, player_id)
                        await websocket.send_json({"type": "rematch", "room_id": rematch_room.room_id, "player_id": player_id})
                        # the others get a button to follow, they may still be watching a replay
                        await broadcast_to_room(room, {"type": "rematch_available"})
                        await broadcast_lobby(rematch_room, {
                            "type": "players_updated",
                            "room_id": rematch_room.room_id,
                            **rematch_room.lobby_state(),
                        })
                    continue

                if message_type == "throw_assist":
                    if message.get("enabled", True):
                        room.throw_assist_off_by.discard(player_id)
                    else:
                        room.throw_assist_off_by.add(player_id)
                    continue

                if message_type == "throw_end":
                    # also while paused, so a tackle let go during the pause does not stay held
                    room.game_logic.process_action_logic.stop_holding_tackle(controlled_player_id)

                if room.paused and message_type in ("player_input", "throw_start", "throw_end", "claim", "switch_player", "set_defence_tactic", "set_seeker_tactic", "request_move"):
                    continue

                if room.is_starting_up() and message_type in ("throw_start", "claim"):
                    if message_type == "throw_start":
                        room.startup.confirm(controlled_player_id)
                    continue

                if message_type == "player_input":
                    direction_x = message.get("direction_x", 0)
                    direction_y = message.get("direction_y", 0)

                    # Apply input
                    player = room.game_state.get_player(controlled_player_id)
                    if player:
                        # log input for debugging
                        logger.debug(
                            "player_input room=%s player=%s dir=(%s,%s)",
                            room_id,
                            controlled_player_id,
                            direction_x,
                            direction_y,
                        )
                        player.direction.x = float(direction_x)
                        player.direction.y = float(direction_y)

                elif message_type == "throw_start":
                    # the throw (= tackle) action is pressed: tackle until throw_end, and with a ball start charging
                    # the throw, which leaves on throw_end or once full (see ProcessActionLogic.process_throw_charges)
                    process_action_logic = room.game_logic.process_action_logic
                    process_action_logic.cancel_throw_charge(controlled_player_id)
                    process_action_logic.start_throw_charge(controlled_player_id)
                    process_action_logic.start_holding_tackle(controlled_player_id)

                elif message_type == "throw_end":
                    room.game_logic.process_action_logic.release_throw_charge(controlled_player_id)

                elif message_type == "claim":
                    if getattr(room, 'claiming_enabled', True):
                        room.game_logic.process_action_logic.process_claiming(controlled_player_id)

                elif message_type == "switch_player":
                    mode = str(message.get("mode", ""))
                    new_player_id, failure_reason = player_switch.request_switch(
                        room, player_id, controlled_player_id, mode,
                    )
                    if new_player_id is None:
                        # Tell only this client, so it can show the forbidden sign.
                        await websocket.send_json({
                            "type": "switch_player_failed",
                            "mode": mode,
                            "reason": failure_reason,
                        })

                elif message_type in ("set_defence_tactic", "set_seeker_tactic", "request_move"):
                    # for the team of the steered player; spectators have none
                    player = room.game_state.players.get(room.controlled_player_by_player.get(player_id))
                    if player is None or room.computer_player is None or room.game_state.is_game_over:
                        continue
                    if message_type == "set_defence_tactic":
                        accepted = room.computer_player.set_defence_tactic(player.team, message.get("tactic"))
                    elif message_type == "set_seeker_tactic":
                        accepted = room.computer_player.set_seeker_tactic(player.team, message.get("tactic"))
                    else:
                        accepted = room.computer_player.request_move(player.team, message.get("move"))
                    if accepted:
                        await broadcast_tactics(room)

                elif message_type == "tutorial_step":
                    # Only tutorial rooms accept scenario requests
                    if getattr(room, 'is_tutorial', False) and room.tutorial_director is not None:
                        try:
                            events = room.tutorial_director.start_scenario(str(message.get("step")))
                        except Exception:
                            logger.exception("Tutorial scenario setup failed for room=%s", room_id)
                            events = []
                        for event in events:
                            await broadcast_to_room(room, event)

            # Binary frames: treat as player input packed as two float16 values (little-endian)
            elif raw.get('type') == 'websocket.receive' and 'bytes' in raw and raw['bytes'] is not None:
                try:
                    b = raw['bytes']
                    # expect at least 4 bytes: two float16 halves
                    if len(b) >= 4:
                        dx = struct.unpack('<e', b[0:2])[0]
                        dy = struct.unpack('<e', b[2:4])[0]
                        player = room.game_state.get_player(room.get_controlled_player_id(player_id))
                        if player:
                            player.direction.x = float(dx)
                            player.direction.y = float(dy)
                except Exception:
                    logger.exception("Failed to parse binary player input for room=%s player=%s", room_id, player_id)

    except WebSocketDisconnect:
        pass
    finally:
        _drop_game_client(room, client_id)
        if room.refresh_paused():
            await broadcast_to_room(room, room.pause_state_message())
        mark_room_abandoned(room)


def _drop_game_client(room: GameRoom, client_id: str) -> None:
    """Forget a game connection, its open settings menu and throw assist setting; its player goes to the computer.

    Nothing but the connection goes while the same human has another one: after a refresh or a
    reconnect the old connection may close later than the new one opens.
    """
    room.client_connections.pop(client_id, None)
    room.client_state_bytes.pop(client_id, None)
    room.client_tactics.pop(client_id, None)
    room.client_defence_calls.pop(client_id, None)
    connection_player_id = room.game_client_player_ids.pop(client_id, None)
    if connection_player_id is not None and connection_player_id not in room.game_client_player_ids.values():
        room.settings_open_by.discard(connection_player_id)
        room.throw_assist_off_by.discard(connection_player_id)
        room.game_logic.process_action_logic.stop_holding_tackle(room.get_controlled_player_id(connection_player_id))
        player_switch.release_to_connection_player(room, connection_player_id)

async def _send_to_clients(room: GameRoom, payloads: Dict[str, str | bytes]) -> None:
    """Send each client its payload (client_id -> text or bytes) and count the traffic; clients that cannot be reached are dropped."""
    disconnected = []
    for client_id, payload in payloads.items():
        websocket = room.client_connections.get(client_id)
        if websocket is None: # gone while the others were served
            continue
        try:
            if isinstance(payload, bytes):
                size = len(payload)
                await websocket.send_bytes(payload)
            else:
                size = len(payload.encode('utf-8'))
                await websocket.send_text(payload)
        except Exception:
            disconnected.append(client_id)
            continue
        room.bytes_sent_total += size
        room.messages_sent_total += 1
        room.recent_sends.append((time.time(), size))
    for client_id in disconnected:
        _drop_game_client(room, client_id)


async def broadcast_to_room(room: GameRoom, message: dict):
    """Broadcast a JSON message to all game clients in a room."""
    if not room.client_connections:
        return
    # reported by the bandwidth route
    room._broadcast_count += 1
    text = json.dumps(message, separators=(',', ':'), ensure_ascii=False)
    await _send_to_clients(room, {client_id: text for client_id in room.client_connections})


async def broadcast_state(room: GameRoom):
    """
    Send the game clients of a room the state of this tick: the changes, or everything to a client that has none yet.

    After the game is over, a state without changes is only sent once per second.
    """
    if not room.client_connections:
        return
    changes, has_changed = room.state_encoder.encode(room.game_state, *live_extras(room.game_state, room.game_logic))
    if changes is None:
        room.client_state_bytes.clear()
    room.ticks_without_state += 1
    is_quiet = room.game_state.is_game_over and not has_changed and room.ticks_without_state < Config.FPS
    full_frame = None
    payloads = {}
    for client_id in room.client_connections:
        controlled_id = room.controlled_player_by_player.get(room.game_client_player_ids.get(client_id))
        throw_charge = room.game_state.throw_charges.get(controlled_id)
        client_bytes = bytes((
            room.player_index_by_id.get(controlled_id, 255),
            min(255, throw_charge.ticks) if throw_charge is not None else 0,
        ))
        known_bytes = room.client_state_bytes.get(client_id)
        if known_bytes is None:
            if full_frame is None:
                full_frame = room.state_encoder.full_frame()
            payloads[client_id] = with_client_bytes(full_frame, client_bytes)
        elif client_bytes != known_bytes:
            payloads[client_id] = with_client_bytes(changes, client_bytes)
        elif not is_quiet:
            payloads[client_id] = changes
        room.client_state_bytes[client_id] = client_bytes
    if not is_quiet:
        room.ticks_without_state = 0
    if payloads:
        room._broadcast_count += 1
        await _send_to_clients(room, payloads)

async def broadcast_tactics(room: GameRoom):
    """
    Tell the humans of a team its tactics (`tactics`, see ComputerPlayerOrchestrator.tactics_state) when they changed, and the
    defending team and the spectators the defence tactic when it is announced (`defence_call`). `team` is null in a
    `tactics` message when the team has none any more (in the tutorial, after the scenes with tactics).
    The other team must not learn either, so nothing is sent to it: hiding it in the client would not be enough.
    """
    if room.computer_player is None:
        return
    call = room.computer_player.defence_call
    call_number = call.number if call is not None else None
    states = {}
    tactics_payloads = {}
    call_payloads = {}
    for client_id in room.client_connections:
        player = room.game_state.players.get(room.controlled_player_by_player.get(room.game_client_player_ids.get(client_id)))
        team = player.team if player is not None else None
        if team is not None and team not in states:
            state = room.computer_player.tactics_state(team)
            states[team] = {"type": "tactics", "team": team, **state} if state is not None else None
        message = states.get(team)
        if message != room.client_tactics.get(client_id):
            room.client_tactics[client_id] = message
            if message is not None or team is not None:
                tactics_payloads[client_id] = json.dumps(message or {"type": "tactics", "team": None}, separators=(',', ':'))
        # a client that has just connected is not told of a call from before
        is_new = client_id in room.client_defence_calls and room.client_defence_calls[client_id] != call_number
        room.client_defence_calls[client_id] = call_number
        if is_new and call is not None and team in (None, call.team):
            call_payloads[client_id] = json.dumps({"type": "defence_call", "team": call.team, "tactic": call.tactic}, separators=(',', ':'))
    for payloads in (tactics_payloads, call_payloads):
        if payloads:
            await _send_to_clients(room, payloads)


async def broadcast_human_names(room: GameRoom):
    """Tell the clients who steers whom, if that changed since the last call."""
    human_names = room.human_names()
    if human_names != room.last_human_names:
        room.last_human_names = human_names
        await broadcast_to_room(room, {"type": "human_names", "human_names": human_names})


def start_log_limit() -> None:
    """Delete the oldest logs above Config.LOG_MAX_TOTAL_MB, off the event loop."""
    asyncio.get_running_loop().run_in_executor(None, limit_logs, set(lobby_manager.rooms))


@app.get("/health-check")
async def health_check():
    """Liveness check, always returns {"status": "ok"}."""
    return Response(content='{"status": "ok"}', status_code=200)


def _log_step_profile_report(room: GameRoom) -> None:
    """Log step-profiler summary for a room."""
    report = room.game_logic.get_step_profile_report()
    if not report:
        logger.info("No step profiling data captured for room=%s", room.room_id)
        return

    top_n = max(1, int(getattr(Config, 'GAME_LOGIC_STEP_PROFILE_TOP_N', len(report))))
    logger.info(
        "Step profile summary room=%s profiled_ticks=%s top_n=%s",
        room.room_id,
        max(0, room.game_tick_count - int(Config.GAME_LOGIC_STEP_PROFILE_START_TICK)),
        top_n,
    )
    for row in report[:top_n]:
        logger.info(
            "step=%s calls=%s avg_ms=%.4f max_ms=%.4f total_ms=%.4f",
            row['step'],
            row['calls'],
            row['avg_ms'],
            row['max_ms'],
            row['total_ms'],
        )


def _log_cpu_step_profile_report(room: GameRoom) -> None:
    """Log computer-player step-profiler summary for a room."""
    if room.computer_player is None:
        return

    report = room.computer_player.get_step_profile_report()
    if not report:
        logger.info("No computer-player step profiling data captured for room=%s", room.room_id)
        return

    top_n = max(1, int(getattr(Config, 'COMPUTER_PLAYER_STEP_PROFILE_TOP_N', len(report))))
    logger.info(
        "Computer-player step profile summary room=%s profiled_moves=%s top_n=%s",
        room.room_id,
        max(0, room.cpu_move_tick_count - int(Config.COMPUTER_PLAYER_STEP_PROFILE_START_MOVE)),
        top_n,
    )
    for row in report[:top_n]:
        logger.info(
            "cpu_step=%s calls=%s avg_ms=%.4f max_ms=%.4f total_ms=%.4f",
            row['step'],
            row['calls'],
            row['avg_ms'],
            row['max_ms'],
            row['total_ms'],
        )

async def tick_room(room: GameRoom, tick_counter: int, clock_tick: float, clock_tick_game: float,
                    logic_update_times: List[float], cpu_player_times: List[float]) -> None:
    """
    Advance one game by a tick (see game_loop_manager) and append its computing times to the two lists.

    Args:
        clock_tick: Duration of the tick in real seconds.
        clock_tick_game: The same in game seconds.
    """
    room.release_absent_players()
    if Config.GAME_LOGIC_STEP_PROFILING_ENABLED and not room.step_profile_finished:
        profile_start_tick = max(0, int(Config.GAME_LOGIC_STEP_PROFILE_START_TICK))
        profile_num_ticks = max(0, int(Config.GAME_LOGIC_STEP_PROFILE_NUM_TICKS))
        profile_end_tick = profile_start_tick + profile_num_ticks

        if profile_num_ticks > 0:
            if (not room.step_profile_started) and room.game_tick_count >= profile_start_tick:
                room.game_logic.enable_step_profiling(reset_stats=True)
                room.step_profile_started = True
                logger.info(
                    f"Enabled game_logic step profiling for room={room.room_id} at room_tick={room.game_tick_count}"
                )

            if room.step_profile_started and room.game_tick_count >= profile_end_tick:
                room.game_logic.disable_step_profiling()
                room.step_profile_finished = True
                _log_step_profile_report(room)

    # Tutorial director check runs BEFORE the logic update so short-lived
    # flags (e.g. tackling_player_ids) set by player actions are still visible.
    if getattr(room, 'tutorial_director', None) is not None:
        try:
            for tutorial_event in room.tutorial_director.tick():
                await broadcast_to_room(room, tutorial_event)
        except Exception:
            logger.exception('Tutorial director tick failed for room=%s', room.room_id)

    # While the players line up, neither the game nor its clock and logs run
    if room.is_starting_up():
        startup_message = room.update_startup(clock_tick_game, clock_tick)
        if startup_message is not None:
            await broadcast_to_room(room, startup_message)
        await broadcast_human_names(room)
        await broadcast_tactics(room)
        await broadcast_state(room)
        return

    # Update game logic
    game_logic_start = time.monotonic()
    room.game_logic.update(clock_tick_game)
    room.game_tick_count += 1
    logic_update_times.append(time.monotonic() - game_logic_start)
    # Referee calls: penalty turnovers (shown at the spot and announced) and the inbounding team
    for announcement in room.game_logic.penalty_logic.pop_announcements():
        await broadcast_to_room(room, announcement)
        try:
            room.room_jsonl_logger.log_event(room, announcement)
        except Exception:
            logger.exception('Failed to log referee call for room=%s', room.room_id)
    if (room.computer_player is not None and tick_counter % Config.COMPUTER_PLAYER_TICK_RATE == 0
            and not room.game_state.is_game_over):
        if Config.COMPUTER_PLAYER_STEP_PROFILING_ENABLED and not room.cpu_step_profile_finished:
            profile_start_move = max(0, int(Config.COMPUTER_PLAYER_STEP_PROFILE_START_MOVE))
            profile_num_moves = max(0, int(Config.COMPUTER_PLAYER_STEP_PROFILE_NUM_MOVES))
            profile_end_move = profile_start_move + profile_num_moves

            if profile_num_moves > 0:
                if (not room.cpu_step_profile_started) and room.cpu_move_tick_count >= profile_start_move:
                    room.computer_player.enable_step_profiling(reset_stats=True)
                    room.cpu_step_profile_started = True
                    logger.info(
                        f"Enabled computer-player step profiling for room={room.room_id} at cpu_move={room.cpu_move_tick_count}"
                    )

                if room.cpu_step_profile_started and room.cpu_move_tick_count >= profile_end_move:
                    room.computer_player.disable_step_profiling()
                    room.cpu_step_profile_finished = True
                    _log_cpu_step_profile_report(room)

        cpu_player_start = time.monotonic()
        # Recomputed every CPU tick so the AI picks up players humans released
        # and lets go of players humans took over.
        room.computer_player.make_move(
            clock_tick_game * Config.COMPUTER_PLAYER_TICK_RATE,
            room.get_cpu_controlled_player_ids(),
        )
        room.cpu_move_tick_count += 1
        cpu_player_times.append(time.monotonic() - cpu_player_start)

    try:
        if room.room_jsonl_logger is not None:
            room.room_jsonl_logger.log_game_state_snapshot(room)
    except Exception:
        logger.exception('Failed to log game_state snapshot for room=%s', room.room_id)

    await broadcast_human_names(room)
    await broadcast_tactics(room)

    await broadcast_state(room)


async def game_loop_manager():
    """
    The one game loop of the server: advances every started, unpaused room by one tick, at most Config.FPS times per real second.

    While the players of a room line up (GameRoom.startup), only the tutorial director, the startup and the state broadcast run.
    Per room and tick: tutorial director, game logic, referee calls, computer players (every
    COMPUTER_PLAYER_TICK_RATE ticks), logs, state broadcast. The logic and the computer players run in
    the event loop, so slow ticks delay all rooms. Every 100 ticks the timings are logged (level INFO): the averages
    are per loop tick over all rooms, also for the computer players that only move in some of the ticks.
    """
    clock_tick = 1.0 / Config.FPS
    clock_tick_game = clock_tick * Config.GAME_TIME_TO_REAL_TIME_RATIO
    tick_counter = 0
    logic_update_times = []
    cpu_player_times = []
    next_tick_time = time.monotonic()
    while True:
        if len(list(lobby_manager.rooms.items())) == 0:
            # no rooms, sleep longer
            await asyncio.sleep(1.0)
            next_tick_time = time.monotonic()
            continue
        # Remove rooms whose humans have all been gone past the grace period.
        try:
            if sweep_abandoned_rooms(lobby_manager):
                start_log_limit()
            for room_id, room in list(lobby_manager.rooms.items()):
                if room.remove_players_who_left():
                    await broadcast_lobby(room, {"type": "players_updated", "room_id": room_id, **room.lobby_state()})
        except Exception:
            logger.exception('Room sweep failed')
        for room_id, room in list(lobby_manager.rooms.items()):
            # a game that nobody is connected to stands still until somebody returns or the room is removed
            if room.game_started and not room.paused and room.client_connections:
                # An error in one room must not stop the games in the others.
                try:
                    await tick_room(room, tick_counter, clock_tick, clock_tick_game, logic_update_times, cpu_player_times)
                    room.failed_ticks = 0
                except Exception:
                    if room.failed_ticks % 100 == 0: # not in every tick, the error may stay
                        logger.exception('Game tick failed for room=%s', room.room_id)
                    room.failed_ticks += 1
        if tick_counter % 100 == 0:
            avg_logic_update_time = sum(logic_update_times) * 1000 / (100) if logic_update_times else 0
            avg_cpu_player_time = sum(cpu_player_times) * 1000 / (100) if cpu_player_times else 0
            max_logic_update_time = max(logic_update_times) * 1000 if logic_update_times else 0
            max_cpu_player_time = max(cpu_player_times) * 1000 if cpu_player_times else 0
            logger.info(f"Tick {tick_counter} - Avg logic update time: {avg_logic_update_time:.1f}ms,  Max logic update time: {max_logic_update_time:.1f}ms")
            # print(f"logic update time list: {logic_update_times}")
            logger.info(f"Average CPU player time: {avg_cpu_player_time:.1f}ms, Max CPU player time: {max_cpu_player_time:.1f}ms")
            # print(f"cpu player time list: {cpu_player_times}")
            logic_update_times.clear()
            cpu_player_times.clear()
        tick_counter += 1
        # Sleep until the next tick is due. Counting from the last due time keeps the rate although a sleep
        # always takes a little longer; ticks missed in a stall are not made up for.
        next_tick_time = max(next_tick_time + clock_tick, time.monotonic())
        await asyncio.sleep(next_tick_time - time.monotonic())


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)