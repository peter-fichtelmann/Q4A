// Hides network and tick jitter in the broadcast view.
//
// The server sends 20 states per second, not perfectly evenly, and the renderer predicts
// ahead from the last one. When the next state arrives the prediction was a little wrong
// (somebody turned, was tackled, or the packet was late), and drawing the corrected position
// right away shows as a small jump, 20 times a second. A bird's eye circle hides that, a
// running figure under a moving camera does not. Two things are done about it:
//
// 1. An even playback clock. How far to predict ahead does not follow the arrival of each
//    packet but a clock that runs smoothly and only slowly leans toward the arrivals.
// 2. Corrections are blended in. The remaining error between what was on screen and the new
//    prediction is kept as an offset that fades out within a few frames. Players and the flag
//    runner fade it like a spring, so their speed never jumps either; balls fade it faster.
//
// Only the picture changes: the server state in State.gameState stays as received, and the
// average delay on screen is no larger than before.

import { State } from '../state.js';

// --- Tuning -------------------------------------------------------------------------------
const PLAYER_STIFFNESS = 15;      // 1/s; higher follows corrections faster, lower is smoother
const BALL_RATE = 18;             // 1/s
const PLAYER_SNAP_DISTANCE = 2.5; // m; larger corrections are teleports (kick-off, tutorial scenes)
const BALL_SNAP_DISTANCE = 3.5;   // m
const CLOCK_GAIN = 0.1;           // share of the clock error corrected per received state
const CLOCK_RESET_SECONDS = 0.3;  // larger clock errors (background tab, long stall) are corrected at once
const INTERVAL_GAIN = 0.05;       // how fast the measured time between states is learned
// Real seconds predicted ahead: exact up to the first value, then leveling off by the second,
// so entities coast to a halt when no state comes in.
const PREDICT_FULL = 0.1;
const PREDICT_EXTRA = 0.15;
// ------------------------------------------------------------------------------------------

function positionOf(entity) {
  return entity.position || entity.pos || entity;
}

function softAge(age) {
  return age <= PREDICT_FULL ? age : PREDICT_FULL + PREDICT_EXTRA * (1 - Math.exp(-(age - PREDICT_FULL) / PREDICT_EXTRA));
}

export function createSmoother() {
  const tracks = new Map(); // 'p:' / 'b:' + id, or 'runner' -> track
  let seq = null;           // number of the state on screen
  let age = 0;              // s of play the picture is ahead of that state
  let interval = 0;         // s between states, as measured
  let arrivalMs = 0;        // when that state arrived; 0 = unknown
  let frameId = 0;

  /**
   * Moves the clock on by one frame; `tick` is the real time (s) between two states. Returns
   * oldAge: age of the previous state, for its predictions; changed: a state came in since the
   * last frame; restarted: there is nothing on screen to blend from (first frame).
   */
  function advanceClock(nowMs, dt, tick) {
    const net = State.network;
    if (!interval) interval = tick;
    age += dt * tick / interval;
    const oldAge = age;
    const received = seq === null ? 0 : net.updateSeq - seq;
    const restarted = seq === null || received < 0;
    if (restarted || received > 0) {
      if (received > 0) {
        age -= received * tick;
        if (arrivalMs) {
          const measured = (net.lastUpdateAtMs - arrivalMs) / 1000 / received;
          interval += (Math.max(0.5 * tick, Math.min(2 * tick, measured)) - interval) * INTERVAL_GAIN;
        }
      }
      const error = Math.max(0, nowMs - net.lastUpdateAtMs) / 1000 * tick / interval - age;
      // even then figures glide to the new place, unless it is as far as a teleport
      age += error * (restarted || Math.abs(error) > CLOCK_RESET_SECONDS ? 1 : CLOCK_GAIN);
      seq = net.updateSeq;
      arrivalMs = net.lastUpdateAtMs;
    }
    if (State.paused) arrivalMs = 0; // the break is no measure of the time between states
    return { oldAge, changed: restarted || received > 0, restarted };
  }

  function trackOf(key) {
    let t = tracks.get(key);
    if (!t) {
      t = {
        seen: 0, fresh: true,
        x: 0, y: 0, vx: 0, vy: 0, live: true, // the state it is predicted from
        ox: 0, oy: 0, ux: 0, uy: 0,           // offset still on screen (m) and its speed (m/s)
        beforeX: 0, beforeY: 0,               // offset before this frame's correction
        holder: undefined,
      };
      tracks.set(key, t);
    }
    t.seen = frameId;
    return t;
  }

  function adopt(t, pos, vel, live) {
    t.x = Number(pos.x) || 0; t.y = Number(pos.y) || 0;
    t.vx = vel ? Number(vel.x) || 0 : 0; t.vy = vel ? Number(vel.y) || 0 : 0;
    t.live = live;
  }

  /**
   * Replace the positions in `gs` (the render copy, not predicted ahead yet) by the ones to
   * draw. Moving figures also get `drawn_velocity` (m per game second), the speed they are
   * seen moving at. `holders`: ball id -> player id; held balls stay with their holder.
   */
  function apply(gs, nowMs, dt, ratio, holders) {
    frameId++;
    const tick = (Number(State.network.tickSeconds) || 0.05 * ratio) / ratio;
    const clock = advanceClock(nowMs, dt, tick);
    // Nothing moves while the match is held on a flag catch.
    const live = gs.is_game_live !== false;
    const ahead = softAge(age) * ratio;
    const aheadOld = softAge(clock.oldAge) * ratio;

    function body(key, entity) {
      const pos = positionOf(entity);
      const t = trackOf(key);
      t.beforeX = t.ox; t.beforeY = t.oy;
      if (t.fresh || clock.restarted) {
        adopt(t, pos, entity.velocity, live);
        t.ox = t.oy = t.ux = t.uy = 0;
        t.fresh = false;
      } else if (clock.changed) {
        const a = t.live ? aheadOld : 0;
        const wasX = t.x + t.vx * a; const wasY = t.y + t.vy * a;
        const wasVx = t.live ? t.vx : 0; const wasVy = t.live ? t.vy : 0;
        adopt(t, pos, entity.velocity, live);
        const b = live ? ahead : 0;
        t.ox += wasX - (t.x + t.vx * b); t.oy += wasY - (t.y + t.vy * b);
        t.ux += (wasVx - (live ? t.vx : 0)) * ratio; t.uy += (wasVy - (live ? t.vy : 0)) * ratio;
        if (Math.hypot(t.ox, t.oy) > PLAYER_SNAP_DISTANCE) t.ox = t.oy = t.ux = t.uy = 0;
      }
      // critically damped spring back to the prediction
      const w = PLAYER_STIFFNESS;
      const decay = Math.exp(-w * dt);
      const cx = t.ux + w * t.ox; const cy = t.uy + w * t.oy;
      t.ox = (t.ox + cx * dt) * decay; t.oy = (t.oy + cy * dt) * decay;
      t.ux = (t.ux - w * cx * dt) * decay; t.uy = (t.uy - w * cy * dt) * decay;
      const c = live ? ahead : 0;
      pos.x = t.x + t.vx * c + t.ox; pos.y = t.y + t.vy * c + t.oy;
      entity.drawn_velocity = { x: (live ? t.vx : 0) + t.ux / ratio, y: (live ? t.vy : 0) + t.uy / ratio };
    }

    function ball(id, entity) {
      const pos = positionOf(entity);
      const t = trackOf('b:' + id);
      const holderId = holders.get(entity.id !== undefined ? entity.id : id);
      const holder = holderId === undefined ? undefined : tracks.get('p:' + holderId);
      if (t.fresh || clock.restarted) {
        adopt(t, pos, entity.velocity, live);
        t.ox = t.oy = 0;
        t.fresh = false;
      } else if (clock.changed) {
        const a = t.live ? aheadOld : 0;
        const wasX = t.x + t.vx * a + t.ox + (t.holder ? t.holder.beforeX : 0);
        const wasY = t.y + t.vy * a + t.oy + (t.holder ? t.holder.beforeY : 0);
        adopt(t, pos, entity.velocity, live);
        const b = live ? ahead : 0;
        t.ox = wasX - (t.x + t.vx * b) - (holder ? holder.ox : 0);
        t.oy = wasY - (t.y + t.vy * b) - (holder ? holder.oy : 0);
        if (Math.hypot(t.ox, t.oy) > BALL_SNAP_DISTANCE) t.ox = t.oy = 0;
      }
      t.holder = holder;
      const decay = Math.exp(-BALL_RATE * dt);
      t.ox *= decay; t.oy *= decay;
      const c = live ? ahead : 0;
      pos.x = t.x + t.vx * c + t.ox + (holder ? holder.ox : 0);
      pos.y = t.y + t.vy * c + t.oy + (holder ? holder.oy : 0);
    }

    for (const id in gs.players) body('p:' + id, gs.players[id]);
    if (gs.flag_runner) body('runner', gs.flag_runner);
    for (const id in gs.balls) ball(id, gs.balls[id]); // after the players they are held by

    for (const [key, t] of tracks) if (t.seen !== frameId) tracks.delete(key);
  }

  return { apply };
}
