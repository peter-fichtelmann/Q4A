// Short vibrations of a phone when something happens to the steered player: knocked out, tackled, or
// a goal of their team. Not every browser can do it (iPhones cannot).

const STORAGE_KEY = 'q4a_vibration';
// Milliseconds of vibration and, in between, of rest.
const PATTERNS = { knockout: [120], tackled: [40], goal: [60, 60, 60] };

let enabled = true;
try { enabled = localStorage.getItem(STORAGE_KEY) !== 'off'; } catch (e) {}

// The steered player as of the last state: { id, isKnockedOut, isTackled, teamScore }.
let last = null;

/** Whether there is anything to switch on or off on this device. */
export function canVibrate(isTouchDevice) {
  return isTouchDevice && typeof navigator.vibrate === 'function';
}

export function isVibrationOn() {
  return enabled;
}

export function setVibration(on) {
  enabled = on;
  try { localStorage.setItem(STORAGE_KEY, on ? 'on' : 'off'); } catch (e) {}
  if (on) vibrate('tackled');
}

function vibrate(kind) {
  if (enabled && typeof navigator.vibrate === 'function') navigator.vibrate(PATTERNS[kind]);
}

/** Compare a new state with the last one. After a player switch there is nothing to compare. */
export function noteState(gameState, playerId) {
  const player = gameState && gameState.players && gameState.players[playerId];
  if (!player) { last = null; return; }
  const now = {
    id: playerId,
    isKnockedOut: Boolean(player.is_knocked_out),
    isTackled: Boolean(player.is_tackled),
    teamScore: gameState.score ? gameState.score[player.team] : 0,
  };
  if (last && last.id === playerId) {
    if (now.isKnockedOut && !last.isKnockedOut) vibrate('knockout');
    else if (now.teamScore > last.teamScore) vibrate('goal');
    else if (now.isTackled && !last.isTackled) vibrate('tackled');
  }
  last = now;
}
