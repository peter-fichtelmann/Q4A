// Canvas size and the follow viewport (State.viewport): on a window too small for the whole
// pitch, the top-down view shows a part of it around the steered player.

import { Config } from './config.js';
import { State } from './state.js';
import { screenTooSmallRatio } from './utils.js';

const BROADCAST_MIN_ASPECT = 4 / 3;
const BROADCAST_MAX_ASPECT = 21 / 9;
// Free space (px) on every side of the top-down pitch for the mouse, to aim from beyond the boundary lines.
const MOUSE_MARGIN = 30;

/**
 * Fit the canvases into the window (Config.CANVAS_WIDTH / CANVAS_HEIGHT) and decide whether
 * the follow viewport is on. It shows at least 30 x 16.5 m, half the pitch in each direction.
 * Called on load, on resize, when the server's config arrives and when the view changes.
 */
export function resizeCanvasToFit() {
  const canvas = State.canvas;
  if (!canvas) return;

  const ratio = screenTooSmallRatio();
  // The replay room has nobody to follow: the top-down view shows the whole pitch.
  State.viewport.enabled = ratio < 1.0 && !(State.playback && State.view.mode === 'topdown');
  if (State.viewport.enabled) {
    State.viewport.worldWidth = Math.max(30, Config.PITCH_LENGTH * ratio);
    State.viewport.worldHeight = Math.max(16.5, Config.PITCH_WIDTH * ratio);
  } else {
    State.viewport.worldWidth = 30;
    State.viewport.worldHeight = 16.5;
  }

  // Not in the replay room, where nobody is steered, nor in the 3D views, which show the grass beyond the lines.
  const margin = State.isTouchDevice || State.playback || State.view.mode !== 'topdown' ? 0 : MOUSE_MARGIN;
  const maxWidth = window.innerWidth - 2 * margin;
  const maxHeight = window.innerHeight - State.bottomInset - 2 * margin;
  let targetRatio = State.viewport.enabled
    ? State.viewport.worldWidth / State.viewport.worldHeight
    : (Config.PITCH_WIDTH > 0 ? (Config.PITCH_LENGTH / Config.PITCH_WIDTH) : (60 / 33));
  // The 3D cameras have no pitch-shaped picture: they fill the window, within sane shapes.
  if (State.view.mode !== 'topdown' && maxHeight > 0) {
    targetRatio = Math.max(BROADCAST_MIN_ASPECT, Math.min(BROADCAST_MAX_ASPECT, maxWidth / maxHeight));
  }

  let newWidth = maxWidth;
  let newHeight = newWidth / targetRatio;
  if (newHeight > maxHeight) {
    newHeight = maxHeight;
    newWidth = newHeight * targetRatio;
  }

  Config.CANVAS_WIDTH = Math.round(newWidth);
  Config.CANVAS_HEIGHT = Math.round(newHeight);

  canvas.width = Config.CANVAS_WIDTH;
  canvas.height = Config.CANVAS_HEIGHT;
  canvas.style.width = `${Config.CANVAS_WIDTH}px`;
  canvas.style.height = `${Config.CANVAS_HEIGHT}px`;
  // Same box for the 3D canvas underneath; its pixel buffer is the broadcast renderer's business.
  if (State.canvas3d) {
    State.canvas3d.style.width = `${Config.CANVAS_WIDTH}px`;
    State.canvas3d.style.height = `${Config.CANVAS_HEIGHT}px`;
  }

  State.ctx = canvas.getContext('2d');
}

/**
 * Centre the follow viewport on the steered player, without showing anything beyond the
 * pitch. Called every top-down frame; a spectator's viewport keeps its last offset.
 */
export function updateViewport(gameState = State.gameState) {
  const gs = gameState;
  if (!State.viewport.enabled || !gs || !State.localPlayerId || !gs.players || !gs.players[State.localPlayerId]) return;

  const player = gs.players[State.localPlayerId];
  const pos = player.position || player.pos || player;
  State.viewport.centerX = pos.x || 0;
  State.viewport.centerY = pos.y || 0;

  const halfWorldWidth = State.viewport.worldWidth / 2;
  const halfWorldHeight = State.viewport.worldHeight / 2;
  State.viewport.centerX = Math.max(halfWorldWidth, Math.min(Config.PITCH_LENGTH - halfWorldWidth, State.viewport.centerX));
  State.viewport.centerY = Math.max(halfWorldHeight, Math.min(Config.PITCH_WIDTH - halfWorldHeight, State.viewport.centerY));

  const xScale = Config.CANVAS_WIDTH / State.viewport.worldWidth;
  const yScale = Config.CANVAS_HEIGHT / State.viewport.worldHeight;
  State.viewport.offsetX = -State.viewport.centerX * xScale + Config.CANVAS_WIDTH / 2;
  State.viewport.offsetY = -State.viewport.centerY * yScale + Config.CANVAS_HEIGHT / 2;
}

export function worldToScreen(wx, wy, xScale, yScale, offsetX, offsetY) {
  return { x: wx * xScale + offsetX, y: wy * yScale + offsetY };
}

/** Whether a pitch position is on the canvas, give or take `margin` pixels (default 2). */
export function isVisible(wx, wy, margin, xScale, yScale, offsetX, offsetY) {
  if (!State.viewport.enabled) return true;
  const screen = worldToScreen(wx, wy, xScale, yScale, offsetX, offsetY);
  const m = margin ?? 2;
  return (
    screen.x >= -m && screen.x <= Config.CANVAS_WIDTH + m &&
    screen.y >= -m && screen.y <= Config.CANVAS_HEIGHT + m
  );
}