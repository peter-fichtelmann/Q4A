// Slow motion picture of a flag catch or goal: a recorded stretch of play, drawn in 3D from the
// height and distance of the broadcast camera, zoomed in on the seeker who caught and the flag
// runner, or on the volleyball and the hoop it goes through.
//
// It has a scene of its own on its own canvas, so it also works on top of the top-down view and
// leaves the live broadcast picture alone. match_replay.js records the play, runs the clock and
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
// In m; the pair is seeker and flag runner, or ball and hoop.
const FRAMING = {
  catch: {
    lookHeight: 0.95,           // above the grass
    tight: 1.35,                // half the picture's height with the two in contact ...
    wide: 5,                    // ... and at most while they are still apart
    marginSide: 1.3,            // kept free beside the two
    marginAbove: 1.15,          // kept free above and below
  },
  goal: { lookHeight: 1.35, tight: 2.1, wide: 6, marginSide: 2, marginAbove: 1.9 },
};
const HOOP_REACH = 14;          // m from the ball toward the hoop that are shown at most: a far shot stays large
const CAMERA_RATE = 5;          // 1/s of play, how quickly the camera follows and zooms
const VIEW_SECONDS = 0.4;       // s before the catch that decide on the side it is seen from
const GOAL_VIEW_SECONDS = 0.8;  // the same before a goal
// Degrees the camera may stand away from the exact side view for a free sight, and what that
// costs; 180 is the opposite sideline. Somebody right in front of the two costs about 1.5.
const TURN_OPTIONS = [[0, 0], [20, 0.2], [-20, 0.2], [40, 0.4], [-40, 0.4], [180, 0.5], [160, 0.7], [-160, 0.7]];
// The same for a goal, as turns away from the near sideline. From exactly there the ring is seen
// edge on, so the camera always stands at an angle to it.
const GOAL_TURNS = [[45, 0], [-45, 0], [30, 0.2], [-30, 0.2], [60, 0.2], [-60, 0.2],
  [135, 0.5], [-135, 0.5], [150, 0.7], [-150, 0.7]];
const GOAL_FRONT_COST = 0.1;    // rather from where the ball comes out of the ring, toward the camera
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
 * How much the players in front of a target hide it from a camera at `yaw`, on average over the
 * ticks from..last: about 1 for somebody right before it all the time. `targetAt(i)`: {x, y};
 * `depth`: m before the target at which a player no longer hides it.
 */
function hiddenShare(players, yaw, from, last, targetAt, depth, skipId = null) {
  const sin = Math.sin(yaw); const cos = Math.cos(yaw);
  let hidden = 0;
  for (const id in players) {
    if (id === skipId) continue;
    for (let i = from; i <= last; i++) {
      const target = targetAt(i);
      const ox = players[id].x[i] - target.x;
      const oy = players[id].y[i] - target.y;
      const toward = ox * sin + oy * cos; // m toward the camera; from above it looks over those further off
      const beside = Math.abs(ox * cos - oy * sin);
      if (toward > 0) hidden += Math.max(0, 1 - toward / depth) * Math.max(0, 1 - beside / 1.1);
    }
  }
  return hidden / (last - from + 1);
}

/** The turn with the least cost; `costOf(turn, turnCost)` for each [turn, turnCost] of `turns`. */
function cheapestTurn(turns, costOf) {
  let best = 0; let bestCost = Infinity;
  for (const [turn, turnCost] of turns) {
    const cost = costOf(turn, turnCost);
    if (cost < bestCost) { bestCost = cost; best = turn; }
  }
  return best;
}

/**
 * Where to stand to see the catch: the turn of the camera (rad, as State.view.yaw) that shows
 * the two from the side, so that neither hides the hand and the flag, with nobody in front of
 * them if possible. From the near sideline's half, like the live camera, unless they are hidden there.
 */
function chooseCatchYaw(tracks, seekerId, count) {
  const seeker = tracks.players[seekerId]; const runner = tracks.runner;
  const last = runner.x.length - 1;
  const from = Math.max(0, last - count);
  let dx = 0; let dy = 0;
  for (let i = from; i <= last; i++) { dx += runner.x[i] - seeker.x[i]; dy += runner.y[i] - seeker.y[i]; }
  // Square to the line between them; of the two sides the one toward the near sideline.
  const side = dx < 0 ? Math.atan2(dy, -dx) : Math.atan2(-dy, dx);
  const middle = (i) => ({ x: (seeker.x[i] + runner.x[i]) / 2, y: (seeker.y[i] + runner.y[i]) / 2 });
  return side + DEG * cheapestTurn(TURN_OPTIONS, (turn, turnCost) => (
    turnCost + 2 * hiddenShare(tracks.players, side + turn * DEG, from, last, middle, 2.5, seekerId)));
}

/** The same for a goal: at an angle to the ring, with nobody in front of the ball if possible. */
function chooseGoalYaw(tracks, ballId, hoop, count) {
  const ball = tracks.balls[ballId];
  const last = ball.x.length - 1;
  const from = Math.max(0, last - count);
  const out = Math.sign(ball.x[last] - hoop.x); // the side of the ring the ball comes out of
  const ballAt = (i) => ({ x: ball.x[i], y: ball.y[i] });
  return DEG * cheapestTurn(GOAL_TURNS, (turn, turnCost) => (
    turnCost + (Math.sin(turn * DEG) * out > 0 ? 0 : GOAL_FRONT_COST)
      + 2 * hiddenShare(tracks.players, turn * DEG, from, last, ballAt, 1.8)));
}

/**
 * Set up the replay on `canvas`. `clip`: { kind, frames, tickSeconds, hoops } and seekerId for the
 * kind 'catch', ballId and hoopId for 'goal'. frames are the states { players, balls, flag_runner }
 * of consecutive server ticks, tickSeconds the real time between them, and the last one is the
 * catch or goal. `leadIn` (s) at the start of the clip only
 * brings the figures into their running poses and is not shown.
 * Throws when the browser has no WebGL.
 */
export function createReplay(canvas, clip, leadIn) {
  const { frames, tickSeconds, seekerId, ballId } = clip;
  const isGoal = clip.kind === 'goal'; // in overtime, without seekers and flag runner
  const framing = FRAMING[clip.kind];
  const hoop = isGoal ? clip.hoops[clip.hoopId].position : null;
  const duration = (frames.length - 1) * tickSeconds;
  const timeRatio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;

  const tracks = { players: {}, balls: {} };
  for (const kind of ['players', 'balls']) {
    for (const id in frames[0][kind]) tracks[kind][id] = createTrack(frames.map((f) => f[kind][id]));
  }
  if (!isGoal) tracks.runner = createTrack(frames.map((f) => f.flag_runner));

  const base = createScene(canvas);
  const hoops = createHoops();
  const players = createPlayers();
  const balls = createBalls();
  base.scene.add(hoops.group, balls.group, players.group);
  const camera = new THREE.PerspectiveCamera(5, 16 / 9, 1, 600);
  const holders = new Map();
  const colors = getColors();
  const elevation = defaultElevation();
  const yaw = isGoal
    ? chooseGoalYaw(tracks, ballId, hoop, Math.round(GOAL_VIEW_SECONDS / tickSeconds))
    : chooseCatchYaw(tracks, seekerId, Math.round(VIEW_SECONDS / tickSeconds));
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
    const gs = { players: {}, balls: {}, hoops: clip.hoops, seeker_on_pitch: !isGoal, flag_runner_on_pitch: !isGoal };
    for (const id in tracks.players) gs.players[id] = moved(frames[i].players[id], tracks.players[id]);
    for (const id in tracks.balls) gs.balls[id] = moved(frames[i].balls[id], tracks.balls[id]);
    if (!isGoal) gs.flag_runner = moved(frames[i].flag_runner, tracks.runner);
    return gs;
  }

  /** The two positions the picture is about. */
  function pairIn(gs) {
    if (!isGoal) return [gs.players[seekerId].position, gs.flag_runner.position];
    const ball = gs.balls[ballId].position;
    const dx = hoop.x - ball.x; const dy = hoop.y - ball.y;
    const share = Math.min(1, HOOP_REACH / Math.max(0.01, Math.hypot(dx, dy)));
    return [ball, { x: ball.x + dx * share, y: ball.y + dy * share }];
  }

  function moveCamera([a, b], dt, first) {
    const aspect = width / Math.max(1, height);
    const dx = a.x - b.x; const dy = a.y - b.y;
    const wanted = Math.min(framing.wide, Math.max(
      framing.tight,
      Math.abs(dx * sin + dy * cos) / 2 * Math.sin(elevation) + framing.marginAbove,
      (Math.abs(dx * cos - dy * sin) / 2 + framing.marginSide) / aspect,
    ));
    const blend = first ? 1 : 1 - Math.exp(-CAMERA_RATE * dt);
    lookX += ((a.x + b.x) / 2 - lookX) * blend;
    lookY += ((a.y + b.y) / 2 - lookY) * blend;
    halfHeight += (wanted - halfHeight) * blend;
    const back = CAMERA_DISTANCE * Math.cos(elevation);
    camera.position.set(lookX + back * sin, framing.lookHeight + CAMERA_DISTANCE * Math.sin(elevation), lookY + back * cos);
    camera.lookAt(lookX, framing.lookHeight, lookY);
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
    const pair = pairIn(gs);
    const [a, b] = pair;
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
      scaleOf: players.scaleOf,
      ballHeight: balls.heightOf,
      chargeFraction: 0,
      grab: isGoal ? null : { playerId: seekerId, inSeconds: duration - t, side: armSide },
    };
    hoops.update(gs);
    balls.update(gs, frame);
    players.update(gs, frame);
    moveCamera(pair, dt, first);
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
