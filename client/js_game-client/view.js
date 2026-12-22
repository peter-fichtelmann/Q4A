// Which picture of the pitch is on screen, and how pitch metres map to canvas pixels in it.
//
// 'topdown'   - the bird's eye 2D canvas (rendering.js draws the pitch itself)
// 'broadcast' - a 3D sideline camera (broadcast/, three.js) on a second canvas underneath;
//               the 2D canvas stays on top, transparent, for the HUD and for all input.
//
// Everything that needs a pitch position on screen (HUD labels, mouse aiming, tutorial
// anchors) asks here, so it works in both views. The game itself stays 2D either way.

import { Config } from './config.js';
import { State } from './state.js';
import { resizeCanvasToFit } from './viewport.js';

// 'broadcast' or 'topdown' (default); kept across games.
const VIEW_MODE_STORAGE_KEY = 'q4a_view_mode';

let broadcast = null;        // broadcast/index.js, once it is loaded and has a WebGL context
let wantBroadcast = false;   // what the player asked for last; State.view.mode is what is drawn

export function isBroadcast() {
  return State.view.mode === 'broadcast';
}

/** The player's setting, which the picture follows as soon as the 3D renderer is loaded. */
export function broadcastWanted() {
  return wantBroadcast;
}

function showNotice(text) {
  const note = document.createElement('div');
  note.textContent = text;
  note.style.cssText = 'position: fixed; left: 50%; bottom: 40px; transform: translateX(-50%); z-index: 3000; '
    + 'padding: 10px 16px; border-radius: 8px; background: rgba(0,0,0,0.8); color: white; font-family: sans-serif;';
  document.body.appendChild(note);
  setTimeout(() => note.remove(), 4000);
}

function applyMode(mode) {
  State.view.mode = mode;
  if (State.canvas3d) State.canvas3d.style.display = mode === 'broadcast' ? 'block' : 'none';
  resizeCanvasToFit();
}

/**
 * Switch the broadcast (3D) view on or off. Resolves to whether it is on afterwards:
 * false when it was asked for but this browser cannot do WebGL.
 */
export async function setBroadcast(enabled, { remember = true } = {}) {
  wantBroadcast = !!enabled;
  if (remember) {
    try { localStorage.setItem(VIEW_MODE_STORAGE_KEY, enabled ? 'broadcast' : 'topdown'); } catch (e) {}
  }
  if (!enabled) { applyMode('topdown'); return false; }
  try {
    if (!broadcast) {
      // Loaded on first use only, so players who stay top-down never download three.js.
      const module = await import('./broadcast/index.js');
      if (!broadcast) { module.init(State.canvas3d); broadcast = module; }
    }
  } catch (err) {
    console.warn('Broadcast view unavailable', err);
    wantBroadcast = false;
    try { localStorage.setItem(VIEW_MODE_STORAGE_KEY, 'topdown'); } catch (e) {}
    applyMode('topdown');
    showNotice('The 3D broadcast view is not available in this browser.');
    return false;
  }
  if (!wantBroadcast) return false; // switched off again while it was loading
  applyMode('broadcast');
  return true;
}

/**
 * The tutorial explains what the top-down picture shows, so it stays in that one, except
 * in the steps that teach the broadcast camera (they set State.view.tutorialUnlocked).
 * Trying the camera there is not a choice for later games, so it is not remembered.
 */
export function toggleBroadcast() {
  if (State.isTutorial && !State.view.tutorialUnlocked) return Promise.resolve(isBroadcast());
  return setBroadcast(!wantBroadcast, { remember: !State.isTutorial });
}

/** Bring up the view the player chose in an earlier game. Call once the initial state is in. */
export function applySavedViewMode() {
  if (State.isTutorial) return;
  let saved = null;
  try { saved = localStorage.getItem(VIEW_MODE_STORAGE_KEY); } catch (e) {}
  if (saved === 'broadcast' && !wantBroadcast) setBroadcast(true, { remember: false });
}

/** Draw the 3D picture of this state. Only while isBroadcast(). */
export function renderBroadcast(gs) {
  broadcast.render(gs);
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

/** Canvas pixel of a pitch position; height (m above the grass) only matters in the broadcast view. */
export function worldToScreen(x, y, height = 0) {
  if (isBroadcast()) return broadcast.projection.worldToScreen(x, y, height);
  const t = topDownTransform();
  return { x: x * t.xScale + t.offsetX, y: y * t.yScale + t.offsetY };
}

/** Pitch position under a canvas pixel. */
export function screenToWorld(px, py) {
  if (isBroadcast()) return broadcast.projection.screenToWorld(px, py);
  const t = topDownTransform();
  return { x: (px - t.offsetX) / t.xScale, y: (py - t.offsetY) / t.yScale };
}

/** Pixels a metre takes up on screen at a pitch position (smaller far from the broadcast camera). */
export function pxPerMeterAt(x, y) {
  if (isBroadcast()) return broadcast.projection.pxPerMeterAt(x, y);
  return topDownTransform().xScale;
}

/** Height (m) a ball is drawn at; the top-down view has no height. */
export function ballHeight(ballId) {
  return isBroadcast() ? broadcast.ballHeight(ballId) : 0;
}

/** One pixels-per-metre figure for the whole picture, for HUD sizes that must not depend on where something is. */
export function refScale() {
  if (isBroadcast()) return broadcast.projection.refScale();
  return topDownTransform().xScale;
}
