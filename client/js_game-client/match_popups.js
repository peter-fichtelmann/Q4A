// The two white boxes that see a match out: the catch-review box, up while the
// server holds the game on a flag catch, and the game over box that follows it.
//
// The server freezes the match for `flag_catch_continue_timer_total` game seconds
// when a seeker catches the flag runner (flag_runner_logic.resolve_flag_catch) and
// counts `flag_catch_continue_timer` down to zero. This module reads that countdown
// out of the state and stages the message off it:
//
//   full .. half   "was it a good catch?" with the slow motion replay (match_replay.js); the
//                  verdict waits for the end of the replay, should that take longer
//   half .. zero   the verdict, then either a real-seconds "get ready" countdown to
//                  the overtime resume, or the final score
//   zero           `is_game_over` puts the game over box up instead, or overtime resumes
//
// Overtime ends with a goal that reaches the set score; the game over box then comes up
// without a review box before it. It shows the slow motion replay of that goal first and the
// final score after it.
//
// Built in JS with inline styles like the rest of the game-page chrome (fullscreen,
// player switch, mute buttons). The match state arrives as an argument; State is only
// read for the team names. None of the imports (Config to convert the overtime countdown
// to real seconds, network.js's returnToLobby for a button of the game over box, audio.js's
// speak for the spoken verdict, ...) reaches back here, so no cycle.

import { Config } from './config.js';
import { State } from './state.js';
import { leaveGame, returnToLobby } from './network.js';
import { onActivate } from './utils.js';
import { speak } from './audio.js';
import { statsButton } from './match_stats.js';
import { runReplay, closeReplay, isReplayPlaying } from './match_replay.js';

let reviewBox = null;
let gameOverBox = null;
// The verdict is spoken once per catch review.
let verdictSpoken = false;
// Game over is spoken once, either with the catch verdict or when the game over box comes up.
let gameOverSpoken = false;

const BOX_MAX_WIDTH = 'min(560px, 80vw)';
// Slightly transparent white, centred over the pitch. It only ever shows while
// play is stopped, so covering the middle costs nothing.
const BOX_STYLE = 'position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); '
  + 'z-index: 1100; max-width: ' + BOX_MAX_WIDTH + '; padding: 18px 26px; '
  + 'background: rgba(255,255,255,0.82); color: #14181f; '
  + 'border: 1px solid rgba(255,255,255,0.9); border-radius: 12px; '
  + 'box-shadow: 0 6px 24px rgba(0,0,0,0.35); '
  + 'font-family: sans-serif; font-size: 18px; line-height: 1.45; text-align: center; '
  + 'pointer-events: none; user-select: none;';

// Width of a box while it shows a replay: as large as text and picture fit the window.
const REPLAY_BOX_WIDTH = 'min(720px, 86vw, 100vh)';
// The game over box stays wide in a low window (phone), so that its buttons fit in one row. There the
// picture (16:9) gets narrower instead: 170px are the text, the buttons and the padding.
const GAME_OVER_BOX_WIDTH = 'min(720px, 86vw)';
const GAME_OVER_REPLAY_WIDTH = 'max(200px, calc((100vh - 170px) * 16 / 9))';

// Dark on the white box, and the one thing in either popup that takes clicks back
// (the boxes themselves let them through to the pitch).
const LOBBY_BUTTON_STYLE = 'margin-top: 16px; pointer-events: auto; cursor: pointer; '
  + 'padding: 8px 18px; font-family: inherit; font-size: 16px; '
  + 'background: rgba(20,24,31,0.9); color: #ffffff; '
  + 'border: 1px solid rgba(20,24,31,0.35); border-radius: 8px; '
  + 'transition: all 0.2s ease; user-select: none; touch-action: manipulation;';

// The "get ready" block ahead of the overtime resume: a small label over a large,
// bold number so it reads at a glance while players reposition.
const COUNTDOWN_LABEL_STYLE = 'margin-top: 14px; font-size: 14px; letter-spacing: 1px; '
  + 'text-transform: uppercase; opacity: 0.75;';
const COUNTDOWN_NUMBER_STYLE = 'font-size: 64px; font-weight: 800; line-height: 1.1;';

/** Opens the replay room (client/replay/) for the game that just ended. */
function watchReplay() {
  leaveGame();
  window.location.href = `/replay?room=${encodeURIComponent(State.roomId)}`;
}

/** Ask for the room of the rematch; the first one to ask opens it (LobbyManager.rematch in main.py). */
function askForRematch() {
  const socket = State.gameSocket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'rematch' }));
}

/** A button of the game over box, without its text. */
function boxButton(id, onClick) {
  const button = document.createElement('button');
  button.id = id;
  button.style.cssText = LOBBY_BUTTON_STYLE;
  button.addEventListener('mouseenter', () => { button.style.transform = 'scale(1.05)'; });
  button.addEventListener('mouseleave', () => { button.style.transform = 'scale(1)'; });
  onActivate(button, onClick);
  return button;
}

// The text sits in its own child so `setLines` can rebuild it without taking the
// buttons or the countdown (siblings) with it.
function ensureBox(existing, id, { withExitButtons = false, withCountdown = false, withReplay = false } = {}) {
  if (existing) return existing;
  const box = document.createElement('div');
  box.id = id;
  box.style.cssText = BOX_STYLE;
  box.hidden = true;
  const lines = document.createElement('div');
  lines.className = 'popup-lines';
  box.appendChild(lines);
  if (withReplay) {
    const slot = document.createElement('div');
    slot.className = 'popup-replay';
    box.appendChild(slot);
  }
  if (withCountdown) {
    const label = document.createElement('div');
    label.className = 'popup-countdown-label';
    I18N.mark(label, { text: 'Get ready!' });
    label.style.cssText = COUNTDOWN_LABEL_STYLE;
    label.hidden = true;
    const number = document.createElement('div');
    number.className = 'popup-countdown-number';
    number.style.cssText = COUNTDOWN_NUMBER_STYLE;
    number.hidden = true;
    box.appendChild(label);
    box.appendChild(number);
  }
  if (withExitButtons) {
    const row = document.createElement('div');
    row.style.cssText = 'display: flex; flex-wrap: wrap; justify-content: center; column-gap: 12px;';
    if (!State.isTutorial) {
      const rematchButton = boxButton('rematchButton', askForRematch);
      row.appendChild(rematchButton);
    }
    if (!State.isTutorial) row.appendChild(statsButton(LOBBY_BUTTON_STYLE));
    if (State.hasReplay) {
      const replayButton = boxButton('watchReplayButton', watchReplay);
      I18N.mark(replayButton, { text: 'Watch replay' });
      row.appendChild(replayButton);
    }
    const exitButton = boxButton('returnToLobbyButton', returnToLobby);
    I18N.mark(exitButton, { text: 'Return to lobby' });
    row.appendChild(exitButton);
    box.appendChild(row);
  }
  document.body.appendChild(box);
  return box;
}

/** Put `lines` in the box, one per row, rebuilding only when the text changed. */
function setLines(box, lines) {
  const text = lines.join('\n');
  if (box.dataset.text === text) return;
  box.dataset.text = text;
  box.querySelector('.popup-lines').replaceChildren(...lines.map((line) => {
    const row = document.createElement('div');
    row.textContent = line;
    return row;
  }));
}

/**
 * A team's score, with a star after it when that team caught the flag.
 *
 * Exported because the scorebug carries the same star as the popups.
 */
export function teamScoreText(gameState, teamIndex) {
  const score = Number(gameState && gameState.score && gameState.score[teamIndex]) || 0;
  const caughtTeam = gameState ? gameState.flag_catched_team : null;
  return `${score}${caughtTeam === teamIndex ? '*' : ''}`;
}

/** `t`: translation function of the spoken language, see speak() in audio.js. */
function spokenFinalScore(gameState, t) {
  return t('Game over! Final score: {teamA} {scoreA}, {teamB} {scoreB}.', {
    teamA: State.teamNames[0],
    scoreA: teamScoreText(gameState, 0).replace('*', ''),
    teamB: State.teamNames[1],
    scoreB: teamScoreText(gameState, 1).replace('*', ''),
  });
}

function scoreLine(gameState) {
  return `${State.teamNames[0]} ${teamScoreText(gameState, 0)} - ${teamScoreText(gameState, 1)} ${State.teamNames[1]}`;
}

function finalScoreLine(gameState) {
  return I18N.t('Game over! The final score is {score}.', { score: scoreLine(gameState) });
}

/** The name of the team whose goal reached the set score. */
function setScoreTeam(gameState) {
  return State.teamNames[gameState.score[0] >= gameState.set_score ? 0 : 1];
}

/** Make room in the box for the replay in it, or none without one. */
function fitToReplay(box, width = REPLAY_BOX_WIDTH) {
  const hasReplay = box.querySelector('.popup-replay').childElementCount > 0;
  box.style.width = hasReplay ? width : '';
  box.style.maxWidth = hasReplay ? 'none' : BOX_MAX_WIDTH;
}

/** The replay of the goal that ended the overtime, if there is one, then the final score. */
function updateGameOverBox(gameState) {
  gameOverBox.hidden = false; // the replay measures its canvas
  const rematchButton = gameOverBox.querySelector('#rematchButton');
  const waiting = String(State.rematchAvailable);
  if (rematchButton && rematchButton.dataset.waiting !== waiting) {
    rematchButton.dataset.waiting = waiting;
    I18N.mark(rematchButton, { text: State.rematchAvailable ? 'Join rematch' : 'Rematch' });
  }
  const replayRunning = runReplay('goal', gameOverBox.querySelector('.popup-replay'));
  if (replayRunning) {
    setLines(gameOverBox, [I18N.t('{team} reached the set score with this goal!', { team: setScoreTeam(gameState) })]);
  } else {
    closeReplay('goal');
    if (!gameOverSpoken) {
      gameOverSpoken = true;
      speak((t) => spokenFinalScore(gameState, t));
    }
    setLines(gameOverBox, [finalScoreLine(gameState)]);
  }
  fitToReplay(gameOverBox, GAME_OVER_BOX_WIDTH);
}

/** Stage both boxes for the current state. Safe to call on every frame. */
export function updateMatchPopups(gameState) {
  reviewBox = ensureBox(reviewBox, 'flagCatchReviewBox', { withCountdown: true, withReplay: true });
  if (!gameOverBox) {
    gameOverBox = ensureBox(gameOverBox, 'gameOverBox', { withExitButtons: true, withReplay: true });
    gameOverBox.querySelector('.popup-replay').style.cssText = `max-width: ${GAME_OVER_REPLAY_WIDTH}; margin: 0 auto;`;
  }
  if (!gameState) return;

  const caughtTeam = gameState.flag_catched_team;
  const hasCatch = caughtTeam === 0 || caughtTeam === 1;
  // A replay that is late (slow device) is still shown to its end.
  const isGameOver = gameState.is_game_over === true && !isReplayPlaying('catch');

  if (isGameOver) {
    updateGameOverBox(gameState);
  } else {
    gameOverBox.hidden = true;
  }

  // Only up while the server actually has the match stopped on a catch: in overtime
  // play resumes with `flag_catched_team` still set (the star has to stay), and the
  // game over box takes over once the countdown has run out.
  if (!hasCatch || gameState.is_game_live !== false || isGameOver) {
    reviewBox.hidden = true;
    verdictSpoken = false;
    closeReplay('catch');
    return;
  }

  const total = Number(gameState.flag_catch_continue_timer_total) || 0;
  const remaining = Math.max(0, Number(gameState.flag_catch_continue_timer) || 0);
  const half = total / 2;
  const ratio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;

  const lines = [I18N.t('The flag was caught by {team}, but was it a good catch?', { team: State.teamNames[caughtTeam] })];
  reviewBox.hidden = false; // the replay measures its canvas
  const replayRunning = runReplay('catch', reviewBox.querySelector('.popup-replay'), remaining / ratio);
  const isVerdict = total > 0 && remaining <= half && !replayRunning;
  // The verdict needs the room, above all on a phone.
  if (isVerdict) closeReplay('catch');
  fitToReplay(reviewBox);

  // Real seconds left until play resumes, so it counts down one whole number per
  // real second regardless of how fast the game clock itself runs.
  let countdownSeconds = null;
  if (isVerdict) {
    lines.push(I18N.t('The catch is good!'));
    if (!verdictSpoken) {
      verdictSpoken = true;
      if (gameState.is_overtime) {
        speak((t) => `${t('The catch is good!')} ${t('Continuing to overtime.')}`);
      } else {
        gameOverSpoken = true;
        speak((t) => `${t('The catch is good!')} ${spokenFinalScore(gameState, t)}`);
      }
    }
    if (gameState.is_overtime) {
      const setScore = (gameState.set_score === null || gameState.set_score === undefined)
        ? '-' : gameState.set_score;
      lines.push(I18N.t('Continuing to overtime. Set score is {setScore}. Current score is {score}.',
        { setScore, score: scoreLine(gameState) }));
      countdownSeconds = Math.max(1, Math.ceil(remaining / ratio));
    } else {
      lines.push(finalScoreLine(gameState));
    }
  }

  setLines(reviewBox, lines);
  const countdownLabel = reviewBox.querySelector('.popup-countdown-label');
  const countdownNumber = reviewBox.querySelector('.popup-countdown-number');
  if (countdownLabel && countdownNumber) {
    const showCountdown = countdownSeconds !== null;
    countdownLabel.hidden = !showCountdown;
    countdownNumber.hidden = !showCountdown;
    if (showCountdown) countdownNumber.textContent = String(countdownSeconds);
  }
}
