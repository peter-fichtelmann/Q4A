// The slow motion replays in the white boxes of match_popups.js, in the 3D broadcast picture:
//
//   'catch'  the last moments before a flag catch, zoomed in on the seeker and the flag runner,
//            in the catch-review box, which holds the verdict back until the replay is over
//   'goal'   the last moments before the goal that ended the overtime, zoomed in on the ball and
//            the hoop, in the game over box, which holds the final score back
//
// The play is recorded from the states the server sends anyway, while seekers and flag runner are
// on the pitch and in overtime, so the replay is the same in both views and the server knows
// nothing of it. The one of a catch has to fit into the pause the server makes
// (Config.FLAG_CATCH_CONTINUE_TIMER_REAL_SECONDS in config.py); without enough time left, without
// a recording (page opened after the catch or goal) or without WebGL there is no replay.

import { Config } from './config.js';
import { State } from './state.js';
import { isVolleyball } from './palette.js';

// --- Tuning -------------------------------------------------------------------------------
const CLIP_SECONDS = 2;      // real seconds of play shown before the catch or goal
const SPEED = 0.25;          // of the speed they were played at
const HOLD_SECONDS = 1;      // the picture stands still at the end for this long
// ------------------------------------------------------------------------------------------
const LEAD_IN_SECONDS = 0.6; // recorded before that, for figures that are already running at the start
const MAX_FRAME_SECONDS = 0.1; // a stutter pauses the replay instead of skipping a part of it
const GOAL_LOAD_SECONDS = 6; // the final score waits this long at most for the 3D files to arrive

const CANVAS_STYLE = 'display: block; width: 100%; aspect-ratio: 16 / 9; margin-top: 12px; '
  + 'border-radius: 8px; background: #a9bccb;';

let frames = [];       // the last states with seekers and flag runner on the pitch, or in overtime
let clip = null;       // the recording that ended with a catch or goal; null while the match runs
let phase = 'idle';    // of the replay of `clip`: 'idle' | 'loading' | 'playing' | 'done'
let modulePromise = null;
let preloaded = false;  // the module was asked for ahead of the catch
let loadingSinceMs = 0;
let replayModule = null; // broadcast/replay.js, once it is loaded
let replay = null;
let canvas = null;
let elapsed = 0;       // s the replay has been running
let lastMs = null;

function loadModule() {
  if (!modulePromise) {
    modulePromise = import('./broadcast/replay.js').then((module) => { replayModule = module; });
    // Tried again at the catch or goal if this was only a bad moment.
    modulePromise.catch((err) => { console.warn('Replay unavailable', err); modulePromise = null; });
  }
  return modulePromise;
}

/** Positions are replaced, never changed, when a state comes in, so shallow copies are enough. */
function copyEntities(entities) {
  const copies = {};
  for (const id in entities) copies[id] = { ...entities[id] };
  return copies;
}

function snapshot(gs) {
  return { players: copyEntities(gs.players), balls: copyEntities(gs.balls), flag_runner: { ...gs.flag_runner } };
}

function tickSeconds() {
  return (Number(State.network.tickSeconds) || 0.15) / (Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1);
}

/** The seeker who caught: of the catching team, the one closest to the flag runner. */
function findCatcher(frame, team) {
  let best = null; let bestDistance = Infinity;
  for (const [id, player] of Object.entries(frame.players)) {
    if (player.team !== team || String(player.role).toLowerCase() !== 'seeker') continue;
    const distance = Math.hypot(player.position.x - frame.flag_runner.position.x, player.position.y - frame.flag_runner.position.y);
    if (distance < bestDistance) { bestDistance = distance; best = id; }
  }
  return best;
}

/** The recorded frames as the replay of a catch, or null without a seeker. */
function catchClip(gs) {
  const seekerId = findCatcher(frames[frames.length - 1], gs.flag_catched_team);
  if (seekerId === null) return null;
  return { kind: 'catch', frames, tickSeconds: tickSeconds(), seekerId, hoops: gs.hoops };
}

/** The recorded frames as the replay of the goal that ended the overtime, or null without a ball. */
function goalClip(gs) {
  const last = frames[frames.length - 1];
  const ballId = Object.keys(last.balls).find((id) => isVolleyball(last.balls[id]));
  if (ballId === undefined || frames.length < 2) return null;
  // In the state with the goal the ball is dead already and taken from who carried it through.
  // Only the positions of it are wanted.
  const before = frames[frames.length - 2];
  for (const kind of ['players', 'balls']) {
    for (const id in last[kind]) last[kind][id] = { ...before[kind][id], position: last[kind][id].position };
  }
  const ball = last.balls[ballId].position;
  let hoopId = null; let bestDistance = Infinity;
  for (const id in gs.hoops) {
    const { x, y } = gs.hoops[id].position;
    const distance = Math.hypot(x - ball.x, y - ball.y);
    if (distance < bestDistance) { bestDistance = distance; hoopId = id; }
  }
  return hoopId === null ? null : { kind: 'goal', frames, tickSeconds: tickSeconds(), ballId, hoopId, hoops: gs.hoops };
}

/** Record the state that just came in. Call after every state update. */
export function recordState() {
  const gs = State.gameState;
  // The tutorial goes on right after a catch, without a review box.
  if (!gs || State.isTutorial) return;
  if (gs.is_game_live === false) {
    if (clip || frames.length === 0) return;
    // The first state after a catch still carries where seeker and flag runner were.
    frames.push(snapshot(gs));
    // The match is over right with a goal in overtime, but only after a pause with a catch.
    if (gs.is_game_over) clip = goalClip(gs);
    else if (gs.flag_catched_team === 0 || gs.flag_catched_team === 1) clip = catchClip(gs);
    frames = [];
    return;
  }
  if (clip) { closeReplay(); clip = null; phase = 'idle'; }
  const flagOn = !!(gs.flag_runner && gs.flag_runner_on_pitch);
  if (!flagOn && !gs.is_overtime) { frames = []; return; }
  // The flag runner comes on a while before the seekers: time to load, also for top-down players.
  if (!preloaded) { preloaded = true; loadModule().catch(() => {}); }
  if (!gs.is_overtime && !gs.seeker_on_pitch) { frames = []; return; }
  frames.push(snapshot(gs));
  const wanted = Math.ceil((CLIP_SECONDS + LEAD_IN_SECONDS) / tickSeconds());
  if (frames.length > wanted) frames.splice(0, frames.length - wanted);
}

function start(host) {
  canvas = document.createElement('canvas');
  canvas.id = 'replayCanvas';
  canvas.style.cssText = CANVAS_STYLE;
  host.appendChild(canvas);
  try {
    const recorded = (clip.frames.length - 1) * clip.tickSeconds;
    replay = replayModule.createReplay(canvas, clip, recorded - CLIP_SECONDS);
    elapsed = 0;
    lastMs = null;
    phase = 'playing';
    State.view.replaying = true;
  } catch (err) {
    console.warn('Replay unavailable', err);
    closeReplay();
  }
}

/**
 * Play the replay of the current catch or goal (`kind`), one frame per call, on a canvas in
 * `host`. `secondsLeft`: real seconds until the server ends the pause, Infinity if it does not.
 * Returns whether it is still running, i.e. whether the verdict or final score has to wait; the
 * last picture stays up until closeReplay().
 */
export function runReplay(kind, host, secondsLeft = Infinity) {
  if (!clip || clip.kind !== kind || phase === 'done') return false;
  if (phase === 'idle') {
    phase = 'loading';
    loadingSinceMs = performance.now();
    if (!replayModule) loadModule().catch(() => { if (phase === 'loading') phase = 'done'; });
  }
  if (phase === 'loading') {
    if (secondsLeft < CLIP_SECONDS / SPEED + HOLD_SECONDS) { phase = 'done'; return false; }
    if (!replayModule) {
      if (kind === 'goal' && performance.now() - loadingSinceMs > GOAL_LOAD_SECONDS * 1000) phase = 'done';
      return phase === 'loading';
    }
    start(host);
    if (phase !== 'playing') return false;
  }
  const nowMs = performance.now();
  const dt = (lastMs === null || State.paused) ? 0 : Math.min(MAX_FRAME_SECONDS, (nowMs - lastMs) / 1000);
  elapsed += dt;
  replay.draw(elapsed * SPEED, dt);
  // The first picture takes long (textures, shaders): the clock starts when it is up.
  lastMs = lastMs === null ? performance.now() : nowMs;
  if (elapsed >= replay.seconds / SPEED + HOLD_SECONDS) {
    phase = 'done';
    State.view.replaying = false;
  }
  return phase === 'playing';
}

/** Whether the replay of a catch or goal (`kind`) is on screen and not over yet. */
export function isReplayPlaying(kind) {
  return phase === 'playing' && clip !== null && clip.kind === kind;
}

/** Take the replay off the screen, with `kind` only one of that kind. Safe to call at any time. */
export function closeReplay(kind = null) {
  if (kind !== null && clip && clip.kind !== kind) return;
  if (phase !== 'idle') phase = 'done';
  State.view.replaying = false;
  if (replay) { replay.dispose(); replay = null; }
  if (canvas) { canvas.remove(); canvas = null; }
}
