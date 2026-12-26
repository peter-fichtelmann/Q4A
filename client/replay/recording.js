// The recording of a finished game: loads it from the server (game_replay.py has the format) and
// gives the game state at any moment, also between two ticks.

import { createStateDecoder, toGameState } from '../js_game-client/state_stream.js';
import { isHeld } from '../js_game-client/palette.js';

const JUMP_DISTANCE = 2.5; // m between two ticks; further is a teleport, not a run
const MAX_CACHED_FRAMES = 400;

/** Download the recording of a room. Throws an Error whose `code` is the server's error code. */
export async function loadRecording(roomId) {
  const response = await fetch(`/api/replays/${encodeURIComponent(roomId)}`);
  if (!response.ok) {
    const error = new Error(`No recording: ${response.status}`);
    try { error.code = (await response.json()).error; } catch (e) { /* no JSON: no code */ }
    throw error;
  }
  return createRecording(await response.arrayBuffer());
}

/**
 * Decode the frames, of which each only holds the changes to the one before. Returns a function
 * giving what is known in frame `index`, in the form that toGameState takes.
 */
function decodeFrames(bytes, frameCount) {
  const decoder = createStateDecoder();
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let entities = null; let rare = null; const times = new Float64Array(frameCount);
  let at = 0;
  for (let i = 0; i < frameCount; i++) {
    const length = view.getUint16(at, true);
    decoder.read(bytes.subarray(at + 2, at + 2 + length));
    at += 2 + length;
    const { known } = decoder;
    if (!entities) {
      entities = new Int16Array(frameCount * known.entities.length);
      rare = new Uint8Array(frameCount * known.rare.length);
    }
    entities.set(known.entities, i * known.entities.length);
    rare.set(known.rare, i * known.rare.length);
    times[i] = known.time;
  }
  const { players, balls, entities: { length: numbers }, rare: { length: rareNumbers } } = decoder.known;
  return (index) => ({
    players, balls, time: times[index], client: null,
    entities: entities.subarray(index * numbers, (index + 1) * numbers),
    rare: rare.subarray(index * rareNumbers, (index + 1) * rareNumbers),
  });
}

/**
 * header: see game_replay.py. State.playersOrder and State.ballsOrder have to be set from
 * header.initial before a state is asked for.
 */
function createRecording(buffer) {
  const headerLength = new DataView(buffer).getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, headerLength)));
  const { initial, frame_count: frameCount } = header;
  const lastFrame = frameCount - 1;
  const decoded = decodeFrames(new Uint8Array(buffer, 4 + headerLength), frameCount);
  const cache = new Map();

  /** The decoded tick `index`; shared, so not to be changed. */
  function frameAt(index) {
    let frame = cache.get(index);
    if (!frame) {
      frame = toGameState(decoded(index));
      if (cache.size >= MAX_CACHED_FRAMES) cache.clear();
      cache.set(index, frame);
    }
    return frame;
  }

  function near(a, b) {
    return Math.hypot(b.x - a.x, b.y - a.y) < JUMP_DISTANCE;
  }

  /**
   * Position in tick `index` of the entity that `pick` takes out of a frame. Positions are rounded to
   * up to 3 cm, which trembles in slow motion: that is averaged out, but not for free balls, whose
   * corners where they bounce would be cut.
   */
  function smoothPosition(pick, index) {
    const entity = pick(frameAt(index));
    const at = entity.position;
    if (index === 0 || index === lastFrame) return at;
    const before = pick(frameAt(index - 1)); const after = pick(frameAt(index + 1));
    if ('holder_id' in entity && !(isHeld(before) && isHeld(entity) && isHeld(after))) return at;
    const a = before.position; const b = after.position;
    if (!near(a, at) || !near(at, b)) return at;
    return { x: (a.x + 2 * at.x + b.x) / 4, y: (a.y + 2 * at.y + b.y) / 4 };
  }

  function positionBetween(pick, index, share) {
    const from = smoothPosition(pick, index);
    if (share > 0) {
      const to = smoothPosition(pick, index + 1);
      if (near(from, to)) return { x: from.x + (to.x - from.x) * share, y: from.y + (to.y - from.y) * share };
    }
    return { x: from.x, y: from.y };
  }

  /** The game state at `position` (in ticks, with fractions), in the shape of State.gameState. */
  function stateAt(position) {
    const index = Math.min(lastFrame, Math.max(0, Math.floor(position)));
    const share = index < lastFrame ? Math.max(0, position - index) : 0;
    const frame = frameAt(index);
    const gs = { ...initial.game_state, ...frame, players: {}, balls: {} };
    for (const kind of ['players', 'balls']) {
      for (const id in frame[kind]) {
        const pick = (f) => f[kind][id];
        gs[kind][id] = {
          ...initial.game_state[kind][id], ...frame[kind][id], position: positionBetween(pick, index, share),
        };
      }
    }
    if (initial.game_state.flag_runner) {
      gs.flag_runner = {
        ...initial.game_state.flag_runner, ...frame.flag_runner,
        position: positionBetween((f) => f.flag_runner, index, share),
      };
    }
    return gs;
  }

  return {
    header,
    lastFrame,
    /** Ticks per real second at the speed the game was played at. */
    framesPerSecond: initial.config.game_time_to_real_time_ratio / initial.tick_time_seconds,
    frameAt,
    stateAt,
    /** What the clock of the game showed in tick `index` (game seconds). */
    gameTimeAt: (index) => frameAt(Math.min(lastFrame, Math.max(0, Math.round(index)))).game_time,
  };
}
