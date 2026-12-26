// What the player sees when the game connection is lost: a notice while network.js tries to
// reconnect, or that the game is gone (the server deletes empty rooms and forgets all of them
// when it restarts), with the way back to the lobby.

import { onActivate } from './utils.js';

const NOTICE_STYLE = 'position: fixed; inset: 0; z-index: 2100; display: flex; flex-direction: column; '
  + 'align-items: center; justify-content: center; gap: 16px; padding: 20px; box-sizing: border-box; '
  + 'background: rgba(0,0,0,0.65); color: white; font-family: sans-serif; font-size: 22px; text-align: center;';
const BUTTON_STYLE = 'padding: 10px 18px; font-size: 16px; color: white; background: #2f3b5c; '
  + 'border: 1px solid rgba(255,255,255,0.3); border-radius: 8px; cursor: pointer; touch-action: manipulation;';

const NOTICE_TEXTS = {
  reconnecting: 'Connection lost. Reconnecting …',
  gone: 'This game no longer exists.',
  unauthorized: 'This link belongs to another player. Join the room from the lobby instead.',
};

let notice = null;

/** `kind`: a key of NOTICE_TEXTS, or null to take the notice away. */
export function showConnectionNotice(kind) {
  if (!kind) {
    if (notice) notice.remove();
    notice = null;
    return;
  }
  if (!notice) {
    notice = document.createElement('div');
    notice.id = 'connectionNotice';
    notice.setAttribute('role', 'alert');
    notice.style.cssText = NOTICE_STYLE;
    const text = document.createElement('div');
    const button = document.createElement('button');
    button.style.cssText = BUTTON_STYLE;
    I18N.mark(button, { text: 'Return to lobby' });
    onActivate(button, () => { window.location.href = '/'; });
    notice.append(text, button);
    document.body.appendChild(notice);
  }
  I18N.mark(notice.firstChild, { text: NOTICE_TEXTS[kind] });
}
