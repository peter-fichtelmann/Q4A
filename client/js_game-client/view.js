// Which picture of the pitch is on screen, and how pitch metres map to canvas pixels in it.
//
// 'topdown'   - the bird's eye 2D canvas (rendering.js draws the pitch itself)
// 'broadcast' - a 3D sideline camera (broadcast/, three.js) on a second canvas underneath;
//               the 2D canvas stays on top, transparent, for the HUD and for all input.
// 'player'    - the same 3D picture through the eyes of a player (followed_player.js)
//
// Everything that needs a pitch position on screen (HUD labels, mouse aiming, tutorial
// anchors) asks here, so it works in every view. The game itself stays 2D either way.

import { Config } from './config.js';
import { State } from './state.js';
import { resizeCanvasToFit } from './viewport.js';
import { isChoosingPosition } from './startup.js';

/** In the order the camera button goes through them. */
export const VIEW_MODES = ['topdown', 'broadcast', 'player'];

// One of VIEW_MODES, 'topdown' by default; kept across games.
const VIEW_MODE_STORAGE_KEY = 'q4a_view_mode';

// Turning the broadcast camera by dragging.
const TURN_PER_PIXEL = 0.006;           // rad
const MIN_ELEVATION = 18 * Math.PI / 180;
const MAX_ELEVATION = 70 * Math.PI / 180;
// How far the player camera can be tilted up and down from its default (rad).
const MIN_LOOK_TILT = -0.6;
const MAX_LOOK_TILT = 0.8;
// Share of the picture's height, from the bottom, in which the mouse steers slower down to a stop:
// through a player's eyes the cursor cannot be put on the player themselves.
const SLOW_ZONE = 0.25;

let broadcast = null;        // broadcast/index.js, once it is loaded and has a WebGL context
let wantMode = 'topdown';    // what the player asked for last; State.view.mode is what is drawn

export function isBroadcast() {
  return State.view.mode === 'broadcast';
}

/** The 3D picture is on, through either of its cameras. */
export function is3d() {
  return State.view.mode !== 'topdown';
}

/** The player's setting, which the picture follows as soon as the 3D renderer is loaded. */
export function wantedView() {
  return wantMode;
}

function showNotice(text) {
  const note = document.createElement('div');
  note.textContent = text;
  note.style.cssText = 'position: fixed; left: 50%; bottom: 40px; transform: translateX(-50%); z-index: 3000; '
    + 'padding: 10px 16px; border-radius: 8px; background: rgba(0,0,0,0.8); color: white; font-family: sans-serif;';
  document.body.appendChild(note);
  setTimeout(() => note.remove(), 4000);
}

/** Tells the buttons and the tutorial that things are elsewhere on screen now. */
function announce() {
  document.dispatchEvent(new CustomEvent('view-changed'));
}

function applyMode(mode) {
  // A spectator looks through whoever is closest to the volleyball now.
  if (mode === 'player' && State.view.mode !== 'player') State.view.followId = null;
  State.view.mode = mode;
  if (mode !== 'topdown') broadcast.useCamera(mode);
  if (State.canvas3d) State.canvas3d.style.display = mode === 'topdown' ? 'none' : 'block';
  resizeCanvasToFit();
  announce();
}

function rememberMode(mode) {
  try { localStorage.setItem(VIEW_MODE_STORAGE_KEY, mode); } catch (e) {}
}

/**
 * Switch to one of the VIEW_MODES. Resolves to the view that is on afterwards: 'topdown' when
 * this browser cannot do WebGL.
 */
export async function setView(mode, { remember = true } = {}) {
  wantMode = mode;
  if (remember) rememberMode(mode);
  if (mode !== 'topdown') {
    try {
      if (!broadcast) {
        // Loaded on first use only, so players who stay top-down do not download three.js
        // before the flag runner is on (then the slow motion replays need it, see match_replay.js).
        const module = await import('./broadcast/index.js');
        if (!broadcast) { module.init(State.canvas3d); broadcast = module; }
      }
    } catch (err) {
      console.warn('3D view unavailable', err);
      wantMode = 'topdown';
      rememberMode('topdown');
      showNotice(I18N.t('The 3D view is not available in this browser.'));
    }
  }
  // Maybe switched on to another view while it was loading.
  if (State.view.mode !== modeToShow() || mode === wantMode) applyMode(modeToShow());
  return State.view.mode;
}

/**
 * The wanted view, but the broadcast camera instead of the player's eyes while the player chooses
 * a starting position: moving along the sideline would turn the view away from its marks.
 */
function modeToShow() {
  return wantMode === 'player' && isChoosingPosition() ? 'broadcast' : wantMode;
}

/** Call on every frame: changes over to and from the camera for choosing a starting position. */
export function followStartup() {
  if (!broadcast || wantMode !== 'player' || State.view.mode === 'topdown' || State.view.mode === modeToShow()) return;
  applyMode(modeToShow());
  if (State.view.mode === 'player') State.view.faceBall = true;
}

/**
 * On to the next view. The tutorial has the player camera only while it explains the cameras
 * (State.view.allInTutorial); its boxes need the pitch in sight.
 */
export function nextView() {
  const modes = State.isTutorial && !State.view.allInTutorial ? VIEW_MODES.filter((mode) => mode !== 'player') : VIEW_MODES;
  return setView(modes[(modes.indexOf(wantMode) + 1) % modes.length]);
}

/**
 * Turn the 3D camera by a drag of (dx, dy) pixels: the broadcast camera around the pitch, which
 * follows the drag; the player camera looks to where the drag goes.
 */
export function turnCamera(dx, dy) {
  const view = State.view;
  if (view.mode === 'player') {
    view.lookYaw -= dx * TURN_PER_PIXEL;
    view.lookTilt = Math.max(MIN_LOOK_TILT, Math.min(MAX_LOOK_TILT, view.lookTilt + dy * TURN_PER_PIXEL));
    return;
  }
  if (!isBroadcast()) return;
  const elevation = view.elevation === null ? broadcast.defaultElevation() : view.elevation;
  view.yaw -= dx * TURN_PER_PIXEL;
  view.elevation = Math.max(MIN_ELEVATION, Math.min(MAX_ELEVATION, elevation + dy * TURN_PER_PIXEL));
}

/** Call when a drag of turnCamera() is over. */
export function endTurn() {
  State.view.turning = null;
  announce();
}

/**
 * Broadcast camera: back behind the near sideline, the short way round. Player camera: looks
 * ahead again, and a steered player turns to the volleyball.
 */
export function resetCamera() {
  if (State.view.mode === 'player') {
    State.view.lookYaw = State.view.lookTilt = 0;
    State.view.faceBall = true;
    endTurn();
    return;
  }
  State.view.yaw = Math.round(State.view.yaw / (2 * Math.PI)) * 2 * Math.PI;
  State.view.elevation = null;
  endTurn();
}

/** Pitch direction of a direction on screen (y down), for keys and the joystick. */
export function screenToPitchDirection(dx, dy) {
  if (!is3d()) return { x: dx, y: dy };
  const yaw = broadcast.projection.yaw();
  const sin = Math.sin(yaw); const cos = Math.cos(yaw);
  return { x: dx * cos + dy * sin, y: -dx * sin + dy * cos };
}

/** How hard (0..1) the mouse at canvas height py steers in the player view; null in the other views. */
export function mouseEffort(py) {
  if (State.view.mode !== 'player') return null;
  return Math.max(0, Math.min(1, (1 - py / Config.CANVAS_HEIGHT) / SLOW_ZONE));
}

/** Bring up the view the player chose in an earlier game. Call once the initial state is in. */
export function applySavedViewMode() {
  let saved = null;
  try { saved = localStorage.getItem(VIEW_MODE_STORAGE_KEY); } catch (e) {}
  if (saved === 'player' && State.isTutorial) return; // see nextView()
  if (saved !== 'topdown' && VIEW_MODES.includes(saved) && wantMode === 'topdown') setView(saved, { remember: false });
}

/**
 * Draw the 3D picture of this state. Only while is3d(). `gs` is the state as received;
 * its positions are replaced by the smoothed ones that are drawn.
 */
export function renderBroadcast(gs, nowMs) {
  broadcast.render(gs, nowMs);
}

/** Scale and offset of the top-down picture (rendering.js draws with exactly these). */
export function topDownTransform() {
  if (State.viewport.enabled) {
    return {
      xScale: Config.CANVAS_WIDTH / State.viewport.worldWidth,
      yScale: Config.CANVAS_HEIGHT / State.viewport.worldHeight,
      offsetX: State.viewport.offsetX,
      offsetY: State.viewport.offsetY,
    };
  }
  return { xScale: Config.CANVAS_WIDTH / Config.PITCH_LENGTH, yScale: Config.CANVAS_HEIGHT / Config.PITCH_WIDTH, offsetX: 0, offsetY: 0 };
}

/** Canvas pixel of a pitch position; height (m above the grass) only matters in the 3D views. */
export function worldToScreen(x, y, height = 0) {
  if (is3d()) return broadcast.projection.worldToScreen(x, y, height);
  const t = topDownTransform();
  return { x: x * t.xScale + t.offsetX, y: y * t.yScale + t.offsetY };
}

/** Pitch position under a canvas pixel. */
export function screenToWorld(px, py) {
  if (is3d()) return broadcast.projection.screenToWorld(px, py);
  const t = topDownTransform();
  return { x: (px - t.offsetX) / t.xScale, y: (py - t.offsetY) / t.yScale };
}

/** Pixels a metre takes up on screen at a pitch position (smaller far from the 3D camera). */
export function pxPerMeterAt(x, y) {
  if (is3d()) return broadcast.projection.pxPerMeterAt(x, y);
  return topDownTransform().xScale;
}

/** Height (m) a ball is drawn at; the top-down view has no height. */
export function ballHeight(ballId) {
  return is3d() ? broadcast.ballHeight(ballId) : 0;
}

/** The 3D hoop of the 3D views: {x, y, radius, centerHeight} in m, or null (also in the top-down view). */
export function hoopShape(hoopId) {
  return is3d() ? broadcast.hoopShape(hoopId) : null;
}

/** Height (m) at which a player's name floats; the top-down view has no height. */
export function nameHeight(player) {
  return is3d() ? broadcast.nameHeight(player) : 0;
}

/** One pixels-per-metre figure for the whole picture, for HUD sizes that must not depend on where something is. */
export function refScale() {
  if (is3d()) return broadcast.projection.refScale();
  return topDownTransform().xScale;
}
