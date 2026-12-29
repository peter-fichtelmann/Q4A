// The match statistics (core/match_stats.py): one panel with a tab for the teams, the players on the
// pitch and the users who steered them. Opened from the settings menu, the notice that the game is
// paused, and the game over box. The server sends the numbers only when asked, as `match_stats`; in the
// replay room they come from the recording (replay/stats.js).

import { State } from './state.js';
import { onActivate } from './utils.js';
import { getColors } from './palette.js';

const PANEL_STYLE = 'position: fixed; inset: 0; z-index: 2050; display: flex; align-items: center; '
  + 'justify-content: center; background: rgba(0,0,0,0.65); font-family: sans-serif; color: white;';
const CARD_STYLE = 'display: flex; flex-direction: column; width: min(640px, 96vw); height: min(720px, 94%); '
  + 'padding: 14px 18px; box-sizing: border-box; background: #1c2233; border: 2px solid rgba(255,255,255,0.25); '
  + 'border-radius: 12px; text-align: left; font-size: 15px; pointer-events: auto;';
const BUTTON_STYLE = 'padding: 8px 12px; font: inherit; color: white; background: #2f3b5c; '
  + 'border: 1px solid rgba(255,255,255,0.3); border-radius: 8px; cursor: pointer; touch-action: manipulation;';
// Room for the scroll bar, which covers the content on phones.
const VIEW_STYLE = 'overflow-y: auto; flex: 1; padding-right: 10px; color-scheme: dark;';
const SELECTED_BACKGROUND = '#5a6fae';

const TAB_LABELS = { teams: 'Teams', players: 'Players', users: 'Users' };

const VOLLEYBALL_ROLES = ['chaser', 'keeper'];
const ALL_ROLES = ['chaser', 'keeper', 'beater', 'seeker'];
// In the order shown. format: how to write the value; roles: whose statistic it is, for players and
// users; only: 'team' for one that players and users do not have, 'person' for the other way round.
const STATISTICS = [
  { key: 'goals', format: 'number', roles: VOLLEYBALL_ROLES },
  { key: 'catches', format: 'number', roles: ['seeker'] },
  { key: 'volleyball_possession', format: 'percent', roles: VOLLEYBALL_ROLES },
  { key: 'volleyball_throws', format: 'number', roles: VOLLEYBALL_ROLES },
  { key: 'volleyball_accuracy', format: 'percent', roles: VOLLEYBALL_ROLES },
  { key: 'dodgeball_control', format: 'percent', only: 'team' },
  { key: 'dodgeball_time', format: 'time', roles: ['beater'], only: 'person' },
  { key: 'dodgeball_throws', format: 'number', roles: ['beater'] },
  { key: 'knockouts', format: 'number', roles: ['beater'] },
  { key: 'dodgeball_accuracy', format: 'percent', roles: ['beater'] },
  { key: 'distance', format: 'metres', roles: ALL_ROLES },
  { key: 'tackles', format: 'number', roles: ALL_ROLES },
  { key: 'tackled', format: 'number', roles: ALL_ROLES },
  { key: 'flag_runner_time', format: 'time', roles: ['seeker'] },
];
const STATISTIC_LABELS = {
  goals: 'Goals',
  catches: 'Seeker catches',
  volleyball_possession: 'Volleyball possession',
  volleyball_throws: 'Volleyball throws',
  volleyball_accuracy: 'Volleyball accuracy',
  dodgeball_control: 'Dodgeball control',
  dodgeball_time: 'Time with a dodgeball',
  dodgeball_throws: 'Dodgeball throws',
  knockouts: 'Dodgeball knockouts',
  dodgeball_accuracy: 'Dodgeball accuracy',
  distance: 'Run distance',
  tackles: 'Tackles',
  tackled: 'Being tackled',
  flag_runner_time: 'Seeker time at the flag runner',
};
const STATISTIC_NOTES = {
  volleyball_possession: 'Of the time in which either team had the volleyball',
  volleyball_accuracy: 'Throws caught by a teammate or scored',
  dodgeball_control: 'Of the time in which either team had two dodgeballs',
  dodgeball_accuracy: 'Throws caught by a teammate or with a knockout',
  flag_runner_time: 'Game time within 2 m',
};

let panel = null;
let onClosed = null;
let stats = null;
let tab = 'teams';
// Selected player and user id.
const selected = { players: null, users: null };

function el(tag, style = '', text = undefined) {
  const node = document.createElement(tag);
  node.style.cssText = style;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(text, onClick, isSelected = false) {
  const node = el('button', BUTTON_STYLE, text);
  node.type = 'button';
  if (isSelected) node.style.background = SELECTED_BACKGROUND;
  // click only: the lists are scrolled by touch
  node.addEventListener('click', onClick);
  return node;
}

/** A value as text; a dash for a share of nothing, e.g. the accuracy without a throw. */
function valueText(value, format) {
  if (value === null || value === undefined) return '–';
  if (format === 'percent') return `${Math.round(value * 100)} %`;
  if (format === 'metres') return `${Math.round(value)} m`;
  if (format === 'time') return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`;
  return String(value);
}

function teamColor(team) {
  const colors = getColors();
  return team === 0 ? colors.teamA : colors.teamB;
}

/** Label of a statistic with its note below. */
function labelOf(key, style) {
  const label = el('div', style, I18N.t(STATISTIC_LABELS[key]));
  if (STATISTIC_NOTES[key]) label.appendChild(el('div', 'font-size: 11px; opacity: 0.7;', I18N.t(STATISTIC_NOTES[key])));
  return label;
}

/**
 * The values of both teams at their sides and one bar between them. Each team's part starts at its own
 * side and is as long as its share of the sum, so they meet nearer to the team with the lower value.
 * Without any value the bar stays empty.
 */
function teamBars(values, format) {
  const sum = values.reduce((total, value) => total + (value || 0), 0);
  const row = el('div', 'display: flex; align-items: center; gap: 8px;');
  const track = el('div', 'flex: 1; height: 14px; display: flex; gap: 2px; background: rgba(255,255,255,0.1);');
  const [left, right] = values.map((value, team) => {
    if (value > 0) {
      const bar = el('div', `width: ${(value / sum) * 100}%; background: ${teamColor(team)};`);
      bar.className = 'stats-bar';
      track.appendChild(bar);
    }
    return el('span', `width: 60px; flex: none; font-weight: bold; text-align: ${team === 0 ? 'right' : 'left'};`, valueText(value, format));
  });
  row.append(left, track, right);
  return row;
}

function teamsView() {
  const view = el('div', VIEW_STYLE);
  const names = el('div', 'display: flex; justify-content: space-between; gap: 12px; font-weight: bold; font-size: 17px;');
  for (const team of [0, 1]) names.appendChild(el('span', `color: ${teamColor(team)}; overflow-wrap: anywhere;`, State.teamNames[team]));
  view.appendChild(names);
  for (const { key, format, only } of STATISTICS) {
    if (only === 'person') continue;
    const values = stats.teams.map((team) => team[key]);
    const row = el('div', 'padding: 7px 0; border-top: 1px solid rgba(255,255,255,0.12);');
    row.dataset.stat = key;
    row.appendChild(labelOf(key, 'text-align: center; margin-bottom: 4px;'));
    row.appendChild(teamBars(values, format));
    view.appendChild(row);
  }
  return view;
}

/** "Chaser 2 (Ann)"; the name is the one of the human steering the player right now. */
function playerLabel(id, line) {
  const role = I18N.t(line.role);
  const label = `${role.charAt(0).toUpperCase()}${role.slice(1)}${line.number ? ` ${line.number}` : ''}`;
  const human = State.humanNames[id];
  return human ? `${label} (${I18N.playerName(human)})` : label;
}

const ROLE_ORDER = ['chaser', 'keeper', 'beater', 'seeker'];

/** [id, line] of the players or users of a team in the order of the list. */
function membersOf(kind, team) {
  const members = Object.entries(stats[kind]).filter(([, line]) => line.team === team);
  if (kind === 'players') {
    members.sort(([, a], [, b]) => ROLE_ORDER.indexOf(a.role) - ROLE_ORDER.indexOf(b.role) || (a.number || 0) - (b.number || 0));
  }
  return members;
}

/** The list of players or users, one column per team, and below it the numbers of the selected one. */
function peopleView(kind) {
  const lines = stats[kind];
  const view = el('div', VIEW_STYLE);
  if (Object.keys(lines).length === 0) {
    view.appendChild(el('p', '', I18N.t('Nobody has steered a player yet.')));
    return view;
  }
  if (!lines[selected[kind]]) {
    const own = kind === 'players' ? State.localPlayerId : State.connectionPlayerId;
    selected[kind] = lines[own] ? own : [...membersOf(kind, 0), ...membersOf(kind, 1)][0][0];
  }

  const columns = el('div', 'display: flex; gap: 12px;');
  for (const team of [0, 1]) {
    const column = el('div', 'flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px;');
    column.appendChild(el('strong', `color: ${teamColor(team)}; overflow-wrap: anywhere;`, State.teamNames[team]));
    for (const [id, line] of membersOf(kind, team)) {
      const isSelected = id === selected[kind];
      const entry = button(kind === 'players' ? playerLabel(id, line) : I18N.playerName(line.name), () => {
        selected[kind] = id;
        draw();
      }, isSelected);
      entry.style.cssText += `padding: 5px 10px; text-align: left; overflow-wrap: anywhere; border-left: 4px solid ${teamColor(team)};`;
      entry.setAttribute('aria-pressed', String(isSelected));
      column.appendChild(entry);
    }
    columns.appendChild(column);
  }
  view.appendChild(columns);

  const line = lines[selected[kind]];
  const roles = line.roles || [line.role];
  const table = el('div', 'margin-top: 12px;');
  table.id = 'statsOfPerson';
  for (const { key, format, roles: statRoles, only } of STATISTICS) {
    if (only === 'team' || !statRoles.some((role) => roles.includes(role))) continue;
    const row = el('div', 'display: flex; justify-content: space-between; gap: 12px; padding: 6px 0; border-top: 1px solid rgba(255,255,255,0.12);');
    row.dataset.stat = key;
    row.append(labelOf(key, ''), el('strong', 'white-space: nowrap;', valueText(line[key], format)));
    table.appendChild(row);
  }
  view.appendChild(table);
  return view;
}

function draw() {
  if (!panel) return;
  // a new list starts at the top, the same one stays where it was scrolled to
  const old = panel.querySelector('.stats-view');
  const scrollTop = old && old.dataset.tab === tab ? old.scrollTop : 0;

  const card = el('div', CARD_STYLE);
  card.setAttribute('role', 'dialog');
  card.setAttribute('aria-modal', 'true');
  const head = el('div', 'display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 12px;');
  const title = I18N.t('Statistics');
  card.setAttribute('aria-label', title);
  head.appendChild(el('h2', 'margin: 0 auto 0 0; font-size: 20px; color: white;', title));
  for (const name of Object.keys(TAB_LABELS)) {
    const tabButton = button(I18N.t(TAB_LABELS[name]), () => { tab = name; draw(); }, name === tab);
    tabButton.dataset.tab = name;
    tabButton.setAttribute('aria-pressed', String(name === tab));
    head.appendChild(tabButton);
  }
  const close = button('×', closeStats);
  close.id = 'statsClose';
  close.setAttribute('aria-label', I18N.t('Close'));
  head.appendChild(close);
  card.appendChild(head);

  const view = !stats ? el('p', '', '…') : (tab === 'teams' ? teamsView() : peopleView(tab));
  view.classList.add('stats-view');
  view.dataset.tab = tab;
  card.appendChild(view);
  panel.replaceChildren(card);
  view.scrollTop = scrollTop;
}

export function isStatsOpen() {
  return panel !== null;
}

/** Open the panel and ask the server for the numbers of this moment. */
function openServerStats() {
  const socket = State.gameSocket;
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  openStats({ request: () => socket.send(JSON.stringify({ type: 'get_match_stats' })) });
}

/**
 * Open the panel. `request` has to get the numbers to handleMatchStats(), now or later. `bottomInset`:
 * pixels at the bottom of the window that stay free. `onClose` is called when the panel is closed.
 */
export function openStats({ request, onClose = null, bottomInset = 0 }) {
  if (panel) return;
  stats = null;
  onClosed = onClose;
  panel = el('div', PANEL_STYLE);
  panel.id = 'statsPanel';
  panel.style.bottom = `${bottomInset}px`;
  panel.addEventListener('click', (event) => { if (event.target === panel) closeStats(); });
  document.body.appendChild(panel);
  draw();
  request();
}

export function closeStats() {
  if (!panel) return;
  panel.remove();
  panel = null;
  if (onClosed) onClosed();
}

/** A button that opens the panel, with the look of its surroundings (CSS). */
export function statsButton(style) {
  const node = el('button', style);
  node.type = 'button';
  node.className = 'stats-button';
  I18N.mark(node, { text: 'Statistics' });
  onActivate(node, openServerStats);
  return node;
}

/** Handle a `match_stats` message. */
export function handleMatchStats(message) {
  stats = message;
  draw();
}

document.addEventListener('language-changed', draw);
