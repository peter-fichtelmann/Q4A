// Entry point of the replay room (replay.html?room=<room id>): one watches a finished game, each
// visitor at their own pace. The pitch is drawn by the modules of the game page; instead of the
// game socket, the recording fills State.gameState, once per drawn picture.

import { State } from '../js_game-client/state.js';
import { getQueryParam } from '../js_game-client/utils.js';
import { detectTouchDevice } from '../js_game-client/input.js';
import { applyServerConfig } from '../js_game-client/network.js';
import { resizeCanvasToFit } from '../js_game-client/viewport.js';
import { renderGame } from '../js_game-client/rendering.js';
import { clearAnnouncements } from '../js_game-client/penalty_announcements.js';
import * as Audio from '../js_game-client/audio.js';
import * as Fullscreen from '../js_game-client/fullscreen.js';
import * as PlayerSwitch from '../js_game-client/player_switch.js';
import * as View from '../js_game-client/view.js';
import { placeButtons } from '../js_game-client/button_column.js';
import { closeStats } from '../js_game-client/match_stats.js';
import { ensureViewButtons, enableMouseTurning } from '../js_game-client/view_buttons.js';
import { loadRecording } from './recording.js';
import { createPlayback } from './playback.js';
import { createControls } from './controls.js';
import { createReplayStats } from './stats.js';
import { announceEvent, announceBeats } from './events.js';

const STATUS_TEXTS = {
  preparing: 'Preparing the replay …',
  replay_not_found: 'There is no replay of this game.',
  game_not_over: 'This game is not over yet. Its replay is available after the end.',
  replay_failed: 'The replay could not be loaded.',
};
const MAX_FRAME_SECONDS = 0.1; // a stutter or a hidden tab holds the replay up instead of skipping a part of it
const LEAD_IN_FRAMES = 12;     // ticks played unseen after a jump, for figures that are in motion already

let recording = null;
let playback = null;
let controls = null;
let stats = null;
let lastMs = null;
let was3d = false;

/** `status`: a key of STATUS_TEXTS, or null for none. */
function showStatus(status) {
  const box = document.getElementById('replayStatus');
  box.hidden = !status;
  if (status) I18N.mark(box, { text: STATUS_TEXTS[status] });
}

/** Names as they were in tick `frame`; in a game teams can be renamed and players switched. */
function applyNames(frame) {
  const { names } = recording.header;
  let current = names[0]; // the first ones also before their time
  for (const entry of names) if (entry.frame <= frame) current = entry;
  if (!current) return; // a log without names
  State.teamNames = current.team_names;
  State.humanNames = current.human_names;
}

/** The states just before `position`, in the order they are played through. */
function leadIn(position) {
  const states = [];
  for (let i = LEAD_IN_FRAMES; i >= 1; i--) {
    const at = position - playback.direction * i;
    if (at >= 0 && at <= recording.lastFrame) states.push(recording.stateAt(at));
  }
  // nothing before the first tick: the figures stand there as they are
  return states.length > 0 ? states : [recording.stateAt(position)];
}

/** Sounds and referee calls of the ticks after `from` up to `to`, which were played forwards. */
function announce(from, to) {
  const first = Math.floor(from) + 1; const last = Math.floor(to);
  if (last < first) return;
  for (const event of recording.header.events) {
    if (event.frame >= first && event.frame <= last) announceEvent(event, playback.speed);
  }
  announceBeats(recording.frameAt(first - 1), recording.frameAt(last), playback.speed);
}

function loop(nowMs) {
  const seconds = lastMs === null ? 0 : Math.min(MAX_FRAME_SECONDS, Math.max(0, (nowMs - lastMs) / 1000));
  lastMs = nowMs;
  const { from, to, jumped, dt } = playback.advance(seconds);
  if (jumped) clearAnnouncements();
  applyNames(Math.floor(to));
  State.gameState = recording.stateAt(to);
  State.playback.dt = jumped ? 0 : dt;
  State.playback.reversed = playback.direction < 0;
  // The 3D figures also start afresh when they come on screen again after the top-down view.
  const is3d = View.is3d();
  State.playback.leadIn = is3d && (jumped || !was3d) ? leadIn(to) : null;
  was3d = is3d;
  if (!jumped && to > from) announce(from, to);
  controls.update();
  stats.update(nowMs);
  renderGame(nowMs);
  requestAnimationFrame(loop);
}

/** The buttons that look through another player only do something in the player view. */
function updateSwitchButtons() {
  for (const button of Object.values(State.playerSwitch.buttons)) {
    button.style.display = State.view.mode === 'player' ? 'flex' : 'none';
  }
  placeButtons();
}

function addButtons() {
  Fullscreen.showPrompt();
  PlayerSwitch.ensureButtons();
  Audio.ensureMuteButton();
  ensureViewButtons();
  updateSwitchButtons();
  document.addEventListener('view-changed', updateSwitchButtons);
  for (const name of ['fullscreenchange', 'webkitfullscreenchange']) document.addEventListener(name, Fullscreen.updateState);
  window.addEventListener('keydown', (e) => {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.target instanceof HTMLSelectElement) return;
    const key = e.key.toLowerCase();
    if (key === 'f') Fullscreen.toggle();
    else if (key === 'escape') closeStats();
    else if (key === 'v') View.nextView();
    else if (key === 'q') PlayerSwitch.sendSwitch(PlayerSwitch.SAME_POSITION);
    else if (key === 'e') PlayerSwitch.sendSwitch(PlayerSwitch.NEXT_POSITION);
  });
}

/** Keep the pitch above the controls, whatever height they take in this window. */
function makeRoomFor(host) {
  const fit = () => {
    State.bottomInset = host.offsetHeight;
    document.querySelector('.game-container').style.height = `calc(100vh - ${host.offsetHeight}px)`;
    resizeCanvasToFit();
  };
  new ResizeObserver(fit).observe(host);
  window.addEventListener('resize', fit);
  fit();
}

async function start() {
  State.canvas = document.getElementById('gameCanvas');
  State.ctx = State.canvas.getContext('2d');
  State.canvas3d = document.getElementById('gameCanvas3d');
  State.isTouchDevice = detectTouchDevice();
  State.roomId = getQueryParam('room');
  State.playback = { dt: 0, reversed: false, leadIn: null };
  if (!State.roomId) { window.location.href = '/'; return; }

  showStatus('preparing');
  try {
    recording = await loadRecording(State.roomId);
  } catch (err) {
    console.warn('Replay unavailable', err);
    showStatus(STATUS_TEXTS[err.code] ? err.code : 'replay_failed');
    return;
  }
  const { initial } = recording.header;
  State.playersOrder = initial.players_order;
  State.ballsOrder = initial.balls_order;
  State.looks = initial.looks;
  State.network.tickSeconds = initial.tick_time_seconds;
  applyServerConfig(initial.config);
  applyNames(0);
  playback = createPlayback(recording);
  State.gameState = recording.stateAt(0);

  const host = document.getElementById('replayControls');
  host.hidden = false;
  stats = createReplayStats(recording, playback);
  controls = createControls(host, recording, playback, stats.toggle);
  makeRoomFor(host);
  addButtons();
  // Nothing else to do with the mouse here, so the left button turns the camera as well.
  State.canvas.addEventListener('mousemove', (e) => { State.mousePos = { x: e.offsetX, y: e.offsetY }; });
  enableMouseTurning(State.canvas, [0, 2]);
  View.applySavedViewMode();
  Audio.unlockOnGesture();
  Audio.setBackground('crowd');
  showStatus(null);
  playback.toggle(1);
  requestAnimationFrame(loop);
}

// Optional: for debugging
window.ReplayRoom = { State, View, get playback() { return playback; }, get recording() { return recording; } };

window.addEventListener('load', start);
