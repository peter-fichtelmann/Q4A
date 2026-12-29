// Fullscreen mode of the game page and its button at the right edge. main.js calls
// updateState on the browser's fullscreen events, so leaving with Esc is noticed too.

import { State } from './state.js';
import { onActivate } from './utils.js';
import { buttonStyle, placeButtons } from './button_column.js';

export function request() {
  const element = document.documentElement;
  const f = element.requestFullscreen || element.webkitRequestFullscreen || element.msRequestFullscreen || element.mozRequestFullScreen;
  if (f) {
    Promise.resolve().then(() => f.call(element)).catch(err => console.log('Fullscreen request failed:', err));
  }
  State.fullscreen.attempted = true;
}

export function exit() {
  const f = document.exitFullscreen || document.webkitExitFullscreen || document.msExitFullscreen || document.mozCancelFullScreen;
  if (f) f.call(document);
}

export function toggle() { if (State.fullscreen.isFullscreen) exit(); else request(); }

/** Read the browser's fullscreen state into State.fullscreen and update the button. */
export function updateState() {
  State.fullscreen.isFullscreen = !!(document.fullscreenElement || document.webkitFullscreenElement || document.msFullscreenElement || document.mozFullScreenElement);
  updateButton();
}

/** Create the fullscreen button on the first call and set its icon. */
export function showPrompt() {
  if (!State.fullscreen.button) {
    const btn = document.createElement('button');
    btn.id = 'fullscreenButton';
    btn.innerHTML = '⛶';
    btn.style.cssText = buttonStyle();
    btn.addEventListener('mouseenter', () => { btn.style.borderColor = 'rgba(255,255,255,0.6)'; btn.style.transform = 'scale(1.05)'; });
    btn.addEventListener('mouseleave', () => { btn.style.borderColor = 'rgba(255,255,255,0.3)'; btn.style.transform = 'scale(1)'; });
    onActivate(btn, () => toggle());
    document.body.appendChild(btn);
    State.fullscreen.button = btn;
    placeButtons();
  }
  updateButton();
}

export function updateButton() {
  const button = State.fullscreen.button;
  if (!button) return;
  if (State.fullscreen.isFullscreen) { button.innerHTML = '⛷'; I18N.mark(button, { title: 'Exit Fullscreen' }); }
  else { button.innerHTML = '⛶'; I18N.mark(button, { title: 'Enter Fullscreen' }); }
}