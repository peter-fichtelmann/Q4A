"""
Per-room logs in game_data/logs: the game state of every tick (*_state.jsonl.gz) and the decisions of the
computer players as text (*_computer_player.log).

RoomJsonlLogger writes them, RoomJsonlStateReader rebuilds GameState objects from a state log. The state
log is gzipped JSON lines (read it with `gzip -dc`); its first line is the room metadata. State records are
[tick, kind, game_state]: one full state, then dynamic attributes only, as sparse deltas with a keyframe
every 200 ticks. In between, [tick, 3, event] records hold what a replay needs beside the game state, see
RoomJsonlLogger.log_event. Entities are stored as lists of their attributes in order, and floats in half
precision (e.g. game_time in steps of 1 s from 1024 s on), written with as few digits as identify the value.

What the reader can work out itself is not in the records (metadata `log_version` 2):
- `volleyball` and `dodgeballs`, which are entries of `balls`
- the `previous_position` of players and balls in a delta, if it is their position in the last record (while
  the game is not live: their previous position there)
- records without any change after the game is over
Older logs are not gzipped, have no `log_version` and hold all of this. They can still be read.
"""
from __future__ import annotations

import gzip
import json
import logging
import struct
import zlib
from dataclasses import fields, is_dataclass
from collections import deque
from datetime import datetime
from enum import Enum
from operator import attrgetter
from pathlib import Path
from typing import Optional

from core.entities import Ball, BallType, DodgeBall, FlagRunner, Hoop, Player, PlayerRole, Vector2, VolleyBall
from core.game_state import GameState

from config import Config
from state_broadcast import live_extras

logger = logging.getLogger('quadball')

_STATE_RECORD_KIND_FULL = 0
_STATE_RECORD_KIND_KEYFRAME = 1
_STATE_RECORD_KIND_DELTA = 2
_STATE_RECORD_KIND_EVENT = 3
_DYNAMIC_KEYFRAME_INTERVAL_TICKS = 200
_SPARSE_LIST_KEY = '_'
_LOG_VERSION = 2
_GZIP_LEVEL = 6
_OMIT = object()

def _object_field_names(value) -> list[str]:
    """Ordered attribute names used to encode an object positionally.

    Dataclass fields come first, followed by any extra instance attributes assigned
    outside the dataclass machinery. VolleyBall, DodgeBall and FlagRunner all subclass
    a dataclass with a hand written __init__, so without the second part their own
    attributes would never reach the log.
    """
    if is_dataclass(value):
        field_names = [field.name for field in fields(value)]
        known_field_names = set(field_names)
        field_names.extend(
            key for key in vars(value)
            if key not in known_field_names and not key.startswith('_') and not callable(getattr(value, key, None))
        )
        return field_names
    return [key for key in vars(value).keys() if not key.startswith('_') and not callable(getattr(value, key))]


def _quantize_float16(value: float) -> float:
    """Round to IEEE-754 binary16 and return as Python float."""
    try:
        return float(struct.unpack('<e', struct.pack('<e', float(value)))[0])
    except Exception:
        return 0.0


def _quantize_int16(value: int) -> int:
    """Clamp to signed int16 range."""
    if value > 32767:
        return 32767
    if value < -32768:
        return -32768
    return int(value)


def _is_leaf_list(value) -> bool:
    """Whether `value` is a list without nested lists (a vector, an id list, ...); it is logged as a whole."""
    if not isinstance(value, list):
        return False
    return all(not isinstance(item, list) for item in value)


def _decode_vector2_payload(payload) -> Vector2:
    """Vector2 from [x, y], {'x', 'y'} or a Vector2 (copied); (0, 0) for anything else."""
    if isinstance(payload, Vector2):
        return payload.copy()
    if isinstance(payload, dict):
        return Vector2(float(payload.get('x', 0.0)), float(payload.get('y', 0.0)))
    if isinstance(payload, list) and len(payload) >= 2:
        return Vector2(float(payload[0]), float(payload[1]))
    return Vector2(0.0, 0.0)


def _decode_player_full_payload(payload) -> Player:
    """
    Player from its list in a full record (indices follow the dataclass field order).

    Fields missing in older logs get defaults. `is_holding_tackle` is not restored.
    """
    if isinstance(payload, Player):
        return payload.copy()

    if not isinstance(payload, list):
        raise ValueError('Invalid player payload')

    return Player(
        id=str(payload[0]),
        team=int(payload[1]),
        role=PlayerRole(payload[2]),
        position=_decode_vector2_payload(payload[3]),
        previous_position=_decode_vector2_payload(payload[4]),
        direction=_decode_vector2_payload(payload[5]),
        velocity=_decode_vector2_payload(payload[6]),
        radius=float(payload[7]),
        is_knocked_out=bool(payload[8]),
        has_ball=payload[9], # id of the held ball, or False/None
        max_speed=float(payload[10]),
        min_speed=float(payload[11]),
        acceleration=float(payload[12]),
        deacceleration_rate=float(payload[13]),
        min_dir=float(payload[14]),
        throw_velocity=float(payload[15]),
        catch_cooldown=float(payload[16]),
        dodgeball_immunity=bool(payload[17]),
        inbounding=payload[18],
        in_contact_player_ids=list(payload[19]) if isinstance(payload[19], list) else [],
        tackling_player_ids=list(payload[20]) if isinstance(payload[20], list) else [],
        is_receiving_turnover_ball=bool(payload[21]),
        flag_runner_interaction_time=float(payload[22]) if len(payload) > 22 and payload[22] is not None else 0.0,
        is_claiming=bool(payload[23]) if len(payload) > 23 else False,
        # older logs: an uncharged throw left at max speed
        min_throw_velocity=float(payload[25]) if len(payload) > 25 else float(payload[10]),
        is_tackled=bool(payload[26]) if len(payload) > 26 else False,
        facing=_decode_vector2_payload(payload[27]) if len(payload) > 27 else Vector2(0.0, 0.0),
    )


def _decode_flag_runner_full_payload(payload) -> FlagRunner:
    """Flag runner from its list in a full record. Its avoidance and catch attributes can be wrong (see the comment below)."""
    if isinstance(payload, FlagRunner):
        return payload.copy()

    if not isinstance(payload, list):
        raise ValueError('Invalid flag runner payload')

    # Indices 0-9 are the inherited Referee dataclass fields, then come the FlagRunner
    # attributes in the order its __init__ sets them. The serializer writes
    # random_direction_factor at index 10, which is not read here: in such logs the
    # five attributes below each get the value of the attribute before them.
    return FlagRunner(
        id=str(payload[0]),
        position=_decode_vector2_payload(payload[1]),
        direction=_decode_vector2_payload(payload[2]),
        velocity=_decode_vector2_payload(payload[3]),
        max_speed=float(payload[4]),
        min_speed=float(payload[5]),
        radius=float(payload[6]),
        acceleration=float(payload[7]),
        deacceleration_rate=float(payload[8]),
        min_dir=float(payload[9]),
        seeker_avoidance_factor=float(payload[10]) if len(payload) > 10 else 1.0,
        boundary_avoidance_factor=float(payload[11]) if len(payload) > 11 else 1.0,
        boundary_epsilon=float(payload[12]) if len(payload) > 12 else 1e-5,
        interaction_time_threshold=float(payload[13]) if len(payload) > 13 else 1.0,
        catch_probability=float(payload[14]) if len(payload) > 14 else 0.05,
    )


def _decode_ball_full_payload(payload) -> Ball:
    """
    VolleyBall or DodgeBall from its list in a full record: indices 0-11 are the Ball fields, the rest
    depends on the ball type. The volleyball's `drive` is not restored (it starts empty).
    """
    if isinstance(payload, Ball):
        return payload.copy()

    if not isinstance(payload, list):
        raise ValueError('Invalid ball payload')

    ball_type = BallType(payload[1]) if not isinstance(payload[1], BallType) else payload[1]
    base_kwargs = dict(
        id=str(payload[0]),
        radius=float(payload[2]),
        position=_decode_vector2_payload(payload[3]),
        previous_position=_decode_vector2_payload(payload[4]),
        velocity=_decode_vector2_payload(payload[5]),
        deacceleration_rate=float(payload[6]),
        possession_team=payload[7],
        holder_id=payload[8],
        previous_thrower_id=payload[9],
        reflect_velocity_loss=float(payload[10]),
        turnover_to_player=payload[11],
    )

    if ball_type == BallType.VOLLEYBALL:
        return VolleyBall(
            id=base_kwargs['id'],
            radius=base_kwargs['radius'],
            position=base_kwargs['position'],
            crossed_hoop=payload[12] if len(payload) > 12 else None,
            inbounder=payload[13] if len(payload) > 13 else None,
            is_dead=bool(payload[14]) if len(payload) > 14 else False,
            delay_of_game_timer=float(payload[15]) if len(payload) > 15 else 0.0,
            stalled_timer=float(payload[16]) if len(payload) > 16 and payload[16] is not None else 0.0,
            # infinity (never tackled) is null in older logs
            time_since_carrier_tackled=float(payload[17]) if len(payload) > 17 and payload[17] is not None else float('inf'),
            previous_position=base_kwargs['previous_position'],
            velocity=base_kwargs['velocity'],
            deacceleration_rate=base_kwargs['deacceleration_rate'],
            possession_team=base_kwargs['possession_team'],
            holder_id=base_kwargs['holder_id'],
            previous_thrower_id=base_kwargs['previous_thrower_id'],
            reflect_velocity_loss=base_kwargs['reflect_velocity_loss'],
            turnover_to_player=base_kwargs['turnover_to_player'],
        )

    if ball_type == BallType.DODGEBALL:
        return DodgeBall(
            id=base_kwargs['id'],
            radius=base_kwargs['radius'],
            position=base_kwargs['position'],
            beat_attempt_time=float(payload[12]) if len(payload) > 12 else 0.0,
            dead_velocity_threshold=float(payload[13]) if len(payload) > 13 else 0.0,
            previous_position=base_kwargs['previous_position'],
            velocity=base_kwargs['velocity'],
            deacceleration_rate=base_kwargs['deacceleration_rate'],
            possession_team=base_kwargs['possession_team'],
            holder_id=base_kwargs['holder_id'],
            previous_thrower_id=base_kwargs['previous_thrower_id'],
            reflect_velocity_loss=base_kwargs['reflect_velocity_loss'],
            turnover_to_player=base_kwargs['turnover_to_player'],
        )

    return Ball(ball_type=ball_type, **base_kwargs)


def _decode_hoop_full_payload(payload) -> Hoop:
    """Hoop from its list in a full record."""
    if isinstance(payload, Hoop):
        return payload.copy()

    if not isinstance(payload, list):
        raise ValueError('Invalid hoop payload')

    return Hoop(
        id=str(payload[0]),
        team=int(payload[1]),
        position=_decode_vector2_payload(payload[2]),
        radius=float(payload[3]),
        thickness=float(payload[4]),
    )


def _serialize_scalar(value):
    """JSON scalar for a state record: ints clamped to int16, floats rounded to half precision, enums as their value."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return _quantize_int16(value)
    if isinstance(value, float):
        return _quantize_float16(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return _serialize_scalar(value.value)
    return str(value)


def _serialize_value(value, dynamic_only: bool = False):
    """Positional encoding of every state record; the reader uses it too, to rebuild its snapshots."""
    if value is None or isinstance(value, (str, bool, int, float, datetime, Enum)):
        return _serialize_scalar(value)

    # For incremental game logs, prefer explicit dynamic serialization when available.
    if dynamic_only and hasattr(value, 'serialize_dynamic_attributes'):
        value = value.serialize_dynamic_attributes()

    if isinstance(value, dict):
        return [_serialize_value(item, dynamic_only=dynamic_only) for item in value.values()]
    if isinstance(value, (list, tuple, set, deque)):
        return [_serialize_value(item, dynamic_only=dynamic_only) for item in value]
    if is_dataclass(value) or hasattr(value, '__dict__'):
        return [_serialize_value(getattr(value, key, None), dynamic_only=dynamic_only) for key in _object_field_names(value)]
    return _serialize_scalar(value)


def _keyframe_template(snapshot, legacy: bool = False):
    """
    Values a keyframe leaves out, shaped like `snapshot` (the previous dynamic snapshot).

    Keyframes omit None scalars and all-default leaf lists (empty id lists, zero vectors, unset id pairs).
    `legacy` logs (header without 'dynamic_keyframe_omits') also omitted False and 0 scalars: those come
    back as False/0.0 for bool and float fields, but a nullable int (e.g. possession_team 0) reads as None.
    """
    if isinstance(snapshot, list):
        if _is_leaf_list(snapshot):
            if any(isinstance(item, str) for item in snapshot):
                return [] # id list
            if snapshot and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in snapshot):
                return [0.0 if isinstance(item, float) else 0 for item in snapshot]
            return [None] * len(snapshot)
        return [_keyframe_template(item, legacy) for item in snapshot]
    if legacy and isinstance(snapshot, bool):
        return False
    if legacy and isinstance(snapshot, float):
        return 0.0
    return None


def _apply_dynamic_value(current, payload):
    """
    Write a dynamic payload back into `current` and return the updated value.

    Mirrors _serialize_value(dynamic_only=True): objects follow the key order of their
    serialize_dynamic_attributes(), dicts their key order. Shorter payloads written before
    a key was appended leave the remaining attributes untouched.
    """
    if hasattr(current, 'serialize_dynamic_attributes'):
        if isinstance(payload, list):
            for key, item in zip(current.serialize_dynamic_attributes().keys(), payload):
                setattr(current, key, _apply_dynamic_value(getattr(current, key, None), item))
        return current
    if isinstance(current, Vector2):
        if isinstance(payload, list) and len(payload) >= 2:
            current.x = float(payload[0])
            current.y = float(payload[1])
        return current
    if isinstance(current, dict):
        if not isinstance(payload, list):
            return payload
        for index, key in enumerate(list(current.keys())):
            # a keyframe template cannot tell an unset id pair from an empty id list, so missing values are None
            current[key] = _apply_dynamic_value(current[key], payload[index] if index < len(payload) else None)
        return current
    if isinstance(current, list):
        if not isinstance(payload, list):
            return payload
        if current and all(hasattr(item, 'serialize_dynamic_attributes') for item in current):
            for item, item_payload in zip(current, payload):
                _apply_dynamic_value(item, item_payload)
            return current
        return list(payload)
    return payload


def _apply_sparse_snapshot(template, sparse):
    """
    Apply a sparse record to `template` and return the new snapshot.

    Only the lists along changed paths are copied; unchanged branches are shared with `template`,
    so snapshots must be treated as immutable. Any value that is not a sparse list replaces the
    old one, e.g. None replacing a former leaf list.
    """
    if sparse is _OMIT:
        return template

    if isinstance(sparse, dict) and _SPARSE_LIST_KEY in sparse:
        result = list(template) if isinstance(template, list) else []
        for index, item in sparse[_SPARSE_LIST_KEY]:
            index = int(index)
            while len(result) <= index: # the list grew (e.g. a player joined)
                result.append(None)
            result[index] = _apply_sparse_snapshot(result[index], item)
        return result

    return sparse


# Shortest texts of the half precision values written so far (at most 2**16).
_number_texts: dict[float, str] = {}


def _number_text(value: float) -> str:
    """JSON number with as few digits as still give the same half precision value, e.g. 0.2856 for 0.28564453125."""
    text = _number_texts.get(value)
    if text is None:
        text = json.dumps(value)
        for digits in range(1, 6):
            short = float(f'{value:.{digits}g}')
            if _quantize_float16(short) == value:
                text = json.dumps(int(short) if short.is_integer() else short)
                break
        _number_texts[value] = text
    return text


# The other way round: logged text -> half precision value.
_logged_numbers: dict[str, float] = {}


def _logged_number(text: str) -> float:
    """Half precision value of a logged number; exactly the one that was logged, also from a shortened text."""
    value = _logged_numbers.get(text)
    if value is None:
        value = _logged_numbers[text] = _quantize_float16(float(text))
    return value


# json.dumps with these options would build a new encoder for every value
_encode_json = json.JSONEncoder(ensure_ascii=False).encode


def _to_json(value) -> str:
    """Compact JSON of a serialized value (_serialize_value, _sparsify_snapshot): its floats are in half precision."""
    if isinstance(value, float):
        return _number_text(value)
    if isinstance(value, (list, tuple)):
        return f"[{','.join(map(_to_json, value))}]"
    if isinstance(value, dict):
        return f"{{{','.join(f'{_encode_json(key)}:{_to_json(item)}' for key, item in value.items())}}}"
    return _encode_json(value)


def _sparse_json(entries: list[str]) -> str:
    """Sparse list of the '[index,item]' texts in `entries`."""
    return f'{{"{_SPARSE_LIST_KEY}":[{",".join(entries)}]}}'


def _attribute_tuple_getter(names: list[str]):
    """Function returning the attributes `names` (dots allowed) of an object as a tuple, for any number of names."""
    if len(names) > 1:
        return attrgetter(*names)
    if names:
        get = attrgetter(names[0])
        return lambda entity: (get(entity),)
    return lambda entity: ()


class _EntityEncoder:
    """
    Fast delta records of the entities of one class.

    Reads the dynamic attributes straight from the entity instead of building nested lists, and rounds all
    its floats to half precision at once. Which attributes are vectors and floats is taken from `example`;
    everything else goes through _serialize_value.
    """

    def __init__(self, example):
        attributes = example.serialize_dynamic_attributes()
        self.keys = list(attributes)
        vectors = [(index, key) for index, key in enumerate(attributes) if isinstance(getattr(example, key), Vector2)]
        # position and previous_position first, delta() relies on it
        order = {'position': 0, 'previous_position': 1}
        vectors.sort(key=lambda item: order.get(item[1], 2))
        numbers = [(index, key) for index, key in enumerate(attributes) if isinstance(attributes[key], float)]
        used = {index for index, _ in vectors + numbers}
        others = [(index, key) for index, key in enumerate(attributes) if index not in used]
        self.has_previous_position = 'previous_position' in attributes
        # (index in the record, offset in the floats)
        self.vectors = [(index, 2 * i) for i, (index, _) in enumerate(vectors)]
        self.numbers = [(index, 2 * len(vectors) + i) for i, (index, _) in enumerate(numbers)]
        self.others = [index for index, _ in others]
        self._get_floats = _attribute_tuple_getter(
            [f'{key}.{axis}' for _, key in vectors for axis in ('x', 'y')] + [key for _, key in numbers])
        self._get_others = _attribute_tuple_getter([key for _, key in others])
        self._struct = struct.Struct(f'<{2 * len(vectors) + len(numbers)}e')

    def values(self, entity) -> tuple[tuple, tuple]:
        """(floats in half precision, other attributes) of an entity, independent of its later changes."""
        floats = self._get_floats(entity)
        try:
            floats = self._struct.unpack(self._struct.pack(*floats))
        except (struct.error, OverflowError, TypeError): # e.g. None, or too large for half precision
            floats = tuple(None if value is None else _quantize_float16(value) for value in floats)
        others = tuple([tuple(value) if type(value) is list else value for value in self._get_others(entity)])
        return floats, others

    def delta(self, before: tuple[tuple, tuple], now: tuple[tuple, tuple], is_live: bool) -> Optional[str]:
        """Sparse JSON of what the reader cannot derive from the last record; None if that is nothing."""
        floats_before, others_before = before
        floats, others = now
        entries = []
        if self.has_previous_position:
            expected = floats_before[0:2] if is_live else floats_before[2:4]
            if floats[2:4] != expected:
                entries.append(f'[{self.vectors[1][0]},[{_to_json(floats[2])},{_to_json(floats[3])}]]')
        if floats != floats_before:
            for index, at in self.vectors:
                if at == 2 and self.has_previous_position:
                    continue
                if floats[at] != floats_before[at] or floats[at + 1] != floats_before[at + 1]:
                    entries.append(f'[{index},[{_to_json(floats[at])},{_to_json(floats[at + 1])}]]')
            for index, at in self.numbers:
                if floats[at] != floats_before[at]:
                    entries.append(f'[{index},{_to_json(floats[at])}]')
        if others != others_before:
            for index, value, value_before in zip(self.others, others, others_before):
                if value != value_before:
                    entries.append(f'[{index},{_to_json(_serialize_value(value, dynamic_only=True))}]')
        return _sparse_json(entries) if entries else None


def _serialize_for_jsonl(obj, _seen: Optional[set[int]] = None):
    """
    Convert to JSON types recursively; floats are rounded to half precision, ints stay exact.

    Objects become dicts of their public attributes. `_seen` holds the ids of the containers being
    serialized: a reference back to one of them becomes None.
    """
    if _seen is None:
        _seen = set()

    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, int):
        return obj
    if isinstance(obj, float):
        return _quantize_float16(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Enum):
        return _serialize_for_jsonl(obj.value, _seen)

    obj_id = id(obj)
    if obj_id in _seen:
        return None

    if isinstance(obj, dict):
        _seen.add(obj_id)
        try:
            return {str(k): _serialize_for_jsonl(v, _seen) for k, v in obj.items()}
        finally:
            _seen.discard(obj_id)
    if isinstance(obj, (list, tuple, set, deque)):
        _seen.add(obj_id)
        try:
            return [_serialize_for_jsonl(v, _seen) for v in obj]
        finally:
            _seen.discard(obj_id)

    if hasattr(obj, '__dict__'):
        _seen.add(obj_id)
        try:
            data = {}
            for key, value in vars(obj).items():
                if callable(value) or key.startswith('_'):
                    continue
                data[str(key)] = _serialize_for_jsonl(value, _seen)
            return data
        finally:
            _seen.discard(obj_id)

    return str(obj)


class _RoomTickFilter(logging.Filter):
    """Stamps each record with the room's current game tick."""

    def __init__(self, room):
        super().__init__()
        self.room = room

    def filter(self, record: logging.LogRecord) -> bool:
        """Set `record.tick` for the formatter; no record is dropped."""
        record.tick = getattr(self.room, 'game_tick_count', None)
        return True


class RoomJsonlLogger:
    """Handles compact JSONL logging for a single room."""

    def __init__(self, room):
        """
        Prepare the log files of `room` in game_data/logs (relative to the working directory).

        They are created with their first record, so a room that never starts leaves none. With
        Config.JSONL_LOGGING_ENABLED off only the text log of the computer players is written.
        If opening them fails, logging is turned off for the room.
        """
        self.room_id = room.room_id
        self.enabled = bool(getattr(Config, 'JSONL_LOGGING_ENABLED', True))
        self.state_path: Optional[Path] = None
        self.state_file = None
        self._header_written = False
        # last events of _log_replay_events by type, to write them only when they change
        self._last_replay_events: dict[str, dict] = {}
        # state of the last record: entity order, values per entity, values of the game state itself
        self._entity_ids: Optional[tuple] = None
        self._entity_values: dict[tuple, tuple] = {}
        self._state_values: dict[str, object] = {}
        self._encoders: dict[type, _EntityEncoder] = {}
        self._last_dynamic_keyframe_tick = None
        # the room's computer player logs to this child of "computer_player"; its INFO records
        # (move starts and ends with status and reason, strategy choices, ...) go to the room's _computer_player.log
        self.computer_player_logger_name = f"computer_player.room_{room.room_id}"
        self.computer_player_log_handler = None

        try:
            created_stamp = room.created_at.strftime('%Y%m%dT%H%M%S')
            logs_dir = Path('game_data') / 'logs'
            logs_dir.mkdir(parents=True, exist_ok=True)
            base_name = f"room_{room.room_id}_{created_stamp}"

            self.state_path = logs_dir / f"{base_name}_state.jsonl.gz"

            handler = logging.FileHandler(logs_dir / f"{base_name}_computer_player.log", encoding='utf-8', delay=True)
            handler.setLevel(logging.INFO)
            handler.addFilter(_RoomTickFilter(room))
            # tick as in the state.jsonl records (the computer player moves after the tick's logic update)
            handler.setFormatter(logging.Formatter('tick=%(tick)s %(levelname)s %(message)s'))
            logging.getLogger(self.computer_player_logger_name).addHandler(handler)
            self.computer_player_log_handler = handler

        except Exception:
            logger.exception('Failed to initialize JSONL room logger for room=%s', room.room_id)
            self.enabled = False
            self.close()

        if not self.enabled:
            return

    @staticmethod
    def _is_default_scalar(value) -> bool:
        """Whether `value` is None, False or 0."""
        if value is None or value is False:
            return True
        if isinstance(value, (int, float)):
            return value == 0
        return False

    def _is_default_leaf_list(self, value: list) -> bool:
        """Whether a leaf list is empty or only holds None, False and 0."""
        if len(value) == 0:
            return True
        return all(self._is_default_scalar(item) for item in value)

    def _sparsify_snapshot(self, value):
        """
        Sparse form of a whole snapshot for a keyframe: nested lists become {'_': [[index, item], ...]}.

        None and all-default leaf lists are left out; _OMIT is returned if nothing remains. The reader
        fills them in again with _keyframe_template.
        """
        if isinstance(value, list):
            if _is_leaf_list(value):
                return _OMIT if self._is_default_leaf_list(value) else value
            entries = []
            for index, item in enumerate(value):
                sparse_item = self._sparsify_snapshot(item)
                if sparse_item is not _OMIT:
                    entries.append([index, sparse_item])
            return {_SPARSE_LIST_KEY: entries} if entries else _OMIT

        # only None: a left out False or 0 could not be told apart from None (e.g. possession_team 0) when reading
        return _OMIT if value is None else value

    def _ensure_header_written(self, room) -> None:
        """
        Open the state log and write the room metadata as its first line, once.

        Done with the first record, when all players are in the game state: the metadata names the
        attributes of the lists in the records (the reader takes the GameState field order from it).
        """
        if self._header_written or not self.enabled:
            return
        try:
            self.state_file = gzip.open(self.state_path, 'ab', compresslevel=_GZIP_LEVEL)
        except OSError:
            logger.exception('Failed to open the state log of room=%s', self.room_id)
            self.enabled = False
            self.close()
            return

        gs = room.game_state
        metadata = {
            'event': 'room_metadata',
            'log_version': _LOG_VERSION,
            'room_id': room.room_id,
            'created_at': room.created_at,
            'creator_id': room.creator_id,
            'creator_name': room.creator_name,
            'passkey': room.passkey,
            'max_players': room.max_players,
            'cpu_player_class': getattr(room.computer_player_class, '__name__', str(room.computer_player_class)),
            'config': {
                'fps': Config.FPS,
                'game_time_to_real_time_ratio': Config.GAME_TIME_TO_REAL_TIME_RATIO,
                'pitch_length': Config.PITCH_LENGTH,
                'pitch_width': Config.PITCH_WIDTH,
            },
            'state_record_keys': ['tick', 'kind', 'game_state'],
            'state_record_kind_map': {
                'full': _STATE_RECORD_KIND_FULL,
                'dynamic_keyframe': _STATE_RECORD_KIND_KEYFRAME,
                'dynamic_delta': _STATE_RECORD_KIND_DELTA,
                'event': _STATE_RECORD_KIND_EVENT,
            },
            'dynamic_keyframe_interval_ticks': _DYNAMIC_KEYFRAME_INTERVAL_TICKS,
            'dynamic_sparse_list_key': _SPARSE_LIST_KEY,
            'dynamic_keyframe_omits': 'null', # older logs also omitted false and 0
            'game_state_types': {'core.game_state.GameState': {'fields': _object_field_names(gs)}},
            # attributes of the lists in keyframes and deltas
            'dynamic_keys': {
                'game_state': list(gs.serialize_dynamic_attributes()),
                **{type(entity).__name__: list(entity.serialize_dynamic_attributes()) for _, _, entity in self._entities(gs)},
            },
        }
        self._write_line(json.dumps(_serialize_for_jsonl(metadata), separators=(',', ':'), ensure_ascii=False))
        self._header_written = True

    def _write_line(self, text: str) -> None:
        """Write one line of JSON (buffered). Errors are logged, not raised."""
        if not self.enabled or self.state_file is None:
            return
        try:
            self.state_file.write(f'{text}\n'.encode('utf-8'))
        except Exception:
            logger.exception('Failed to write to the state log of room=%s', self.room_id)

    def log_event(self, room, event: dict) -> None:
        """
        Append an event of the current tick; it comes before the state record of that tick.

        `event` has a `type`: the referee calls as sent to the clients (penalty_turnover, reset,
        inbounding), and `names` and `extras` of _log_replay_events.
        """
        if not self.enabled:
            return
        self._ensure_header_written(room)
        payload = _serialize_for_jsonl([room.game_tick_count, _STATE_RECORD_KIND_EVENT, event])
        self._write_line(json.dumps(payload, separators=(',', ':'), ensure_ascii=False))

    def _log_replay_events(self, room) -> None:
        """
        Log what the clients are shown beside the game state, whenever it changes: `names` (names of
        teams and humans, looks of the players; for the statistics the lobby slots of the players at the
        start and the ids of the users steering them) and `extras` (tackles, stalled volleyball countdown).
        """
        tackling_ids, tackled_ids, stalled_countdown = live_extras(room.game_state, room.game_logic)
        for event in (
            {
                'type': 'names', 'team_names': list(room.team_names), 'human_names': room.human_names(), 'looks': room.looks,
                'slots': room.slot_by_entity,
                'users': {entity_id: user_id for user_id, entity_id in room.controlled_player_by_player.items()},
            },
            {'type': 'extras', 'tackling': sorted(tackling_ids), 'tackled': sorted(tackled_ids), 'stalled_countdown': stalled_countdown},
        ):
            if self._last_replay_events.get(event['type']) != event:
                self._last_replay_events[event['type']] = event
                self.log_event(room, event)

    def flush(self) -> None:
        """Bring the state log on disk up to date, for reading it while the room still exists."""
        if self.state_file is not None:
            self.state_file.flush() # with a sync flush of the compressor, so that all lines so far can be read

    @staticmethod
    def _entities(gs: GameState) -> list[tuple[str, str, object]]:
        """(GameState attribute, id, entity) of everything with dynamic attributes of its own, each entity once."""
        entities = [('players', player_id, player) for player_id, player in gs.players.items()]
        entities += [('balls', ball_id, ball) for ball_id, ball in gs.balls.items()]
        if gs.flag_runner is not None:
            entities.append(('flag_runner', gs.flag_runner.id, gs.flag_runner))
        return entities

    def _encoder(self, entity) -> _EntityEncoder:
        encoder = self._encoders.get(type(entity))
        if encoder is None:
            encoder = self._encoders[type(entity)] = _EntityEncoder(entity)
        return encoder

    @staticmethod
    def _own_values(attributes: dict) -> dict:
        """Serialized dynamic attributes of the game state itself, without the entities (see _entities)."""
        return {
            key: _serialize_value(value, dynamic_only=True) for key, value in attributes.items()
            if key not in ('players', 'balls', 'volleyball', 'dodgeballs', 'flag_runner')
        }

    @staticmethod
    def _full_record(gs: GameState) -> str:
        """JSON of all attributes of the game state; the distances are left out, the reader skips them."""
        return _to_json([
            None if name.startswith('squared_distances_') else _serialize_value(getattr(gs, name, None))
            for name in _object_field_names(gs)
        ])

    def _keyframe_record(self, attributes: dict) -> str:
        """JSON of all dynamic attributes, without the defaults and the second copies of the balls."""
        sparse = self._sparsify_snapshot([
            None if key in ('volleyball', 'dodgeballs') else _serialize_value(value, dynamic_only=True)
            for key, value in attributes.items()
        ])
        return _to_json({_SPARSE_LIST_KEY: []} if sparse is _OMIT else sparse)

    def _delta_entries(self, gs: GameState, attributes: dict, entities: list, entity_values: dict, state_values: dict) -> list[str]:
        """The '[index,item]' texts of the changes since the last record, in the order of the attributes."""
        changes: dict[str, list[str]] = {'players': [], 'balls': [], 'flag_runner': []}
        positions = {'players': 0, 'balls': 0}
        for kind, entity_id, entity in entities:
            key = (kind, entity_id)
            delta = self._encoder(entity).delta(self._entity_values[key], entity_values[key], gs.is_game_live)
            if kind == 'flag_runner':
                if delta is not None:
                    changes[kind].append(delta)
                continue
            if delta is not None:
                changes[kind].append(f'[{positions[kind]},{delta}]')
            positions[kind] += 1

        entries = []
        for index, key in enumerate(attributes):
            if key in state_values:
                if state_values[key] != self._state_values[key]:
                    entries.append(f'[{index},{_to_json(state_values[key])}]')
            elif changes.get(key):
                item = changes[key][0] if key == 'flag_runner' else _sparse_json(changes[key])
                entries.append(f'[{index},{item}]')
        return entries

    def log_game_state_snapshot(self, room) -> None:
        """
        Append the state record of the current tick; the game loop calls it once per tick.

        The first record is the full state, later ones hold the dynamic attributes: a delta to the
        last record, or a keyframe every _DYNAMIC_KEYFRAME_INTERVAL_TICKS ticks. A new full state is
        written if players or balls were added or removed. After the game is over, ticks without a
        change are not logged.
        """
        if not self.enabled:
            return
        self._ensure_header_written(room)
        self._log_replay_events(room)
        gs = room.game_state
        tick = int(room.game_tick_count)
        attributes = gs.serialize_dynamic_attributes()
        entities = self._entities(gs)
        entity_ids = tuple([(kind, entity_id) for kind, entity_id, _ in entities])
        entity_values = {(kind, entity_id): self._encoder(entity).values(entity) for kind, entity_id, entity in entities}
        state_values = self._own_values(attributes)

        is_keyframe = False
        if entity_ids != self._entity_ids:
            kind, record = _STATE_RECORD_KIND_FULL, self._full_record(gs)
            self._last_dynamic_keyframe_tick = tick
        else:
            entries = self._delta_entries(gs, attributes, entities, entity_values, state_values)
            if not entries and gs.is_game_over:
                return
            # Prefer stable interval boundaries (e.g. 200, 400, 600, ...) and
            # fall back to elapsed-distance emission if boundaries are skipped.
            is_keyframe = tick != self._last_dynamic_keyframe_tick and (
                tick % _DYNAMIC_KEYFRAME_INTERVAL_TICKS == 0
                or tick - self._last_dynamic_keyframe_tick >= _DYNAMIC_KEYFRAME_INTERVAL_TICKS
            )
            if is_keyframe:
                kind, record = _STATE_RECORD_KIND_KEYFRAME, self._keyframe_record(attributes)
                self._last_dynamic_keyframe_tick = tick
            else:
                kind, record = _STATE_RECORD_KIND_DELTA, _sparse_json(entries)

        self._entity_ids, self._entity_values, self._state_values = entity_ids, entity_values, state_values
        self._write_line(f'[{tick},{kind},{record}]')
        if is_keyframe:
            self.flush() # what a crash can lose

    def close(self) -> None:
        """Flush and close the log files and detach the computer player log handler; can be called twice."""
        if self.state_file is not None:
            try:
                self.state_file.close()
            except Exception:
                pass
            self.state_file = None
        if self.computer_player_log_handler is not None:
            logging.getLogger(self.computer_player_logger_name).removeHandler(self.computer_player_log_handler)
            self.computer_player_log_handler.close()
            self.computer_player_log_handler = None

    @classmethod
    def load_game_state_at_tick(cls, state_file_path, tick: int) -> Optional[GameState]:
        """Shortcut for RoomJsonlStateReader(state_file_path).get_game_state_at_tick(tick)."""
        return RoomJsonlStateReader(state_file_path).get_game_state_at_tick(tick)


class RoomJsonlStateReader:
    """Read a state log (*_state.jsonl.gz, or *_state.jsonl of older games) and reconstruct GameState snapshots."""

    def __init__(self, state_file_path):
        self.state_file_path = Path(state_file_path)
        self.metadata: Optional[dict] = None
        # (tick, event) of the event records passed so far, see RoomJsonlLogger.log_event
        self.events: list[tuple[int, dict]] = []

    def _iter_lines(self):
        """The lines of the log. A gzipped one may be cut off, by a crash or because the game is still running."""
        if self.state_file_path.suffix != '.gz':
            with self.state_file_path.open('r', encoding='utf-8') as handle:
                yield from handle
            return
        rest = b''
        with self.state_file_path.open('rb') as handle:
            decompressor = zlib.decompressobj(wbits=31)
            while chunk := handle.read(1 << 16):
                *lines, rest = (rest + decompressor.decompress(chunk)).split(b'\n')
                for line in lines:
                    yield line.decode('utf-8')

    def _iter_records(self):
        """Yield (tick, kind, payload) of the state records; the room metadata goes to self.metadata."""
        for line in self._iter_lines():
            stripped_line = line.strip()
            if not stripped_line:
                continue
            record = json.loads(stripped_line, parse_float=_logged_number)
            if isinstance(record, dict) and record.get('event') == 'room_metadata':
                self.metadata = record
                continue
            if not isinstance(record, list) or len(record) < 3:
                continue
            yield int(record[0]), int(record[1]), record[2]

    @staticmethod
    def _complete_snapshot(state: GameState, before: Optional[list], delta: Optional[dict], snapshot: list) -> list:
        """
        `snapshot` with what the logger leaves out since log version 2 (see the module docstring).

        `before` is the snapshot of the last record and `delta` the record of this one, both None for a
        keyframe, which has the previous positions.
        """
        attributes = state.serialize_dynamic_attributes()
        index_of = {key: index for index, key in enumerate(attributes)}
        snapshot = list(snapshot)
        if delta is not None:
            is_live = snapshot[index_of['is_game_live']]
            changes = dict(delta[_SPARSE_LIST_KEY])
            for kind in ('players', 'balls'):
                kind_index = index_of[kind]
                changed = dict(changes[kind_index][_SPARSE_LIST_KEY]) if kind_index in changes else {}
                rows = list(snapshot[kind_index])
                for row, entity in enumerate(attributes[kind].values()):
                    keys = list(entity.serialize_dynamic_attributes())
                    position, previous = keys.index('position'), keys.index('previous_position')
                    if row in changed and any(index == previous for index, _ in changed[row][_SPARSE_LIST_KEY]):
                        continue
                    rows[row] = list(rows[row])
                    rows[row][previous] = before[kind_index][row][position if is_live else previous]
                snapshot[kind_index] = rows
        balls = snapshot[index_of['balls']]
        ball_index = {ball_id: index for index, ball_id in enumerate(state.balls)}
        snapshot[index_of['volleyball']] = balls[ball_index[state.volleyball.id]] if state.volleyball is not None else None
        snapshot[index_of['dodgeballs']] = [balls[ball_index[ball.id]] for ball in state.dodgeballs]
        return snapshot

    def _game_state_field_names(self) -> list[str]:
        """GameState field order of the full record: the one in the header, else the current dataclass."""
        try:
            return list(self.metadata['game_state_types']['core.game_state.GameState']['fields'])
        except (TypeError, KeyError):
            return [field.name for field in fields(GameState)]

    def _decode_game_state_full_payload(self, payload) -> GameState:
        """
        GameState from a full record.

        The keepers, the volleyball and the dodgeballs are linked to the same objects as in `players`
        and `balls`. The distance caches stay empty. Fields without their own branch are set as logged,
        so the dicts keyed by player id (throw_blocked_until, throw_charges, tackle_immune_until) come
        back as lists of their values.
        """
        state = GameState()
        if not isinstance(payload, list):
            return state

        field_names = self._game_state_field_names()
        for index, field_name in enumerate(field_names):
            if index >= len(payload):
                break
            value = payload[index]

            if field_name == 'players':
                state.players = {}
                if isinstance(value, list):
                    for player_payload in value:
                        try:
                            player = _decode_player_full_payload(player_payload)
                        except Exception:
                            continue
                        state.players[player.id] = player
                continue

            if field_name == 'keeper_team_0':
                try:
                    state.keeper_team_0 = _decode_player_full_payload(value) if value is not None else None
                except Exception:
                    state.keeper_team_0 = None
                continue

            if field_name == 'keeper_team_1':
                try:
                    state.keeper_team_1 = _decode_player_full_payload(value) if value is not None else None
                except Exception:
                    state.keeper_team_1 = None
                continue

            if field_name == 'balls':
                state.balls = {}
                if isinstance(value, list):
                    for ball_payload in value:
                        try:
                            ball = _decode_ball_full_payload(ball_payload)
                        except Exception:
                            continue
                        state.balls[ball.id] = ball
                continue

            if field_name == 'volleyball':
                try:
                    state.volleyball = _decode_ball_full_payload(value) if value is not None else None
                except Exception:
                    state.volleyball = None
                continue

            if field_name == 'dodgeballs':
                state.dodgeballs = []
                if isinstance(value, list):
                    for dodgeball_payload in value:
                        dodgeball = _decode_ball_full_payload(dodgeball_payload)
                        if isinstance(dodgeball, DodgeBall):
                            state.dodgeballs.append(dodgeball)
                continue

            if field_name == 'flag_runner':
                try:
                    state.flag_runner = _decode_flag_runner_full_payload(value) if value is not None else None
                except Exception:
                    state.flag_runner = None
                continue

            if field_name == 'hoops':
                state.hoops = {}
                if isinstance(value, list):
                    for hoop_payload in value:
                        hoop = _decode_hoop_full_payload(hoop_payload)
                        state.hoops[hoop.id] = hoop
                continue

            if field_name == 'delay_of_game_warnings':
                if isinstance(value, list):
                    state.delay_of_game_warnings = {
                        0: value[0] if len(value) > 0 else 0,
                        1: value[1] if len(value) > 1 else 0,
                    }
                continue

            if field_name == 'potential_third_dodgeball_interference_kwargs':
                if isinstance(value, list):
                    state.potential_third_dodgeball_interference_kwargs = {
                        'player_id': value[0] if len(value) > 0 else None,
                        'dodgeball_id': value[1] if len(value) > 1 else None,
                    }
                continue

            if field_name.startswith('squared_distances_'):
                continue

            setattr(state, field_name, value)

        if state.keeper_team_0 is not None:
            state.keeper_team_0 = state.players.get(state.keeper_team_0.id, state.keeper_team_0)
        if state.keeper_team_1 is not None:
            state.keeper_team_1 = state.players.get(state.keeper_team_1.id, state.keeper_team_1)
        if state.volleyball is not None and state.volleyball.id in state.balls:
            state.volleyball = state.balls[state.volleyball.id]
        if state.dodgeballs:
            normalized_dodgeballs = []
            for dodgeball in state.dodgeballs:
                normalized_dodgeballs.append(state.balls.get(dodgeball.id, dodgeball))
            state.dodgeballs = normalized_dodgeballs

        return state

    def _replay(self, start_tick: int = 0):
        """
        Yield (tick, state, dynamic_snapshot) per record, starting at the latest keyframe at or before
        `start_tick`. `state` is the decoded full record and is not updated here: apply the snapshot with
        _apply_dynamic_value(state, dynamic_snapshot) when a state is needed.
        """
        replay_start_tick = None
        for record_tick, record_kind, _ in self._iter_records():
            if record_tick > start_tick:
                break
            if record_kind == _STATE_RECORD_KIND_KEYFRAME:
                replay_start_tick = record_tick

        self.events = []
        state: Optional[GameState] = None
        snapshot = None
        for record_tick, record_kind, payload in self._iter_records():
            if record_kind == _STATE_RECORD_KIND_EVENT:
                self.events.append((record_tick, payload))
                continue
            is_slim = (self.metadata or {}).get('log_version', 1) >= 2
            if record_kind == _STATE_RECORD_KIND_FULL:
                state = self._decode_game_state_full_payload(payload)
                snapshot = _serialize_value(state, dynamic_only=True)
            elif state is None or (replay_start_tick is not None and record_tick < replay_start_tick):
                continue
            elif record_kind == _STATE_RECORD_KIND_KEYFRAME:
                legacy = (self.metadata or {}).get('dynamic_keyframe_omits') != 'null'
                snapshot = _apply_sparse_snapshot(_keyframe_template(snapshot, legacy), payload)
                if is_slim:
                    snapshot = self._complete_snapshot(state, None, None, snapshot)
            elif record_kind == _STATE_RECORD_KIND_DELTA:
                before = snapshot
                snapshot = _apply_sparse_snapshot(before, payload)
                if is_slim:
                    snapshot = self._complete_snapshot(state, before, payload, snapshot)
            else:
                continue
            yield record_tick, state, snapshot

    def get_game_state_at_tick(self, tick: int) -> Optional[GameState]:
        """State of the latest record at or before `tick`, or None."""
        if tick < 0 or not self.state_file_path.exists():
            return None

        state = None
        snapshot = None
        try:
            for record_tick, record_state, record_snapshot in self._replay(tick):
                if record_tick > tick:
                    break
                state, snapshot = record_state, record_snapshot
            if state is not None:
                _apply_dynamic_value(state, snapshot)
        except Exception:
            logger.exception('Failed to read JSONL state log from %s', self.state_file_path)
            return None
        return state

    def iter_game_states(self, start_tick: int = 0, end_tick: Optional[int] = None, every: int = 1):
        """
        Yield (tick, state) for the records from `start_tick` to `end_tick` (inclusive), keeping every
        `every`-th tick. A single GameState is updated in place, so copy whatever must outlive a step.
        """
        for record_tick, state, snapshot in self._replay(start_tick):
            if end_tick is not None and record_tick > end_tick:
                break
            if record_tick < start_tick or (record_tick - start_tick) % every:
                continue
            yield record_tick, _apply_dynamic_value(state, snapshot)
