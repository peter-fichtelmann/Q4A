// Two floating buttons for the picture: one goes through the views (bird's eye,
// broadcast camera, a player's eyes), one turns the 3D camera (drag on it; a tap or click resets it).
// button_column.js places them.

import { State } from './state.js';
import { onActivate } from './utils.js';
import { buttonStyle, placeButtons } from './button_column.js';
import * as View from './view.js';

const TAP_DISTANCE = 6;      // px a press may move and still count as a tap

let toggleButton = null;
let turnButton = null;

function updateButtons() {
  const on = View.is3d();
  toggleButton.style.borderColor = on ? '#ffd740' : 'rgba(255,255,255,0.3)';
  turnButton.style.display = on ? 'flex' : 'none';
  placeButtons();
}

function makeButton(id, glyph, title) {
  const btn = document.createElement('button');
  btn.id = id;
  btn.textContent = glyph;
  I18N.mark(btn, { title, 'aria-label': title });
  btn.style.cssText = buttonStyle();
  document.body.appendChild(btn);
  return btn;
}

/**
 * Turn the 3D camera by dragging anywhere on `area` (the canvas or what is around it) with one of these mouse buttons (as in
 * MouseEvent.button). The pitch position under the cursor is kept in State.view.turning meanwhile.
 */
export function enableMouseTurning(area, mouseButtons = [2]) {
  let drag = null;
  area.addEventListener('contextmenu', (e) => { if (View.is3d()) e.preventDefault(); });
  area.addEventListener('mousedown', (e) => {
    if (drag || !mouseButtons.includes(e.button) || !View.is3d()) return;
    e.preventDefault();
    drag = { button: e.button, x: e.clientX, y: e.clientY };
    if (State.mousePos) State.view.turning = View.screenToWorld(State.mousePos.x, State.mousePos.y);
  });
  window.addEventListener('mousemove', (e) => {
    if (!drag) return;
    View.turnCamera(e.clientX - drag.x, e.clientY - drag.y);
    drag.x = e.clientX; drag.y = e.clientY;
  });
  const stop = () => { if (drag) { drag = null; View.endTurn(); } };
  window.addEventListener('mouseup', (e) => { if (drag && e.button === drag.button) stop(); });
  window.addEventListener('blur', stop);
}

/** Turn the camera by dragging on the button; pointer events, so it works beside a joystick finger. */
function enableTurning(btn) {
  btn.style.touchAction = 'none';
  let drag = null;
  btn.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || drag) return;
    e.preventDefault();
    try { btn.setPointerCapture(e.pointerId); } catch (err) {}
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: 0 };
  });
  btn.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x; const dy = e.clientY - drag.y;
    drag.moved += Math.hypot(dx, dy);
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.moved > TAP_DISTANCE) View.turnCamera(dx, dy);
  });
  const end = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const tapped = e.type === 'pointerup' && drag.moved <= TAP_DISTANCE;
    drag = null;
    if (tapped) View.resetCamera(); else View.endTurn();
  };
  btn.addEventListener('pointerup', end);
  btn.addEventListener('pointercancel', end);
}

/** Create the two buttons once; called when the initial state arrives (network.js). */
export function ensureViewButtons() {
  if (toggleButton) return;
  toggleButton = makeButton('viewToggleButton', '🎥',
    State.isTouchDevice ? 'Switch the camera' : 'Switch the camera (V)');
  onActivate(toggleButton, () => View.nextView());
  turnButton = makeButton('viewTurnButton', '↻',
    State.isTouchDevice ? 'Drag to turn the camera, tap to reset it'
      : 'Drag here, or hold the right mouse button anywhere, to turn the camera. Click to reset it.');
  enableTurning(turnButton);
  updateButtons();
  document.addEventListener('view-changed', updateButtons);
}
