// Whose eyes the player camera looks through (view.js, broadcast/player_camera.js): the steered
// player, or for a spectator one they can change with the switch buttons (Q/E, player_switch.js).

import { State } from './state.js';
import { isVolleyball, roleName, teamLetter } from './palette.js';

// Like ROLE_CYCLE in player_switch.py.
const ROLE_CYCLE = ['chaser', 'keeper', 'beater', 'seeker'];

function isOnPitch(player) {
  return !!player && (roleName(player) !== 'seeker' || !!State.gameState.seeker_on_pitch);
}

function nearestToVolleyball(players) {
  const ball = Object.values(State.gameState.balls || {}).find(isVolleyball);
  if (!ball) return players[0] || null;
  let best = null; let bestDistance = Infinity;
  for (const player of players) {
    const distance = Math.hypot(player.position.x - ball.position.x, player.position.y - ball.position.y);
    if (distance < bestDistance) { bestDistance = distance; best = player; }
  }
  return best;
}

/**
 * Id of the player to look through, or null without players. A spectator stays with the player
 * who was closest to the volleyball when the view was switched on (State.view.followId null).
 */
export function followedPlayerId() {
  const players = (State.gameState && State.gameState.players) || {};
  const view = State.view;
  if (State.localPlayerId && players[State.localPlayerId]) view.followId = State.localPlayerId;
  else if (!view.followId || !isOnPitch(players[view.followId])) {
    const nearest = nearestToVolleyball(Object.values(players).filter(isOnPitch));
    view.followId = nearest ? nearest.id : null;
  }
  return view.followId;
}

/**
 * Let a spectator look through another player. samePosition: the next one at the same position,
 * those of both teams in turn; otherwise the one of the same team closest to the volleyball at
 * the next position. Returns whether there was one.
 */
export function followNext(samePosition) {
  const id = followedPlayerId();
  if (!id) return false;
  const players = Object.values(State.gameState.players).filter(isOnPitch);
  const current = State.gameState.players[id];
  const role = roleName(current);
  const team = teamLetter(current.team);
  let next = null;
  if (samePosition) {
    const same = players.filter((p) => roleName(p) === role);
    const ordered = ['A', 'B'].flatMap((letter) => same.filter((p) => teamLetter(p.team) === letter));
    next = ordered[(ordered.indexOf(current) + 1) % ordered.length];
  } else {
    const start = ROLE_CYCLE.indexOf(role);
    for (let i = 1; i < ROLE_CYCLE.length && !next; i++) {
      const wanted = ROLE_CYCLE[(start + i) % ROLE_CYCLE.length];
      next = nearestToVolleyball(players.filter((p) => roleName(p) === wanted && teamLetter(p.team) === team));
    }
  }
  if (!next || next === current) return false;
  State.view.followId = next.id;
  return true;
}
