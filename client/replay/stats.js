// The statistics in the replay room: the panel of the game (match_stats.js) with the numbers at the
// moment shown. The recording has them as changes, see `stats` in game_replay.py.

import { State } from '../js_game-client/state.js';
import { openStats, closeStats, isStatsOpen, handleMatchStats } from '../js_game-client/match_stats.js';

const UPDATE_MS = 250; // between two updates of the open panel, so that its buttons can be clicked while the replay runs

function merge(target, changes) {
  for (const [key, value] of Object.entries(changes)) {
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) merge(target[key] ??= {}, value);
    else target[key] = value;
  }
}

/** Returns a function giving the numbers in tick `frame`, as in a `match_stats` message. */
function createReader(changes) {
  let numbers = {};
  let read = 0; // entries of `changes` that `numbers` has
  return (frame) => {
    if (read > 0 && changes[read - 1].frame > frame) { numbers = {}; read = 0; }
    // the first ones also before their time
    while (read < changes.length && (read === 0 || changes[read].frame <= frame)) {
      const { frame: from, ...values } = changes[read++];
      merge(numbers, values);
    }
    return { teams: [numbers.teams[0], numbers.teams[1]], players: numbers.players, users: numbers.users };
  };
}

/** Returns { toggle, update }; update() is to be called on every frame. */
export function createReplayStats(recording, playback) {
  const numbersAt = createReader(recording.header.stats);
  let shownFrame = null;
  let shownAtMs = 0;
  let pausedAt = null; // position where opening the panel stopped the replay

  function show(nowMs) {
    shownFrame = Math.floor(playback.position);
    shownAtMs = nowMs;
    handleMatchStats(numbersAt(shownFrame));
  }

  /** The replay goes on where it was, unless the controls were used meanwhile. */
  function onClose() {
    if (pausedAt !== null && !playback.playing && playback.position === pausedAt) playback.playing = true;
    pausedAt = null;
  }

  function toggle() {
    if (isStatsOpen()) { closeStats(); return; }
    pausedAt = playback.playing ? playback.position : null;
    playback.playing = false;
    // the controls stay free: one can move through the game and watch the numbers change
    openStats({ request: () => show(performance.now()), onClose, bottomInset: State.bottomInset });
  }

  function update(nowMs) {
    if (isStatsOpen() && Math.floor(playback.position) !== shownFrame && nowMs - shownAtMs >= UPDATE_MS) show(nowMs);
  }

  return { toggle, update };
}
