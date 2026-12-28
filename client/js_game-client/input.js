// Keyboard shortcuts, the touch joystick, and turning keys, joystick or mouse into the
// movement direction sent to the server. The mouse and touch listeners are in main.js.

import { State } from './state.js';
import { sendPlayerInput, sendThrowStart, sendThrowEnd } from './network.js';
import { canClaim, sendClaim } from './claim.js';
import { stepTactic, toggleMoves, chooseMove, isMenuOpen } from './tactics.js';
import { isChoosingPosition } from './startup.js';
import { readGamepad } from './gamepad.js';
import { screenToWorld, screenToPitchDirection, mouseEffort } from './view.js';

const MAX_MOUSE_DISTANCE = 1000; // m

// The last direction the mouse gave, kept while the moves are open (tactics.js).
let mouseDirection = null;

// KeyboardEvent.key -> held down right now.
export const keys = {};

export function detectTouchDevice() {
  return ('ontouchstart' in window) || (navigator.maxTouchPoints > 0) || (navigator.msMaxTouchPoints > 0);
}

/** Shortcuts: Escape settings, Space throw/tackle, F fullscreen, Q/E switch player, C claim, V view, T defence tactic, R moves (1-8 to choose). Only Escape works while paused. */
export function onKeyDown(e) {
  keys[e.key] = true;
  if (e.key === 'Escape') { document.dispatchEvent(new CustomEvent('settings-toggle')); return; }
  if (State.paused) return;
  if (e.key === ' ') { e.preventDefault(); if (!e.repeat) sendThrowStart(); }
  if (e.key === 'f' || e.key === 'F') { e.preventDefault(); document.dispatchEvent(new CustomEvent('fullscreen-toggle')); }
  if (e.key === 'q' || e.key === 'Q') { e.preventDefault(); document.dispatchEvent(new CustomEvent('switch-player-same')); }
  if (e.key === 'e' || e.key === 'E') { e.preventDefault(); document.dispatchEvent(new CustomEvent('switch-player-next')); }
  if (e.key === 'c' || e.key === 'C') { e.preventDefault(); if (canClaim()) sendClaim(); }
  if (e.key === 'v' || e.key === 'V') { e.preventDefault(); if (!e.repeat) document.dispatchEvent(new CustomEvent('view-toggle')); }
  if (e.key === 't' || e.key === 'T') { e.preventDefault(); if (!e.repeat) stepTactic(); }
  if ((e.key === 'r' || e.key === 'R') && !e.ctrlKey && !e.metaKey && !e.repeat) toggleMoves(true);
  if (e.key >= '1' && e.key <= '8' && chooseMove(Number(e.key))) e.preventDefault();
}

export function onKeyUp(e) {
  keys[e.key] = false;
  if (e.key === ' ') sendThrowEnd(); // also while paused, so a charge never hangs
}

/** Act on the buttons of a gamepad and return its stick, null without a gamepad in use. */
function updateGamepad() {
  const pad = readGamepad();
  if (!pad) { State.usesGamepad = false; return null; }
  if (pad.x || pad.y || pad.pressed.length > 0) State.usesGamepad = true;
  if (pad.released.includes('a')) sendThrowEnd(); // also while paused, so a charge never hangs
  if (pad.pressed.includes('start')) document.dispatchEvent(new CustomEvent('settings-toggle'));
  if (!State.paused) {
    for (const name of pad.pressed) {
      if (name === 'a') sendThrowStart();
      if (name === 'x' && canClaim()) sendClaim();
      if (name === 'y') document.dispatchEvent(new CustomEvent('view-toggle'));
      if (name === 'lb') document.dispatchEvent(new CustomEvent('switch-player-same'));
      if (name === 'rb') document.dispatchEvent(new CustomEvent('switch-player-next'));
    }
  }
  return State.usesGamepad ? pad : null;
}

/**
 * Send the movement direction (called every 50 ms, see main.js). Keys go before a
 * gamepad, the gamepad before the joystick, the joystick before the mouse; nothing is sent when none of them gives a direction.
 * Keys and joystick steer relative to the screen, the mouse toward the spot under the cursor.
 * While the moves of tactics.js are open, the cursor picks one of them and the mouse direction stays as it was.
 * Also stored as the steered player's `direction`, for the aim line and the 3D figure.
 */
export function update() {
  const pad = updateGamepad();
  let dirX = 0, dirY = 0;
  let actualDirX = 0, actualDirY = 0;
  if (keys['ArrowUp'] || keys['w']) dirY = -1;
  if (keys['ArrowDown'] || keys['s']) dirY = 1;
  if (keys['ArrowLeft'] || keys['a']) dirX = -1;
  if (keys['ArrowRight'] || keys['d']) dirX = 1;

  if (dirX === 0 && dirY === 0 && pad) {
    // also at rest, to stop
    if (pad.x || pad.y) ({ x: actualDirX, y: actualDirY } = screenToPitchDirection(pad.x, pad.y));
    sendPlayerInput(actualDirX, actualDirY);
  } else if (dirX === 0 && dirY === 0 && State.joystick.active) {
    const dx = State.joystick.currentX - State.joystick.centerX;
    const dy = State.joystick.currentY - State.joystick.centerY;
    const dist = Math.hypot(dx, dy);
    if (dist > State.joystick.deadZone) {
      const nx = dx / State.joystick.maxRadius;
      const ny = dy / State.joystick.maxRadius;
      ({ x: dirX, y: dirY } = screenToPitchDirection(nx * 3, ny * 3));
      sendPlayerInput(dirX, dirY);
      actualDirX = dirX; actualDirY = dirY;
    }
  } else if (dirX === 0 && dirY === 0 && !State.isTouchDevice && mouseDirection && isMenuOpen()) {
    ({ x: actualDirX, y: actualDirY } = mouseDirection);
    sendPlayerInput(actualDirX, actualDirY);
  } else if (dirX === 0 && dirY === 0 && !State.isTouchDevice && State.mousePos && State.gameState && State.localPlayerId && State.gameState.players && State.gameState.players[State.localPlayerId]) {
    try {
      // The spot on the pitch under the cursor, in whichever view is on screen. While the right
      // button turns the camera it is the spot from before the drag, so the player keeps going there.
      const { x: mx, y: my } = State.view.turning || screenToWorld(State.mousePos.x, State.mousePos.y);
      const p = State.gameState.players[State.localPlayerId];
      const pp = p.position || p.pos || p;
      // A thrown ball leaves from where it is held (around the player radius off-centre), so aim from there:
      // the dashed throw line then runs from the ball through the cursor.
      let originX = pp.x || 0, originY = pp.y || 0;
      if (p.has_ball && State.gameState.balls) {
        // Binary states flag a held ball with holder_id === true (no id), so take the nearest held ball.
        let bestD = Infinity;
        for (const ball of Object.values(State.gameState.balls)) {
          if (ball.holder_id !== State.localPlayerId && ball.holder_id !== true) continue;
          const bp = ball.position || ball.pos || ball;
          const d = Math.hypot(bp.x - (pp.x || 0), bp.y - (pp.y || 0));
          if (d < bestD) { bestD = d; originX = bp.x; originY = bp.y; }
        }
      }
      let dx = mx - originX;
      let dy = my - originY;
      const effort = mouseEffort(State.mousePos.y);
      if (isChoosingPosition()) {
        dy = 0; // along the starting sideline only, however far down the cursor is
      } else if (effort !== null) {
        const length = Math.hypot(dx, dy) || 1;
        dx *= effort / length; dy *= effort / length;
      }
      // A cursor above the horizon of the 3D view points too far away for the 16-bit floats that are sent.
      const tooFar = Math.hypot(dx, dy) / MAX_MOUSE_DISTANCE;
      if (tooFar > 1) { dx /= tooFar; dy /= tooFar; }
      sendPlayerInput(dx, dy);
      mouseDirection = { x: dx, y: dy };
      actualDirX = dx; actualDirY = dy;
    } catch (err) { if (State.debug.enabled) console.warn('mouse input compute error', err); }
  } else if (dirX !== 0 || dirY !== 0) {
    ({ x: dirX, y: dirY } = screenToPitchDirection(dirX, dirY));
    sendPlayerInput(dirX, dirY);
    actualDirX = dirX; actualDirY = dirY;
  }

  if (State.gameState && State.gameState.players && State.gameState.players[State.localPlayerId]) {
    if (!State.gameState.players[State.localPlayerId].direction) State.gameState.players[State.localPlayerId].direction = { x: 0, y: 0 };
    State.gameState.players[State.localPlayerId].direction.x = actualDirX;
    State.gameState.players[State.localPlayerId].direction.y = actualDirY;
  }
}

/** Canvas pixels of a touch. */
export function getTouchPos(touch) {
  const rect = State.canvas.getBoundingClientRect();
  return { x: touch.clientX - rect.left, y: touch.clientY - rect.top };
}

/** Show the joystick centred at (x, y), in canvas pixels, for the finger `touchId`. */
export function joystickStart(x, y, touchId) {
  State.joystick.active = true;
  State.joystick.centerX = x;
  State.joystick.centerY = y;
  State.joystick.currentX = x;
  State.joystick.currentY = y;
  State.joystick.touchId = touchId;
  State.joystick.opacity = 0.7;
  if (State.joystick.fadeTimer) { clearTimeout(State.joystick.fadeTimer); State.joystick.fadeTimer = null; }
  return true;
}

/** Move the knob to the finger (canvas pixels), at most maxRadius from the centre. */
export function joystickUpdate(x, y) {
  if (!State.joystick.active) return;
  const dx = x - State.joystick.centerX;
  const dy = y - State.joystick.centerY;
  const dist = Math.hypot(dx, dy);
  if (dist <= State.joystick.maxRadius) { State.joystick.currentX = x; State.joystick.currentY = y; }
  else { const a = Math.atan2(dy, dx); State.joystick.currentX = State.joystick.centerX + Math.cos(a) * State.joystick.maxRadius; State.joystick.currentY = State.joystick.centerY + Math.sin(a) * State.joystick.maxRadius; }
}

/** Finger lifted: steering stops at once, the picture of the joystick fades out half a second later. */
export function joystickEnd() {
  if (!State.joystick.active) return;
  State.joystick.active = false; State.joystick.touchId = null;
  const fadeOut = () => {
    State.joystick.opacity -= 0.05;
    if (State.joystick.opacity > 0) { State.joystick.fadeTimer = setTimeout(fadeOut, 50); }
    else { State.joystick.opacity = 0; State.joystick.fadeTimer = null; }
  };
  State.joystick.fadeTimer = setTimeout(fadeOut, 500);
}