// The broadcast view: the same 2D game state as the top-down view, drawn in 3D from a
// sideline camera. Purely a picture: the game has no height, so heights, limbs and ball
// arcs here are invented for looks and nothing in the game depends on them.
//
// World metres (x, y) map to three.js (x, height, y).
// Loaded on demand by view.js, so three.js is only downloaded when this view is used.

import { Config } from '../config.js';
import { State } from '../state.js';
import { getColors, isHeld } from '../palette.js';
import { createScene } from './scene.js';
import { createHoops } from './hoops.js';
import { createPlayers } from './players.js';
import { createBalls } from './balls.js';
import { createGroundMarks } from './ground_marks.js';
import { createCameraRig } from './camera.js';

let world = null;

/** Pitch <-> canvas pixels through the camera; null until init(). */
export let projection = null;

/** Throws when the browser has no WebGL. */
export function init(canvas) {
  if (world) return;
  const base = createScene(canvas);
  const hoops = createHoops();
  const players = createPlayers();
  const balls = createBalls();
  const groundMarks = createGroundMarks();
  base.scene.add(hoops.group, groundMarks.group, balls.group, players.group);
  const rig = createCameraRig();
  projection = rig.projection;
  world = { base, hoops, players, balls, groundMarks, rig, width: 0, height: 0, lastMs: null, holders: new Map() };
}

function positionOf(entity) {
  return entity.position || entity.pos || entity;
}

/**
 * Which player holds which ball. Full states name the holder, binary state updates only
 * flag the ball as held (holder_id === true): then it is the nearest player with a ball.
 */
function resolveHolders(gs, holders) {
  holders.clear();
  if (!gs.balls || !gs.players) return;
  for (const ball of Object.values(gs.balls)) {
    if (!isHeld(ball)) continue;
    if (ball.holder_id !== true && gs.players[ball.holder_id]) { holders.set(ball.id, ball.holder_id); continue; }
    const bp = positionOf(ball);
    let best = null; let bestDistance = 2; // m; further away than this is not "holding"
    for (const player of Object.values(gs.players)) {
      if (!player.has_ball) continue;
      const pp = positionOf(player);
      const distance = Math.hypot(pp.x - bp.x, pp.y - bp.y);
      if (distance < bestDistance) { bestDistance = distance; best = player.id; }
    }
    if (best !== null) holders.set(ball.id, best);
  }
}

/** Height (m) at which a ball is drawn right now: the HUD puts the ball's labels there. */
export function ballHeight(ballId) {
  return world ? world.balls.heightOf(ballId) : 0;
}

export function render(gs) {
  if (!world) return;
  const { base, hoops, players, balls, groundMarks, rig, holders } = world;

  // Follow the size view.js / viewport.js gave the canvases.
  if (world.width !== Config.CANVAS_WIDTH || world.height !== Config.CANVAS_HEIGHT) {
    world.width = Config.CANVAS_WIDTH;
    world.height = Config.CANVAS_HEIGHT;
    base.resize(world.width, world.height);
  }

  const nowMs = performance.now();
  // Animations stand still while the game is paused, and a tab coming back from the
  // background must not replay the time it was away in one step.
  const dt = (world.lastMs === null || State.paused) ? 0 : Math.min(0.1, Math.max(0, (nowMs - world.lastMs) / 1000));
  world.lastMs = nowMs;

  resolveHolders(gs, holders);
  const charge = State.throwCharge;
  const frame = {
    dt,
    nowMs,
    colors: getColors(),
    localPlayerId: State.localPlayerId,
    // velocity (m per game second) * timeRatio = m per real second
    timeRatio: Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1,
    holders,
    hoops: hoops.list,
    held: balls.held,
    chargeFraction: charge.fullTicks ? Math.min(1, charge.ticks / charge.fullTicks) : 0,
  };

  hoops.update(gs);
  balls.update(gs, frame);      // fills balls.held, which the players' arms reach for
  players.update(gs, frame);
  groundMarks.update(gs, frame);
  rig.update(gs, dt, world.width / Math.max(1, world.height));
  base.renderer.render(base.scene, rig.camera);
}
