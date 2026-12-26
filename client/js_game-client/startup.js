// The line-up before the game runs (GameStartup on the server): the white box that says what
// happens and what this player has to do, the music, the referee's calls and the whistle.
//
// The server sends a `startup` message whenever something changes; State.startup holds the latest
// one until "Sticks up!". rendering.js and broadcast/ground_marks.js mark the allowed positions
// from it. The throw action (click, Space, tap) confirms a position or being ready.
//
// Imports no network.js (network.js imports this module); the socket is reached through State.

import { State } from './state.js';
import { onActivate } from './utils.js';
import {
  speak, pickReferee, wakeReferee, interruptSpeech, playWhistle, setBackground, prepareGameStart,
} from './audio.js';

// Phase -> call of the referee, shown and spoken.
const CALLS = {
  sticks_down: 'Sticks down!',
  ready_call: 'Ready!',
  sticks_up: 'Sticks up!',
};

// The two teams are named by their colours on the pitch.
const READY_QUESTIONS = {
  ready_0: 'Team purple ({team}), are you ready?',
  ready_1: 'Team orange ({team}), are you ready?',
};

const POSITION_TEXTS = {
  offensive: 'Choose your starting position on the upper sideline, in the half of your opponents: outside the runner zone at the midline and at least 1.5 m away from the keeper zone line.',
  remaining: 'Choose your starting position on the upper sideline, in your own half: outside the runner zone at the midline and at least 1 m away from the opponent there.',
};
const WAITING_TEXTS = {
  offensive: 'The two players starting in the half of their opponents choose their positions.',
  remaining: 'All other players choose their positions in their own half.',
  quiet: 'The game is about to start.',
};
const ROLE_TEXTS = {
  volleyball_runner: 'You are the volleyball runner: you start here and run for the volleyball.',
  dodgeball_runner: 'You are the dodgeball runner: you start here and run for the dodgeball on the midline.',
};

const STICKS_UP_BOX_MS = 1500;
// Time from speak() to the first word while no call has been measured.
const DEFAULT_ONSET_MS = 150;
const MAX_ONSET_MS = 500; // more is a hiccup that the next call will not have

// White like the match popups, but low on the screen: the starting sideline is at the top.
const BOX_STYLE = 'position: fixed; left: 50%; bottom: 9vh; transform: translateX(-50%); '
  + 'z-index: 1100; box-sizing: border-box; width: max-content; max-width: min(560px, 80vw); padding: 0.75em 1.4em; '
  + 'background: rgba(255,255,255,0.88); color: #14181f; '
  + 'border: 1px solid rgba(255,255,255,0.9); border-radius: 12px; '
  + 'box-shadow: 0 6px 24px rgba(0,0,0,0.35); '
  + 'font-family: sans-serif; font-size: clamp(12px, 3.4vh, 16px); line-height: 1.35; text-align: center; '
  + 'pointer-events: none; user-select: none;';
const TITLE_STYLE = 'font-size: 1.25em; font-weight: 700;';
const CALL_STYLE = 'font-size: 2.5em; font-weight: 800;';
const BUTTON_STYLE = 'margin-top: 8px; pointer-events: auto; cursor: pointer; padding: 8px 22px; '
  + 'font-family: inherit; font-size: 16px; background: #2e7d4f; color: #ffffff; '
  + 'border: 1px solid rgba(20,24,31,0.35); border-radius: 8px; user-select: none; touch-action: manipulation;';

let box = null;
let shownText = null;
let referee = null;           // one voice for the three calls
let sticksDown = null;        // when "Sticks down!" arrived: { atMs, seq }, null if this client missed it
let sticksUpTimer = null;
let sticksUpSpoken = false;
let sticksUpUntilMs = 0;      // the last call stays on screen for a moment while the game runs already

/** This client's player may move along the starting sideline to choose a position. */
export function isChoosingPosition() {
  return Boolean(State.startup && State.localPlayerId && State.localPlayerId in State.startup.choosing);
}

function isAskedReady() {
  return Boolean(State.startup && State.startup.waiting_for.includes(State.localPlayerId));
}

/** Say that this player is ready, the same as the throw action does. */
function sendReady() {
  const socket = State.gameSocket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'throw_start' }));
}

/** Music during the line-up, silence from shortly before "Sticks down!" on, the crowd while the game runs. */
function updateBackground(phase) {
  if (!phase || phase === 'sticks_up') setBackground('crowd');
  else setBackground(phase === 'quiet' || CALLS[phase] ? null : 'music');
}

/** The referee speaks the call of a phase; it does not wait for the call before. */
function callOut(phase) {
  interruptSpeech();
  speak((t) => t(CALLS[phase]), referee);
}

/**
 * Voices need a moment before they are heard, so "Sticks up!" is spoken ahead of the message that
 * starts the game: its S and the whistle then come together. Called when "Ready!" arrives; there are
 * as many server ticks between all calls, and counting them follows a server with uneven ticks.
 */
function scheduleSticksUp() {
  if (!sticksDown) return;
  const readyMs = performance.now();
  const readySeq = State.network.updateSeq;
  const ticks = readySeq - sticksDown.seq;
  if (ticks <= 0) return;
  const tickMs = (readyMs - sticksDown.atMs) / ticks;
  clearInterval(sticksUpTimer);
  sticksUpTimer = setInterval(() => {
    if (State.paused) return;
    // The state of the tick of a call follows right after its message.
    const ticksPassed = Math.max(0, State.network.updateSeq - readySeq - 1);
    const lastTickMs = ticksPassed > 0 ? State.network.lastUpdateAtMs : readyMs;
    const dueMs = lastTickMs + (ticks - ticksPassed) * tickMs;
    const onsetMs = referee && referee.onsetMs !== null ? Math.min(referee.onsetMs, MAX_ONSET_MS) : DEFAULT_ONSET_MS;
    if (performance.now() < dueMs - onsetMs) return;
    clearInterval(sticksUpTimer);
    if (!State.startup || State.startup.phase !== 'ready_call') return;
    sticksUpSpoken = true;
    callOut('sticks_up');
  }, 10);
}

/** Handle a `startup` message. `joining`: it came with the initial state, so its call was made before. */
export function handleStartup(message, { joining = false } = {}) {
  const phaseBefore = State.startup ? State.startup.phase : null;
  // phase null: called off (tutorial step left)
  State.startup = message.phase && message.phase !== 'sticks_up' ? message : null;
  sticksUpUntilMs = message.phase === 'sticks_up' ? performance.now() + STICKS_UP_BOX_MS : 0;
  if (message.phase !== 'ready_call') clearInterval(sticksUpTimer);
  const isNew = !joining && message.phase !== phaseBefore;
  if (isNew && message.phase === 'sticks_up') playWhistle(); // first, it is the start of the game
  updateBackground(message.phase);
  if (message.phase === 'quiet' && isNew) {
    prepareGameStart();
    referee = pickReferee({ preferInstalled: true });
    wakeReferee(referee);
  }
  const call = CALLS[message.phase];
  if (!call || !isNew) {
    if (joining || !call) sticksDown = null;
    return;
  }
  if (!referee) referee = pickReferee({ preferInstalled: true });
  if (message.phase === 'sticks_down') {
    sticksDown = { atMs: performance.now(), seq: State.network.updateSeq };
    sticksUpSpoken = false;
  }
  if (message.phase !== 'sticks_up' || !sticksUpSpoken) callOut(message.phase);
  if (message.phase === 'ready_call') scheduleSticksUp();
  if (message.phase === 'sticks_up') {
    referee = null;
    sticksDown = null;
    sticksUpSpoken = false;
  }
}

/** The box's content: { title, lines, isCall, withButton }, null for no box. */
function boxContent() {
  const { t } = I18N;
  const startup = State.startup;
  if (!startup) return performance.now() < sticksUpUntilMs ? { title: t(CALLS.sticks_up), lines: [], isCall: true } : null;
  const { phase } = startup;
  if (CALLS[phase]) return { title: t(CALLS[phase]), lines: [], isCall: true };
  if (phase === 'waiting') return { title: t('Waiting for all players…'), lines: [] };

  const lines = [];
  let title;
  let withButton = false;
  if (READY_QUESTIONS[phase]) {
    title = t(READY_QUESTIONS[phase], { team: State.teamNames[phase === 'ready_0' ? 0 : 1] });
    withButton = isAskedReady();
    if (withButton) {
      lines.push(t(State.isTouchDevice ? 'Tap the right side of the pitch or the button.' : 'Click, press Space or use the button.'));
    } else if (startup.waiting_for.length > 0) {
      const names = startup.waiting_for.map((id) => I18N.playerName(State.humanNames[id])).filter(Boolean);
      if (names.length) lines.push(t('Waiting for {names}', { names: names.join(', ') }));
    }
  } else if (isChoosingPosition()) {
    title = t(POSITION_TEXTS[phase]);
    lines.push(t(State.isTouchDevice
      ? 'Move left and right with the joystick, then tap the right side of the pitch to confirm.'
      : 'Move left and right, then click or press Space to confirm.'));
    lines.push(t(startup.choosing[State.localPlayerId] ? 'Green: you can start here.' : 'Red: you cannot start here.'));
  } else {
    title = t(WAITING_TEXTS[phase]);
    const role = startup.roles[State.localPlayerId];
    if (ROLE_TEXTS[role]) lines.push(t(ROLE_TEXTS[role]));
    else if (phase === 'offensive' && role === 'remaining') lines.push(t('You are next.'));
    else if (role) lines.push(t('Your position is set.'));
  }
  if (startup.seconds_left !== null) lines.push(t('{seconds} s left', { seconds: startup.seconds_left }));
  return { title, lines, isCall: false, withButton };
}

/** The scorebug is still at zero during the line-up, and would hide players at the upper sideline. */
function updateScorebug() {
  const scorebug = document.querySelector('.game-ui .scorebug');
  const visibility = State.startup ? 'hidden' : '';
  if (scorebug && scorebug.style.visibility !== visibility) scorebug.style.visibility = visibility;
}

/** Bring the box up to date. Called on every frame; touches the page only when something changed. */
export function updateStartupBox() {
  updateScorebug();
  const content = boxContent();
  const text = JSON.stringify(content);
  if (text === shownText) return;
  shownText = text;
  if (!content) {
    if (box) box.hidden = true;
    return;
  }
  if (!box) {
    box = document.createElement('div');
    box.id = 'startupBox';
    box.style.cssText = BOX_STYLE;
    const texts = document.createElement('div');
    texts.className = 'startup-texts';
    const button = document.createElement('button');
    button.id = 'startupReadyButton';
    button.style.cssText = BUTTON_STYLE;
    I18N.mark(button, { text: "I'm ready!" });
    onActivate(button, sendReady);
    box.append(texts, button);
    document.body.appendChild(box);
  }
  const title = document.createElement('div');
  title.style.cssText = content.isCall ? CALL_STYLE : TITLE_STYLE;
  if (!content.isCall && content.title.length > 60) title.style.fontSize = '1em';
  title.textContent = content.title;
  const rows = content.lines.map((line) => {
    const row = document.createElement('div');
    row.textContent = line;
    return row;
  });
  box.querySelector('.startup-texts').replaceChildren(title, ...rows);
  box.querySelector('button').hidden = !content.withButton;
  box.querySelector('button').style.display = content.withButton ? '' : 'none';
  box.hidden = false;
}
