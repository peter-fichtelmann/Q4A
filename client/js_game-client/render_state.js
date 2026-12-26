// The game state as it is drawn this frame: a copy of the last server state with
// every moving entity predicted ahead to now. The broadcast view asks for the copy only
// and predicts by itself (broadcast/smoothing.js).

import { Config } from './config.js';
import { State } from './state.js';

/** A copy of an entity whose position can be changed, and to which attributes can be added. */
function copyEntity(entity) {
  const copy = { ...entity };
  if (entity.position) copy.position = { ...entity.position };
  if (entity.pos) copy.pos = { ...entity.pos };
  return copy;
}

function copyEntities(entityMap) {
  const copies = {};
  for (const id in entityMap) copies[id] = copyEntity(entityMap[id]);
  return copies;
}

/** Copies only what is changed for drawing: the moving entities with their positions. This runs in every frame. */
function copyForDrawing(gameState) {
  const copy = { ...gameState };
  if (gameState.players) copy.players = copyEntities(gameState.players);
  if (gameState.balls) copy.balls = copyEntities(gameState.balls);
  if (gameState.flag_runner) copy.flag_runner = copyEntity(gameState.flag_runner);
  return copy;
}

// Real seconds the renderer predicts ahead at most, a few server ticks: when updates
// stop (lag, or a stale update time) entities hold still instead of flying off.
const MAX_PREDICTION_SECONDS = 0.25;

/** Game seconds since the last server update (velocities are in m per game second). */
function getPredictionDeltaSeconds() {
  const tickSeconds = Number(State.network?.tickSeconds) || 0;
  const lastUpdateAtMs = Number(State.network?.lastUpdateAtMs) || 0;
  if (!tickSeconds || !lastUpdateAtMs) return 0;
  const nowMs = State.paused ? State.pausedAtMs : ((typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now());
  const realSeconds = Math.min(MAX_PREDICTION_SECONDS, Math.max(0, (nowMs - lastUpdateAtMs) / 1000));
  const ratio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;
  return realSeconds * ratio;
}

function extrapolateEntities(entityMap, deltaSeconds) {
  if (!entityMap) return;
  for (const entity of Object.values(entityMap)) {
    const position = entity.position || entity.pos;
    const velocity = entity.velocity || entity.vel;
    if (!position || !velocity) continue;
    const vx = Number(velocity.x) || 0;
    const vy = Number(velocity.y) || 0;
    position.x = (Number(position.x) || 0) + vx * deltaSeconds;
    position.y = (Number(position.y) || 0) + vy * deltaSeconds;
  }
}

/**
 * The state to draw this frame, or null before the first one arrived. The players, the balls and the flag
 * runner are copies, whose positions may be changed; everything else belongs to the server state.
 * predict: false leaves the positions as received (broadcast view).
 */
export function buildRenderableState({ predict = true } = {}) {
  const baseState = State.gameState;
  if (!baseState) return null;
  const renderState = copyForDrawing(baseState);
  // Nothing moves while the server holds the match on a flag catch, so predicting
  // ahead there would only drift entities away from where they stopped.
  const deltaSeconds = (!predict || baseState.is_game_live === false) ? 0 : getPredictionDeltaSeconds();
  if (deltaSeconds > 0) {
    extrapolateEntities(renderState.players, deltaSeconds);
    extrapolateEntities(renderState.balls, deltaSeconds);
    if (renderState.flag_runner) extrapolateEntities({ flag_runner: renderState.flag_runner }, deltaSeconds);
  }
  return renderState;
}
