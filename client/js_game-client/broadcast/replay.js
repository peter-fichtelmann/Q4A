// Slow motion picture of a flag catch: a recorded stretch of play, drawn in 3D from the height
// and distance of the broadcast camera, zoomed in on the seeker who caught and the flag runner.
//
// It has a scene of its own on its own canvas, so it also works on top of the top-down view and
// leaves the live broadcast picture alone. catch_replay.js records the play, runs the clock and
// loads this module (and three.js with it) on demand.

import * as THREE from './three.js';
import { Config } from '../config.js';
import { getColors, isHeld } from '../palette.js';
import { createScene } from './scene.js';
import { createHoops } from './hoops.js';
import { createPlayers } from './players.js';
import { createBalls } from './balls.js';
import { resolveHolders } from './index.js';
import { defaultElevation } from './camera.js';

// --- Tuning -------------------------------------------------------------------------------
const CAMERA_DISTANCE = 42;     // m from the pair, about as far as the live camera is: a zoom, not a close-up
const LOOK_HEIGHT = 0.95;       // m above the grass
const TIGHT_HALF_HEIGHT = 1.35; // m, half the picture's height with the two in contact ...
const WIDE_HALF_HEIGHT = 5;     // m, ... and at most while they are still apart
const MARGIN_SIDE = 1.3;        // m kept free beside the two
const MARGIN_ABOVE = 1.15;      // m kept free above and below
const CAMERA_RATE = 5;          // 1/s of play, how quickly the camera follows and zooms
const VIEW_SECONDS = 0.4;       // s before the catch that decide on the side it is seen from
// Degrees the camera may stand away from the exact side view for a free sight, and what that
// costs; 180 is the opposite sideline. Somebody right in front of the two costs about 1.5.
const TURN_OPTIONS = [[0, 0], [20, 0.2], [-20, 0.2], [40, 0.4], [-40, 0.4], [180, 0.5], [160, 0.7], [-160, 0.7]];
const LEAD_IN_STEP = 1 / 30;    // s, steps of the part that is played unseen
const JUMP_DISTANCE = 2.5;      // m between two ticks; further is a teleport, not a run
// ------------------------------------------------------------------------------------------

const DEG = Math.PI / 180;

/** Positions of one entity over the recorded ticks; `held[i]`: it is a ball in somebody's hands. */
function createTrack(entities) {
  const xs = entities.map((e) => Number(e.position.x) || 0);
  const ys = entities.map((e) => Number(e.position.y) || 0);
  const held = entities.map((e) => isHeld(e));
  const isBall = entities[0].ball_type !== undefined;
  const near = (i, j) => Math.hypot(xs[j] - xs[i], ys[j] - ys[i]) < JUMP_DISTANCE;
  // The network rounds positions to up to 3 cm, which trembles in a slow close-up. Free balls
  // keep their exact path: averaging would cut the corners where they bounce.
  const smooth = (v) => v.map((value, i) => {
    if (i === 0 || i === v.length - 1 || !near(i - 1, i) || !near(i, i + 1)) return value;
    if (isBall && !(held[i - 1] && held[i] && held[i + 1])) return value;
    return (v[i - 1] + 2 * value + v[i + 1]) / 4;
  });
  return { x: smooth(xs), y: smooth(ys), held, isBall, near };
}

/** Value and slope (per tick) between ticks i and i + 1 of a curve through all values. */
function curve(v, i, u) {
  const b = v[i]; const c = v[i + 1];
  const m0 = (c - (i > 0 ? v[i - 1] : b)) / (i > 0 ? 2 : 1);
  const m1 = ((i + 2 < v.length ? v[i + 2] : c) - b) / (i + 2 < v.length ? 2 : 1);
  const d = c - b;
  const p = 3 * d - 2 * m0 - m1; const q = m0 + m1 - 2 * d;
  return [b + u * (m0 + u * (p + u * q)), m0 + u * (2 * p + u * 3 * q)];
}

function samplePosition(track, i, u) {
  const { x, y } = track;
  if (i >= x.length - 1) {
    const last = x.length - 1;
    return { x: x[last], y: y[last], dx: 0, dy: 0 };
  }
  if (!track.near(i, i + 1)) return { x: x[i], y: y[i], dx: 0, dy: 0 };
  if (track.isBall && !(track.held[i] && track.held[i + 1])) {
    const dx = x[i + 1] - x[i]; const dy = y[i + 1] - y[i];
    return { x: x[i] + dx * u, y: y[i] + dy * u, dx, dy };
  }
  const [px, dx] = curve(x, i, u);
  const [py, dy] = curve(y, i, u);
  return { x: px, y: py, dx, dy };
}

/**
 * Where to stand to see the catch: the turn of the camera (rad, as State.view.yaw) that shows
 * the two from the side, so that neither hides the hand and the flag, with nobody in front of
 * them if possible. From the near sideline's half, like the live camera, unless they are hidden there.
 */
function chooseYaw(tracks, seekerId, count) {
  const seeker = tracks.players[seekerId]; const runner = tracks.runner;
  const last = runner.x.length - 1;
  const from = Math.max(0, last - count);
  let dx = 0; let dy = 0;
  for (let i = from; i <= last; i++) { dx += runner.x[i] - seeker.x[i]; dy += runner.y[i] - seeker.y[i]; }
  // Square to the line between them; of the two sides the one toward the near sideline.
  const side = dx < 0 ? Math.atan2(dy, -dx) : Math.atan2(-dy, dx);
  let best = 0; let bestCost = Infinity;
  for (const [turn, turnCost] of TURN_OPTIONS) {
    const yaw = side + turn * DEG;
    const sin = Math.sin(yaw); const cos = Math.cos(yaw);
    let hidden = 0;
    for (const id in tracks.players) {
      if (id === seekerId) continue;
      const other = tracks.players[id];
      for (let i = from; i <= last; i++) {
        const ox = other.x[i] - (seeker.x[i] + runner.x[i]) / 2;
        const oy = other.y[i] - (seeker.y[i] + runner.y[i]) / 2;
        const toward = ox * sin + oy * cos; // m toward the camera; from above it looks over those further off
        const beside = Math.abs(ox * cos - oy * sin);
        if (toward > 0) hidden += Math.max(0, 1 - toward / 2.5) * Math.max(0, 1 - beside / 1.1);
      }
    }
    const cost = turnCost + 2 * hidden / (last - from + 1);
    if (cost < bestCost) { bestCost = cost; best = yaw; }
  }
  return best;
}

/**
 * Set up the replay on `canvas`. `clip`: { frames, tickSeconds, seekerId, hoops }, where frames
 * are the states { players, balls, flag_runner } of consecutive server ticks, tickSeconds the real
 * time between them, and the last one is the catch. `leadIn` (s) at the start of the clip only
 * brings the figures into their running poses and is not shown.
 * Throws when the browser has no WebGL.
 */
export function createReplay(canvas, clip, leadIn) {
  const { frames, tickSeconds, seekerId } = clip;
  const duration = (frames.length - 1) * tickSeconds;
  const timeRatio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;

  const tracks = { players: {}, balls: {} };
  for (const kind of ['players', 'balls']) {
    for (const id in frames[0][kind]) tracks[kind][id] = createTrack(frames.map((f) => f[kind][id]));
  }
  tracks.runner = createTrack(frames.map((f) => f.flag_runner));

  const base = createScene(canvas);
  const hoops = createHoops();
  const players = createPlayers();
  const balls = createBalls();
  base.scene.add(hoops.group, balls.group, players.group);
  const camera = new THREE.PerspectiveCamera(5, 16 / 9, 1, 600);
  const holders = new Map();
  const colors = getColors();
  const elevation = defaultElevation();
  const yaw = chooseYaw(tracks, seekerId, Math.round(VIEW_SECONDS / tickSeconds));
  const sin = Math.sin(yaw); const cos = Math.cos(yaw);
  let width = 0; let height = 0;
  let time = null;          // s into the clip, as posed last
  let lookX = 0; let lookY = 0; let halfHeight = 0;

  /** The game state `t` seconds into the clip, in the shape the scene modules draw. */
  function stateAt(t) {
    const ticks = Math.min(t / tickSeconds, frames.length - 1);
    const i = Math.floor(ticks);
    const u = ticks - i;
    const perGameSecond = 1 / (tickSeconds * timeRatio);
    function moved(entity, track) {
      const at = samplePosition(track, i, u);
      const velocity = { x: at.dx * perGameSecond, y: at.dy * perGameSecond };
      return { ...entity, position: { x: at.x, y: at.y }, velocity, drawn_velocity: velocity };
    }
    const gs = { players: {}, balls: {}, hoops: clip.hoops, seeker_on_pitch: true, flag_runner_on_pitch: true };
    for (const id in tracks.players) gs.players[id] = moved(frames[i].players[id], tracks.players[id]);
    for (const id in tracks.balls) gs.balls[id] = moved(frames[i].balls[id], tracks.balls[id]);
    gs.flag_runner = moved(frames[i].flag_runner, tracks.runner);
    return gs;
  }

  function moveCamera(gs, dt, first) {
    const a = gs.players[seekerId].position;
    const b = gs.flag_runner.position;
    const aspect = width / Math.max(1, height);
    const dx = a.x - b.x; const dy = a.y - b.y;
    const wanted = Math.min(WIDE_HALF_HEIGHT, Math.max(
      TIGHT_HALF_HEIGHT,
      Math.abs(dx * sin + dy * cos) / 2 * Math.sin(elevation) + MARGIN_ABOVE,
      (Math.abs(dx * cos - dy * sin) / 2 + MARGIN_SIDE) / aspect,
    ));
    const blend = first ? 1 : 1 - Math.exp(-CAMERA_RATE * dt);
    lookX += ((a.x + b.x) / 2 - lookX) * blend;
    lookY += ((a.y + b.y) / 2 - lookY) * blend;
    halfHeight += (wanted - halfHeight) * blend;
    const back = CAMERA_DISTANCE * Math.cos(elevation);
    camera.position.set(lookX + back * sin, LOOK_HEIGHT + CAMERA_DISTANCE * Math.sin(elevation), lookY + back * cos);
    camera.lookAt(lookX, LOOK_HEIGHT, lookY);
    camera.fov = 2 * Math.atan(halfHeight / CAMERA_DISTANCE) / DEG;
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
  }

  /** Bring figures, balls and camera to `t` seconds into the clip. */
  function pose(t) {
    const first = time === null;
    const dt = first ? 0 : Math.max(0, t - time);
    time = t;
    const gs = stateAt(t);
    resolveHolders(gs, holders);
    const a = gs.players[seekerId].position; const b = gs.flag_runner.position;
    // Round the runner on the side the camera sees.
    const armSide = (b.y - a.y) * sin - (b.x - a.x) * cos > 0 ? 1 : -1;
    const frame = {
      dt,
      nowMs: performance.now(),
      colors,
      localPlayerId: null, // no selection ring: this is a TV picture
      timeRatio,
      holders,
      hoops: hoops.list,
      held: balls.held,
      ballHeight: balls.heightOf,
      chargeFraction: 0,
      grab: { playerId: seekerId, inSeconds: duration - t, side: armSide },
    };
    hoops.update(gs);
    balls.update(gs, frame);
    players.update(gs, frame);
    moveCamera(gs, dt, first);
  }

  function fitCanvas() {
    const w = canvas.clientWidth; const h = canvas.clientHeight;
    if (!w || !h || (w === width && h === height)) return;
    width = w; height = h;
    base.resize(w, h);
  }

  const start = Math.max(0, Math.min(leadIn, duration));
  fitCanvas();
  for (let t = 0; t < start; t += LEAD_IN_STEP) pose(t);

  return {
    /** Seconds of play that are shown. */
    seconds: duration - start,
    /** Draw the picture `t` seconds after the start of the shown part; `realDt`: s since the last one. */
    draw(t, realDt) {
      fitCanvas();
      pose(Math.min(duration, start + t));
      base.draw(camera, realDt);
    },
    /** Frees the graphics memory. The figures' shared geometries stay usable for the live view. */
    dispose() {
      base.renderer.dispose();
      base.renderer.forceContextLoss();
    },
  };
}
