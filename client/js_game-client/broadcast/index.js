// The 3D views: the same 2D game state as the top-down view, drawn in 3D from a sideline
// camera (broadcast view) or through the eyes of a player (player view). Purely a picture: the game has no height, so heights, limbs and ball
// arcs here are invented for looks and nothing in the game depends on them.
//
// World metres (x, y) map to three.js (x, height, y).
// Loaded on demand by view.js, so three.js is only downloaded when one of these views is used.

import { Config } from '../config.js';
import { State } from '../state.js';
import { getColors, isHeld } from '../palette.js';
import { createScene } from './scene.js';
import { createHoops } from './hoops.js';
import { createPlayers, SHIELD_ICON_TOP } from './players.js';
import { createBalls } from './balls.js';
import { createGroundMarks } from './ground_marks.js';
import { createCameraRig, defaultElevation } from './camera.js';
import { createPlayerCamera } from './player_camera.js';
import { followedPlayerId } from '../followed_player.js';
import { createSmoother } from './smoothing.js';

export { defaultElevation };

const START_CALLS = { sticks_down: 1, ready_call: 2 }; // startup phase -> frame.startCall
const LEAD_IN_SECONDS = 0.05; // s of play between two states of State.playback.leadIn: one tick
const NAME_HEIGHT = 2.0; // m above the grass at which a name floats: over the head

let world = null;

/** Pitch <-> canvas pixels through the camera in use; null until init(). */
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
  const playerCamera = createPlayerCamera();
  projection = rig.projection;
  world = { base, hoops, players, balls, groundMarks, rig, playerCamera, smoother: createSmoother(), width: 0, height: 0, lastMs: null, holders: new Map() };
}

/** Look through the camera of this view: 'broadcast' or 'player'. */
export function useCamera(mode) {
  projection = (mode === 'player' ? world.playerCamera : world.rig).projection;
}

function positionOf(entity) {
  return entity.position || entity.pos || entity;
}

/**
 * Which player holds which ball. Full states name the holder, binary state updates only
 * flag the ball as held (holder_id === true): then it is the nearest player with a ball.
 */
export function resolveHolders(gs, holders) {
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

/** Where a hoop stands and how high its ring is: {x, y, radius, centerHeight} in m, or null. */
export function hoopShape(hoopId) {
  return (world && world.hoops.list.find((hoop) => String(hoop.id) === String(hoopId))) || null;
}

/** Height (m) of a player's name: over the head, or over the shield icon there. */
export function nameHeight(player) {
  return player.dodgeball_immunity ? SHIELD_ICON_TOP + 0.05 : NAME_HEIGHT;
}

/** Height (m) at which a ball is drawn right now: the HUD puts the ball's labels there. */
export function ballHeight(ballId) {
  return world ? world.balls.heightOf(ballId) : 0;
}

/** Bring figures, balls and marks to the state `gs`, `dt` seconds of play after the last one. */
function pose(gs, nowMs, dt, viewerId, { restart = false, smooth = null } = {}) {
  const { hoops, players, balls, groundMarks, holders } = world;
  // velocity (m per game second) * timeRatio = m per real second
  const timeRatio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;
  resolveHolders(gs, holders);
  if (smooth) smooth(timeRatio);
  const charge = State.throwCharge;
  const frame = {
    dt,
    nowMs,
    restart, // nothing to go on from: the play jumped here
    reversed: !!(State.playback && State.playback.reversed),
    colors: getColors(),
    localPlayerId: State.localPlayerId,
    viewerId, // the camera is in this player's head
    liningUp: State.startup !== null, // the players stand at the starting sideline
    startCall: (State.startup && START_CALLS[State.startup.phase]) || 0, // the figures kneel, get set
    timeRatio,
    holders,
    hoops: hoops.list,
    held: balls.held,
    ballHeight: balls.heightOf,
    chargeFraction: charge.fullTicks ? Math.min(1, charge.ticks / charge.fullTicks) : 0,
  };

  hoops.update(gs);
  balls.update(gs, frame);      // fills balls.held, which the players' arms reach for
  players.update(gs, frame);
  groundMarks.update(gs, frame);
}

/**
 * Draw one frame. `gs` is a copy of the server state at its last update; the positions in it
 * are replaced by the smoothed ones that are drawn, so the HUD on top uses the same.
 * In the replay room (State.playback) they are exact already, and the play has a speed of its own.
 */
export function render(gs, nowMs = performance.now()) {
  if (!world) return;
  const { base, players, rig, playerCamera, smoother, holders } = world;
  const viewerId = State.view.mode === 'player' ? followedPlayerId() : null;

  // Follow the size view.js / viewport.js gave the canvases.
  const resized = world.width !== Config.CANVAS_WIDTH || world.height !== Config.CANVAS_HEIGHT;
  if (resized) {
    world.width = Config.CANVAS_WIDTH;
    world.height = Config.CANVAS_HEIGHT;
    base.resize(world.width, world.height);
  }

  // Animations stand still while the game is paused, and a tab coming back from the
  // background must not replay the time it was away in one step.
  const dt = (world.lastMs === null || State.paused) ? 0 : Math.min(0.1, Math.max(0, (nowMs - world.lastMs) / 1000));
  world.lastMs = nowMs;

  const { playback } = State;
  // The cameras keep up with fast play, and can be turned while it stands still.
  const cameraDt = playback ? Math.max(dt, playback.dt) : dt;
  if (playback) {
    if (playback.leadIn) {
      // After a jump: the last moments before it, unseen, bring the figures into their poses.
      playback.leadIn.forEach((state, i) => pose(state, nowMs, LEAD_IN_SECONDS, viewerId, { restart: i === 0 }));
      playback.leadIn = null;
      rig.reset();
      playerCamera.reset();
    }
    pose(gs, nowMs, playback.dt, viewerId);
  } else {
    pose(gs, nowMs, dt, viewerId, { smooth: (timeRatio) => smoother.apply(gs, nowMs, dt, timeRatio, holders) });
  }
  const aspect = world.width / Math.max(1, world.height);
  if (viewerId !== null) playerCamera.update(gs, viewerId, players.headingOf(viewerId), players.headShiftOf(viewerId), cameraDt, aspect);
  else rig.update(gs, cameraDt, aspect);
  // The match stands still while a slow motion replay plays: the last picture stays on the canvas
  // and the graphics power goes to the replay.
  if (!State.view.replaying || resized) base.draw((viewerId !== null ? playerCamera : rig).camera, dt);
}
