// Two floating buttons that hand control to a CPU teammate: one cycles through
// the same position, one walks to the next position. Built the same way as the
// other buttons at the right edge (created in JS, inline styles); button_column.js places them.
//
// Imports only small modules without network.js on purpose: network.js imports this module to mount the
// buttons, so importing network.js back would create a module cycle. The socket
// is reached through State instead.

import { State } from './state.js';
import { onActivate } from './utils.js';
import { followNext } from './followed_player.js';
import { buttonStyle, placeButtons } from './button_column.js';

export const SAME_POSITION = 'same_position';
export const NEXT_POSITION = 'next_position';

const FORBIDDEN_MS = 5000;

// Server-side failure reasons that get an explanation (see player_switch.py for all of
// them); the others only show the forbidden sign.
const REASON_DISABLED = 'disabled';
const REASON_MESSAGES = {
  [REASON_DISABLED]: 'Stick with your current player for now.',
};

const BUTTONS = [
  {
    mode: SAME_POSITION,
    id: 'switchSamePositionButton',
    // Leftwards arrow over rightwards arrow.
    glyph: '⇆',
    title: 'Switch player, same position (Q)',
  },
  {
    mode: NEXT_POSITION,
    id: 'switchNextPositionButton',
    // Upwards arrow beside downwards arrow.
    glyph: '⇅',
    title: 'Switch to the next position (E)',
  },
];

/**
 * Ask the server for a switch (SAME_POSITION or NEXT_POSITION). The new player arrives
 * with the next state update, a refusal as `switch_player_failed` (see showForbidden).
 * A spectator in the player view looks through another player instead; the server is not asked.
 */
export function sendSwitch(mode) {
  if (!State.localPlayerId && State.view.mode === 'player') {
    if (!followNext(mode === SAME_POSITION)) showForbidden(mode);
    return;
  }
  const socket = State.gameSocket;
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: 'switch_player', mode }));
  }
}

/** Create the two switch buttons on the first call. */
export function ensureButtons() {
  for (const spec of BUTTONS) {
    if (State.playerSwitch.buttons[spec.mode]) continue;
    const btn = document.createElement('button');
    btn.id = spec.id;
    btn.innerHTML = spec.glyph;
    I18N.mark(btn, { title: spec.title });
    btn.style.cssText = buttonStyle();
    btn.addEventListener('mouseenter', () => {
      btn.style.borderColor = 'rgba(255,255,255,0.6)';
      btn.style.transform = 'scale(1.05)';
    });
    btn.addEventListener('mouseleave', () => {
      btn.style.borderColor = 'rgba(255,255,255,0.3)';
      btn.style.transform = 'scale(1)';
    });
    onActivate(btn, () => sendSwitch(spec.mode));
    document.body.appendChild(btn);
    State.playerSwitch.buttons[spec.mode] = btn;
  }
  placeButtons();
}

// Circle with a 45-degree rotated cross, drawn as SVG so it looks the same
// everywhere (the 🚫 emoji renders very differently across platforms).
function forbiddenOverlay() {
  const overlay = document.createElement('span');
  overlay.className = 'switch-forbidden';
  overlay.style.cssText = 'position: absolute; inset: 0; display: flex; align-items: center; '
    + 'justify-content: center; pointer-events: none;';
  overlay.innerHTML = '<svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true">'
    + '<circle cx="12" cy="12" r="9" fill="none" stroke="#ff4d4d" stroke-width="2.5"/>'
    + '<line x1="5.6" y1="18.4" x2="18.4" y2="5.6" stroke="#ff4d4d" stroke-width="2.5"/>'
    + '</svg>';
  return overlay;
}

// Explains *why* a switch was refused, next to the button that refused it.
// Sits left of the button so it never covers the forbidden sign.
function messageElement(text, button) {
  const note = document.createElement('div');
  note.className = 'switch-message';
  note.textContent = text;
  note.style.cssText = 'position: fixed; top: ' + button.style.top + '; right: ' + (parseFloat(button.style.right) + 52) + 'px; z-index: 1000; '
    + 'max-width: 210px; background: rgba(0,0,0,0.8); color: white; '
    + 'border: 1px solid rgba(255,255,255,0.25); border-radius: 8px; padding: 6px 10px; '
    + 'font-size: 13px; font-family: sans-serif; line-height: 1.3; text-align: right; '
    + 'pointer-events: none; user-select: none;';
  return note;
}

/**
 * Mark a switch as refused: show the forbidden sign over its button for 5s,
 * plus a short explanation when the server gave a reason we have copy for.
 */
export function showForbidden(mode, reason) {
  const button = State.playerSwitch.buttons[mode];
  if (!button) return;

  const timers = State.playerSwitch.forbiddenTimers;
  if (timers[mode]) {
    clearTimeout(timers[mode].timer);
    timers[mode].overlay.remove();
    if (timers[mode].note) timers[mode].note.remove();
  }

  const overlay = forbiddenOverlay();
  button.appendChild(overlay);

  let note = null;
  const text = REASON_MESSAGES[reason];
  if (text) {
    note = messageElement(I18N.t(text), button);
    document.body.appendChild(note);
  }

  timers[mode] = {
    overlay,
    note,
    timer: setTimeout(() => {
      overlay.remove();
      if (note) note.remove();
      delete timers[mode];
    }, FORBIDDEN_MS),
  };
}
