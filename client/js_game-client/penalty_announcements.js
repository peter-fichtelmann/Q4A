// Referee calls from the server (PenaltyLogic.announcements).
//
// `penalty_turnover` (delay of game, stalled volleyball, third dodgeball interference,
// illegal reset): the rule is drawn at the spot where it happened, in the stalled-countdown
// style, and a voice says "<rule> - <players> back to hoops, <balls> turnover". Both use the
// chosen language (I18N).
// `reset` (first legal reset of a drive): drawn and said as "Reset used".
// `delay_of_game_warning`: the same for the warning before the first such turnover.
// `inbounding` (volleyball out of bounds): the voice calls the inbounding team.

import { Config } from './config.js';
import { State } from './state.js';
import { speak } from './audio.js';

const RULE_LABELS = {
  delay_of_game: 'Delay of game',
  stalled_volleyball: 'Stalled volleyball',
  third_dodgeball_interference: 'Third dodgeball interference',
  illegal_reset: 'Illegal reset',
};

// Real-time ms the label stays fully visible, then how long it takes to fade out.
const LABEL_HOLD_MS = 2000;
const LABEL_FADE_MS = 500;

// Labels on screen: { label, x, y (pitch metres), startMs }.
const active = [];

function nowMs() {
  return (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
}

/** English name of a rule, a key for I18N.t(). */
export function ruleLabel(rule) {
  return RULE_LABELS[rule] || String(rule || 'Penalty').replace(/_/g, ' ');
}

/** "volleyball", "volleyball and dodgeball", "volleyball and two dodgeballs", ... in the language of `t`. */
function countPhrase(items, t) {
  const counts = {};
  for (const item of items || []) counts[item] = (counts[item] || 0) + 1;
  const numberWords = ['', '', 'two', 'three'];
  const parts = Object.entries(counts).map(([type, n]) => t(n === 1 ? type : `${numberWords[n] || n} ${type}s`));
  if (parts.length <= 1) return parts.join('');
  return t('{list} and {last}', { list: parts.slice(0, -1).join(', '), last: parts[parts.length - 1] });
}

/** Handle a `penalty_turnover` message from the server. */
export function handlePenaltyTurnover(message) {
  const label = ruleLabel(message.rule);
  active.push({ label: I18N.t(label), x: Number(message.x) || 0, y: Number(message.y) || 0, startMs: nowMs() });
  speak((t) => {
    const calls = [];
    const players = countPhrase(message.back_to_hoops, t);
    if (players) calls.push(t('{players} back to hoops', { players }));
    const balls = countPhrase(message.balls, t);
    calls.push(balls ? t('{balls} turnover', { balls }) : t('turnover'));
    return `${t(label)} - ${calls.join(', ')}`;
  });
}

/** Take the labels off the screen (replay room: after a jump). */
export function clearAnnouncements() {
  active.length = 0;
}

/** Handle a `reset` message: the first legal reset of a drive. */
export function handleReset(message) {
  active.push({ label: I18N.t('Reset used'), x: Number(message.x) || 0, y: Number(message.y) || 0, startMs: nowMs() });
  speak((t) => t('Reset used'));
}

/** Handle a `delay_of_game_warning` message: next time the volleyball goes to the other team. */
export function handleDelayWarning(message) {
  active.push({ label: I18N.t('Warning: delay of game'), x: Number(message.x) || 0, y: Number(message.y) || 0, startMs: nowMs() });
  const team = State.teamNames[message.team];
  speak((t) => t('Warning for {team}: delay of game', { team }));
}

/** Handle an `inbounding` message: the volleyball went out of bounds. */
export function handleInbounding(message) {
  const team = State.teamNames[message.team];
  if (team) speak((t) => t('Inbounding {team}', { team }));
}

/**
 * Draw the labels of recent referee calls (penalty turnovers, reset used, warnings) at the spots where they happened.
 * worldToScreen(x, y) maps pitch metres to canvas pixels; xScale (pixels per metre) sets the text size.
 */
export function drawPenaltyAnnouncements(ctx, worldToScreen, xScale) {
  const now = nowMs();
  for (let i = active.length - 1; i >= 0; i--) {
    if (now - active[i].startMs > LABEL_HOLD_MS + LABEL_FADE_MS) active.splice(i, 1);
  }
  if (active.length === 0) return;
  // same font as drawStalledCountdown in rendering.js
  const fontPx = Math.max(12, xScale * 1.1);
  ctx.save();
  ctx.font = `bold ${fontPx}px sans-serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineWidth = Math.max(2, fontPx * 0.15);
  ctx.strokeStyle = 'rgba(0, 0, 0, 0.75)';
  ctx.fillStyle = '#ffffff';
  for (const announcement of active) {
    const age = now - announcement.startMs;
    ctx.globalAlpha = age <= LABEL_HOLD_MS ? 1 : Math.max(0, 1 - (age - LABEL_HOLD_MS) / LABEL_FADE_MS);
    const pos = worldToScreen(announcement.x, announcement.y);
    // above the spot, where the stalled countdown sits above the volleyball
    const cy = pos.y - Math.max(10, Config.VOLLEYBALL_RADIUS * xScale * 4) - fontPx * 0.5;
    // keep the text inside the canvas near the side lines
    const halfWidth = ctx.measureText(announcement.label).width / 2;
    const cx = Math.min(Math.max(pos.x, halfWidth + 4), Config.CANVAS_WIDTH - halfWidth - 4);
    ctx.strokeText(announcement.label, cx, Math.max(fontPx, cy));
    ctx.fillText(announcement.label, cx, Math.max(fontPx, cy));
  }
  ctx.restore();
}
