// Decodes the binary states of a game. A receiver gets the whole state once and then only what
// changes from tick to tick; it works out the rest itself. The format is described at StateEncoder
// in state_broadcast.py, which has to stay in step with this file.

import { State } from './state.js';

const STREAM_VERSION = 10;
const POSITION_UNITS = 256;
const FIGURE_VELOCITY_UNITS = 64;
const BALL_VELOCITY_UNITS = 28;
const TIME_UNITS = 1000;
const TIMER_UNITS = 100;
const RARE_BYTES = 13;
const NUMBERS = 5; // per entity: x, y, vx, vy, flags

const FRAME_FULL = 1; const FRAME_RARE = 2; const FRAME_TIME = 4; const FRAME_CLIENT = 8;
const ENTITY_VELOCITY = 1; const ENTITY_CORRECTION = 2; const ENTITY_POSITION = 4; const ENTITY_FLAGS = 8;

const POSSESSION_TEAMS = [null, 'team_0', 'team_1'];

/**
 * Keeps up with one stream of frames. `known` is what it knows of the game, in the units of the
 * stream, or null before the first full frame:
 *   players, balls: how many; entities: Int16Array with x, y, vx, vy, flags of players, balls and
 *   flag runner; rare: Uint8Array of the values that seldom change; time: game time;
 *   client: [index of the steered player, ticks charged], null in a recording
 */
export function createStateDecoder() {
  let known = null;

  function readFull(view, bytes) {
    const version = view.getUint8(1);
    if (version !== STREAM_VERSION) throw new Error(`Unknown version of the binary state: ${version}`);
    const players = view.getUint8(2); const balls = view.getUint8(3);
    let at = 14;
    const next = {
      players, balls,
      figureFactor: view.getUint32(4, true), ballFactor: view.getUint32(8, true), tickTime: view.getUint16(12, true),
      entities: new Int16Array((players + balls + 1) * NUMBERS),
      rare: bytes.slice(at, at + RARE_BYTES),
      time: 0,
      client: known ? known.client : null,
    };
    at += RARE_BYTES;
    next.time = view.getUint32(at, true); at += 4;
    for (let i = 0; i < next.entities.length; i += NUMBERS) {
      next.entities[i] = view.getInt16(at, true);
      next.entities[i + 1] = view.getInt16(at + 2, true);
      next.entities[i + 2] = view.getInt8(at + 4);
      next.entities[i + 3] = view.getInt8(at + 5);
      next.entities[i + 4] = view.getUint8(at + 6);
      at += 7;
    }
    known = next;
    return at;
  }

  function readChanges(view, content) {
    let at = 1;
    const { rare, entities } = known;
    if (content & FRAME_RARE) {
      const changed = view.getUint16(at, true); at += 2;
      for (let i = 0; i < RARE_BYTES; i++) if (changed & (1 << i)) { rare[i] = view.getUint8(at); at += 1; }
    }
    const isLive = (rare[5] & 1) !== 0;
    if (content & FRAME_TIME) { known.time = view.getUint32(at, true); at += 4; } else if (isLive) known.time += known.tickTime;

    const count = known.players + known.balls + 1;
    const firstMask = at;
    at += Math.ceil(count / 2);
    for (let i = 0; i < count; i++) {
      const bits = (view.getUint8(firstMask + (i >> 1)) >> (i & 1 ? 4 : 0)) & 15;
      const e = i * NUMBERS;
      if (bits & ENTITY_VELOCITY) { entities[e + 2] = view.getInt8(at); entities[e + 3] = view.getInt8(at + 1); at += 2; }
      if (bits & ENTITY_POSITION) {
        entities[e] = view.getInt16(at, true); entities[e + 1] = view.getInt16(at + 2, true); at += 4;
      } else {
        if (isLive) {
          const factor = i >= known.players && i < count - 1 ? known.ballFactor : known.figureFactor;
          entities[e] += (entities[e + 2] * factor + 32768) >> 16;
          entities[e + 1] += (entities[e + 3] * factor + 32768) >> 16;
        }
        if (bits & ENTITY_CORRECTION) { entities[e] += view.getInt8(at); entities[e + 1] += view.getInt8(at + 1); at += 2; }
      }
      if (bits & ENTITY_FLAGS) { entities[e + 4] = view.getUint8(at); at += 1; }
    }
    return at;
  }

  return {
    get known() { return known; },
    /** Take in the next frame (Uint8Array). Returns false for changes to a state that was never received. */
    read(bytes) {
      const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      const content = view.getUint8(0);
      if (!(content & FRAME_FULL) && !known) return false;
      const at = content & FRAME_FULL ? readFull(view, bytes) : readChanges(view, content);
      if (content & FRAME_CLIENT) known.client = [view.getUint8(at), view.getUint8(at + 1)];
      return true;
    },
  };
}

const teamOf = (code) => (code === 1 ? 0 : code === 2 ? 1 : null);

/**
 * The game state of what a decoder knows (`known`, or a copy of its entities, rare and time), with
 * new objects. Players and balls get the ids of State.playersOrder / ballsOrder. A held ball only says
 * that it is held (holder_id true), not by whom.
 */
export function toGameState({ players: playerCount, balls: ballCount, entities, rare, time, client }) {
  const playerIds = State.playersOrder || []; const ballIds = State.ballsOrder || [];
  const position = (e) => ({ x: entities[e] / POSITION_UNITS, y: entities[e + 1] / POSITION_UNITS });
  const velocity = (e, units) => ({ x: entities[e + 2] / units, y: entities[e + 3] / units });

  const players = {};
  for (let i = 0; i < playerCount; i++) {
    const e = i * NUMBERS; const flags = entities[e + 4]; const id = playerIds[i] || `p_${i}`;
    players[id] = {
      id, position: position(e), velocity: velocity(e, FIGURE_VELOCITY_UNITS),
      is_knocked_out: !!(flags & 1), has_ball: !!(flags & 2), dodgeball_immunity: !!(flags & 4),
      is_claiming: !!(flags & 8), is_tackling: !!(flags & 16), is_tackled: !!(flags & 32),
    };
  }
  const balls = {};
  for (let i = 0; i < ballCount; i++) {
    const e = (playerCount + i) * NUMBERS; const flags = entities[e + 4]; const id = ballIds[i] || `b_${i}`;
    balls[id] = {
      id, position: position(e), velocity: velocity(e, BALL_VELOCITY_UNITS),
      holder_id: flags & 1 ? true : null, is_dead: flags & 2 ? true : null, is_in_turnover: !!(flags & 4),
      possession_team: POSSESSION_TEAMS[(flags >> 3) & 3],
    };
  }
  const runner = (playerCount + ballCount) * NUMBERS;
  const state = {
    players, balls, game_time: time / TIME_UNITS, score: [rare[0], rare[1]],
    delay_bin: rare[2], possession_code: rare[3],
    // is_one_armed: a handicap late in the game
    flag_runner: { position: position(runner), velocity: velocity(runner, FIGURE_VELOCITY_UNITS), is_one_armed: !!(rare[4] & 4) },
    flag_runner_on_pitch: !!(rare[4] & 1), seeker_on_pitch: !!(rare[4] & 2),
    is_game_live: !!(rare[5] & 1), is_game_over: !!(rare[5] & 2), is_overtime: !!(rare[5] & 4),
    flag_catched_team: teamOf(rare[6]),
    set_score: rare[7] === 255 ? null : rare[7],
    // null = no third dodgeball: drives the claim button; the ball is the target of the claim line
    third_dodgeball_team: teamOf(rare[8]),
    third_dodgeball_id: rare[9] === 255 ? null : (ballIds[rare[9]] || `b_${rare[9]}`),
    stalled_countdown: rare[10], // whole game seconds before the turnover, 0 = none
    flag_catch_continue_timer: (rare[11] | (rare[12] << 8)) / TIMER_UNITS,
  };
  if (client) [state.controlled_index, state.throw_charge_ticks] = client;
  return state;
}
