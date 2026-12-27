// In-game settings menu. Opening it pauses the game for everybody; it offers this
// player's language, audio volume, toggles for the throw assist, the human players' names and the
// broadcast camera, a way into the room lobby (positions and teams, spectating, computer
// skill) and leaving the game. The tutorial has no settings menu.
//
// Imports no network.js (network.js imports this module); the socket is reached
// through State, like player_switch.js does.

import { State } from './state.js';
import { onActivate } from './utils.js';
import { buttonStyle } from './player_switch.js';
import * as Audio from './audio.js';
import * as View from './view.js';
import { statsButton, closeStats, isStatsOpen } from './match_stats.js';
import { canVibrate, isVibrationOn, setVibration } from './vibration.js';

// Continues the fullscreen / switch / mute button column.
const SETTINGS_BUTTON_TOP = 202;

let settingsButton = null;
let panel = null;
let lobbyFrame = null;
let pausedBanner = null;
let menuOpen = false;

// Throw assist (server turns throws onto the pass, beat or shot pointed at); on by default, kept across games.
const THROW_ASSIST_STORAGE_KEY = 'q4a_throw_assist';
let throwAssist = true;
try {
  throwAssist = localStorage.getItem(THROW_ASSIST_STORAGE_KEY) !== 'off';
} catch (e) {}

// Names of the human players drawn above their players; on by default, kept across games.
const SHOW_NAMES_STORAGE_KEY = 'q4a_show_names';
try {
  State.showNames = localStorage.getItem(SHOW_NAMES_STORAGE_KEY) !== 'off';
} catch (e) {}

function setShowNames(enabled) {
  State.showNames = enabled;
  try { localStorage.setItem(SHOW_NAMES_STORAGE_KEY, enabled ? 'on' : 'off'); } catch (e) {}
}

function send(type, fields = {}) {
  const socket = State.gameSocket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type, ...fields }));
}

/** Tell the server this player's throw assist setting (on connect and on change). */
export function sendThrowAssist() {
  send('throw_assist', { enabled: throwAssist });
}

/** After a reconnect: the server took this menu for closed. */
export function resendSettingsOpen() {
  if (menuOpen) send('settings_open');
}

function setThrowAssist(enabled) {
  throwAssist = enabled;
  try { localStorage.setItem(THROW_ASSIST_STORAGE_KEY, enabled ? 'on' : 'off'); } catch (e) {}
  sendThrowAssist();
}

/** A new element with inline styles and, optionally, text. */
function el(tag, css, text) {
  const node = document.createElement(tag);
  if (css) node.style.cssText = css;
  if (text !== undefined) node.textContent = text;
  return node;
}

const OVERLAY_CSS = 'position: fixed; inset: 0; z-index: 2000; display: flex; align-items: center; '
  + 'justify-content: center; background: rgba(0,0,0,0.65); font-family: sans-serif; color: white;';
const CARD_CSS = 'background: #1c2233; border: 2px solid rgba(255,255,255,0.25); border-radius: 12px; '
  + 'padding: 20px 24px; width: min(420px, 92vw); max-height: 92vh; overflow: auto; box-sizing: border-box;';
const BTN_CSS = 'display: block; width: 100%; margin-top: 12px; padding: 10px 14px; font-size: 16px; '
  + 'color: white; background: #2f3b5c; border: 1px solid rgba(255,255,255,0.3); border-radius: 8px; cursor: pointer;';

const VIEW_NAMES = {
  topdown: 'Top-down',
  broadcast: 'Broadcast camera (3D)',
  player: "Player's eyes (3D)",
};

/** The language of this player; choosing another one builds the open menu anew. */
function languageRow() {
  const label = el('label', 'display: flex; align-items: center; gap: 8px;');
  label.appendChild(el('span', '', I18N.t('Language')));
  const select = el('select', 'flex: 1; padding: 6px; font-size: 15px;');
  select.id = 'languageSelect';
  for (const { code, name } of I18N.languages()) {
    const option = el('option', '', name);
    option.value = code;
    select.appendChild(option);
  }
  select.value = I18N.language;
  select.addEventListener('change', () => {
    I18N.setLanguage(select.value);
    panel.remove();
    buildPanel();
  });
  label.appendChild(select);
  return label;
}

/** Build the menu; it is built anew each time it opens and shows the current settings. */
function buildPanel() {
  const { t } = I18N;
  panel = el('div', OVERLAY_CSS);
  panel.id = 'settingsPanel';
  const card = el('div', CARD_CSS);
  card.appendChild(el('h2', 'margin: 0 0 14px 0;', t('Settings')));
  card.appendChild(languageRow());

  card.appendChild(el('div', 'margin: 14px 0 6px 0;', t('Volume')));
  const slider = el('input', 'width: 100%;');
  slider.type = 'range';
  slider.min = '0';
  slider.max = '100';
  slider.value = String(Math.round(Audio.getMasterVolume() * 100));
  slider.addEventListener('input', () => Audio.setMasterVolume(Number(slider.value) / 100));
  card.appendChild(slider);

  const assistLabel = el('label', 'display: flex; align-items: center; gap: 8px; margin-top: 14px; cursor: pointer;');
  const assistBox = el('input', 'width: 18px; height: 18px;');
  assistBox.type = 'checkbox';
  assistBox.checked = throwAssist;
  assistBox.addEventListener('change', () => setThrowAssist(assistBox.checked));
  assistLabel.appendChild(assistBox);
  assistLabel.appendChild(el('span', '', t('Throw assist (turns passes, beats and shots onto the target you point at)')));
  card.appendChild(assistLabel);

  const namesLabel = el('label', 'display: flex; align-items: center; gap: 8px; margin-top: 10px; cursor: pointer;');
  const namesBox = el('input', 'width: 18px; height: 18px;');
  namesBox.type = 'checkbox';
  namesBox.checked = State.showNames;
  namesBox.addEventListener('change', () => setShowNames(namesBox.checked));
  namesLabel.appendChild(namesBox);
  namesLabel.appendChild(el('span', '', t('Show names of human players above their players')));
  card.appendChild(namesLabel);

  if (canVibrate(State.isTouchDevice)) {
    const vibrationLabel = el('label', 'display: flex; align-items: center; gap: 8px; margin-top: 10px; cursor: pointer;');
    const vibrationBox = el('input', 'width: 18px; height: 18px;');
    vibrationBox.type = 'checkbox';
    vibrationBox.checked = isVibrationOn();
    vibrationBox.addEventListener('change', () => setVibration(vibrationBox.checked));
    vibrationLabel.appendChild(vibrationBox);
    vibrationLabel.appendChild(el('span', '', t('Vibrate when you are knocked out or tackled and at goals')));
    card.appendChild(vibrationLabel);
  }

  // The picture of the pitch (view.js); the game itself is the same in all of them.
  const viewLabel = el('label', 'display: flex; align-items: center; gap: 8px; margin-top: 10px;');
  viewLabel.appendChild(el('span', '', t('Camera (key V)')));
  const viewSelect = el('select', 'flex: 1; padding: 6px; font-size: 15px;');
  for (const mode of View.VIEW_MODES) {
    const option = el('option', '', t(VIEW_NAMES[mode]));
    option.value = mode;
    viewSelect.appendChild(option);
  }
  viewSelect.value = View.wantedView();
  // Falls back to the top-down view when the browser cannot show the 3D ones.
  viewSelect.addEventListener('change', async () => { viewSelect.value = await View.setView(viewSelect.value); });
  viewLabel.appendChild(viewSelect);
  card.appendChild(viewLabel);

  card.appendChild(statsButton(BTN_CSS));

  const lobbyBtn = el('button', BTN_CSS, t('Change game room (teams, positions & computer skill)'));
  lobbyBtn.addEventListener('click', showLobby);
  card.appendChild(lobbyBtn);

  const resumeBtn = el('button', BTN_CSS + 'background: #2e7d4f;', t('Resume game'));
  resumeBtn.addEventListener('click', closeMenu);
  card.appendChild(resumeBtn);

  const leaveBtn = el('button', BTN_CSS, t('Leave game'));
  leaveBtn.addEventListener('click', () => {
    window.location.href = '/';
  });
  card.appendChild(leaveBtn);

  panel.appendChild(card);
  document.body.appendChild(panel);
}

/** Swap the menu for the room page in an iframe (?ingame=1, see room_client.js). */
function showLobby() {
  if (!panel || lobbyFrame) return;
  const card = panel.firstChild;
  card.style.display = 'none';
  const wrap = el('div', CARD_CSS + 'width: min(1000px, 96vw); height: 90vh; padding: 10px; display: flex; flex-direction: column;');
  wrap.id = 'settingsLobbyWrap';
  const back = el('button', BTN_CSS + 'width: auto; margin: 0 0 8px 0; align-self: flex-start;', I18N.t('← Back to settings'));
  back.addEventListener('click', () => {
    wrap.remove();
    lobbyFrame = null;
    card.style.display = '';
  });
  wrap.appendChild(back);
  lobbyFrame = el('iframe', 'flex: 1; width: 100%; border: 0; border-radius: 8px; background: #101626;');
  lobbyFrame.src = `/room?room_id=${encodeURIComponent(State.roomId)}&player_id=${encodeURIComponent(State.connectionPlayerId)}&ingame=1`;
  wrap.appendChild(lobbyFrame);
  panel.appendChild(wrap);
}

function openMenu() {
  if (menuOpen || State.isTutorial) return;
  menuOpen = true;
  buildPanel();
  send('settings_open');
}

function closeMenu() {
  if (!menuOpen) return;
  menuOpen = false;
  lobbyFrame = null;
  closeStats();
  if (panel) { panel.remove(); panel = null; }
  send('settings_close');
}

function toggleMenu() {
  if (isStatsOpen()) { closeStats(); return; }
  if (menuOpen) closeMenu(); else openMenu();
}

/**
 * Server says who has a settings menu open; show a banner to everybody else.
 * Sets State.paused (blocks input) and State.pausedAtMs (the renderer stops predicting there).
 */
export function applyPauseState(message) {
  const paused = !!message.paused;
  if (paused && !State.paused) State.pausedAtMs = performance.now();
  State.paused = paused;
  if (!paused || menuOpen) {
    if (pausedBanner) {
      pausedBanner.remove();
      pausedBanner = null;
      if (!paused) closeStats(); // opened from the banner; the game goes on behind it
    }
    return;
  }
  const who = (message.by && message.by.length) ? message.by.map(I18N.playerName).join(', ') : I18N.t('A player');
  if (!pausedBanner) {
    pausedBanner = el('div', OVERLAY_CSS + 'flex-direction: column; gap: 16px; pointer-events: auto; font-size: 22px; text-align: center;');
    pausedBanner.id = 'pausedBanner';
    pausedBanner.append(el('div'), statsButton(BTN_CSS + 'width: auto; margin: 0;'));
    document.body.appendChild(pausedBanner);
  }
  pausedBanner.firstChild.textContent = I18N.t('Game paused – {who} is in the settings menu', { who });
}

let toggleListenerAdded = false;

/** Create the settings button (not in the tutorial) and listen for 'settings-toggle' (Esc, input.js). */
export function ensureSettingsButton() {
  if (!toggleListenerAdded) {
    document.addEventListener('settings-toggle', toggleMenu);
    toggleListenerAdded = true;
  }
  if (State.isTutorial || settingsButton) return;
  const btn = document.createElement('button');
  btn.id = 'settingsButton';
  btn.innerHTML = '⚙';
  I18N.mark(btn, { title: 'Settings (Esc)' });
  btn.style.cssText = buttonStyle(SETTINGS_BUTTON_TOP);
  onActivate(btn, toggleMenu);
  document.body.appendChild(btn);
  settingsButton = btn;
}
