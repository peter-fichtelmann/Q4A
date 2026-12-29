// Tactics of the own team's computer players: icons at the bottom right.
//
// Defence tactic (lowest icon): tap, click, T or the mouse wheel goes through Hoop, Box and High guard. The computer
// picks until the first choice. The chip beside the icon shows the tactic for a moment when it is announced or changed. While
// the team attacks, the choice is for its next defence and the chip only answers the player's own steps.
// Moves (middle icon, R, middle mouse button): the attack moves the computer teammates can be asked for, grey when
// impossible right now. R and the middle button open them around the cursor. The player keeps following the mouse
// while they are open, and a click or tap beside them only closes them, so a player with a ball does not lose it.
// Seeker tactic (upper icon, G), only while the seekers are on pitch: whether the beaters help the seeker always,
// only while the team attacks, or never.
//
// The server sends `tactics` only to the team itself, and `defence_call` (drawn as a speech bubble above
// the keeper) only to the defending team and the spectators.
//
// Imports no network.js (network.js imports this module); the socket is reached through State.

import { State } from './state.js';
import { onActivate } from './utils.js';
import { buttonStyle } from './button_column.js';
import { followedPlayerId } from './followed_player.js';
import * as View from './view.js';

const DEFENCE_NAMES = { hoop: 'Hoop', box: 'Box', high_guard: 'High guard' };
const SEEKER_NAMES = { seeker: 'Seeker focus', seeker_in_attack: 'Seeker in attack', volleyball: 'Volleyball focus' };
const CALLS = { hoop: 'Hoop!', box: 'Box!', high_guard: 'High guard!' };
// Server name -> label; the first row are the moves with the volleyball, the second those of the beaters.
const MOVE_NAMES = {
  volleyball_shift_drive: 'Shift',
  volleyball_crossing_drive: 'Crossing',
  volleyball_block_drive: 'Block',
  volleyball_drive: 'Drive',
  beater_get_control: 'Get control',
  beater_cherry_pick_claim: 'Cherry pick',
  beater_ready_go: 'Ready go',
  beater_unloaded_attack: 'Unloaded attack',
};

const ICON_TITLES = {
  tactic: 'Defence tactic (T or mouse wheel)',
  tacticTouch: 'Defence tactic',
  moves: 'Ask for a move (R or middle mouse button)',
  movesTouch: 'Ask for a move',
  seeker: 'Beaters in the seeker phase (G)',
  seekerTouch: 'Beaters in the seeker phase',
};

const SHOW_MS = 2000;        // chip and speech bubble
const FADE_MS = 400;
const SEND_DELAY_MS = 400;   // after the last step, so that passing over a tactic does not announce it
const ANSWER_MS = 1500;      // the server's answer to a choice should be here by then
const WHEEL_STEP_MS = 250;
const GOLD = '#ffd740';
const PLAIN = 'rgba(255,255,255,0.3)';
const MENU_RIGHT = '62px';   // of the moves beside their icon
const MENU_BOTTOM = 'calc(60px + env(safe-area-inset-bottom, 0px))';
const SEEKER_LOW_SCREEN = 496; // px; below this height the seeker icon stands beside the column of buttons, which reaches down to it
const MENU_EDGE = 8;         // px, least distance of the moves to the window edge

let movesButton = null;
let movesMenu = null;
let moveButtons = {};
let lastWheelMs = 0;
// { team, tactic, startMs }: the call shown in the speech bubble
let call = null;

function send(message) {
  const socket = State.gameSocket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

/** Whether this client steers a player whose team has tactics (not a spectator; in the tutorial only where they are taught and in free play). */
function hasTactics() {
  return Boolean(State.tactics && State.localPlayerId);
}

// ---- choosing a tactic ----

/**
 * An icon that steps through tactics, and the chip beside it that shows the tactic for a moment.
 * names: server name -> label, in the order of the steps; messageType: tells the server the choice;
 * played/chosen(): the tactic the team plays now and the one its humans chose (null if none);
 * canShow(): whether the chip may show without a step of this player; label(name): text of the chip.
 */
class TacticPicker {
  constructor({ names, messageType, played, chosen, canShow = () => true, label = (name) => name }) {
    Object.assign(this, { names, messageType, played, chosen, canShow, label });
    this.button = null;
    this.chip = null;
    this.isOwnStep = false; // the chip shows because this player changed the tactic
    this.pending = null;    // chosen here and not confirmed by the server yet
    this.chipTimer = null;
    this.sendTimer = null;
    this.answerTimer = null;
  }

  create({ id, glyph, title, bottom }) {
    this.button = makeIcon(`${id}Button`, glyph, title, bottom);
    onActivate(this.button, () => { this.button.blur(); this.step(); });
    this.button.addEventListener('mouseenter', () => this.showChip());
    this.chip = document.createElement('button');
    this.chip.id = `${id}Chip`;
    // above the panel of the line-up (startup.js), which reaches the chip on phones
    this.chip.style.cssText = `position: fixed; right: 62px; bottom: calc(${bottom}px + env(safe-area-inset-bottom, 0px)); z-index: 1101; `
      + `height: 40px; padding: 0 14px; background: rgba(0,0,0,0.75); color: ${GOLD}; border: 2px solid ${GOLD}; border-radius: 20px; `
      + 'font-size: 15px; font-weight: bold; font-family: sans-serif; white-space: nowrap; cursor: pointer; '
      + `opacity: 0; pointer-events: none; transition: opacity ${FADE_MS}ms ease; user-select: none; touch-action: manipulation;`;
    onActivate(this.chip, () => { this.chip.blur(); this.step(); });
    document.body.appendChild(this.chip);
  }

  current() {
    return this.pending || this.chosen() || this.played();
  }

  updateText() {
    const name = this.current();
    this.chip.textContent = name ? this.label(I18N.t(this.names[name])) : '';
  }

  hideChip() {
    clearTimeout(this.chipTimer);
    this.chip.style.opacity = '0';
    this.chip.style.pointerEvents = 'none';
  }

  /** Show the chip for a moment. */
  showChip(isOwnStep = false) {
    if (!this.chip || !hasTactics() || !this.current() || (!isOwnStep && !this.canShow())) return;
    this.isOwnStep = isOwnStep;
    this.updateText();
    this.chip.style.opacity = '1';
    this.chip.style.pointerEvents = 'auto';
    clearTimeout(this.chipTimer);
    this.chipTimer = setTimeout(() => this.hideChip(), SHOW_MS);
  }

  /** Go to the next (or previous) tactic. The server hears of the one the player stops at. */
  step(step = 1) {
    if (!hasTactics() || State.paused || !this.button || this.button.style.display === 'none') return;
    const names = Object.keys(this.names);
    const index = names.indexOf(this.current()); // -1 before the first tactic
    const choice = names[index < 0 ? (step > 0 ? 0 : names.length - 1) : (index + step + names.length) % names.length];
    this.pending = choice;
    this.showChip(true);
    clearTimeout(this.sendTimer);
    clearTimeout(this.answerTimer);
    this.sendTimer = setTimeout(() => {
      this.sendTimer = null;
      if (hasTactics() && this.chosen() === choice) { this.pending = null; return; }
      send({ type: this.messageType, tactic: choice });
      this.answerTimer = setTimeout(() => { this.pending = null; }, ANSWER_MS);
    }, SEND_DELAY_MS);
  }

  /** After a `tactics` message. */
  onMessage() {
    if (this.pending && !this.sendTimer && this.chosen() === this.pending) { this.pending = null; clearTimeout(this.answerTimer); }
  }

  /** The team has no such tactic (any more). */
  clear() {
    this.hideChip();
    clearTimeout(this.sendTimer);
    this.sendTimer = null;
    this.pending = null;
  }
}

const defence = new TacticPicker({
  names: DEFENCE_NAMES,
  messageType: 'set_defence_tactic',
  played: () => State.tactics.tactic,
  chosen: () => State.tactics.choice,
  canShow: () => State.tactics.phase === 'defence',
  label: (tactic) => (State.tactics.phase === 'defence' ? tactic : I18N.t('Next: {tactic}', { tactic })),
});
const seekers = new TacticPicker({
  names: SEEKER_NAMES,
  messageType: 'set_seeker_tactic',
  played: () => State.tactics.seeker_tactic,
  chosen: () => State.tactics.seeker_choice,
});

export function stepTactic(step = 1) {
  defence.step(step);
}

export function stepSeekerTactic() {
  seekers.step();
}

function onWheel(e) {
  // zooming, and scrolling in a menu or popup
  if (e.ctrlKey || !e.deltaY || !hasTactics()) return;
  const overGame = State.canvas.parentElement.contains(e.target) || e.target === document.body || e.target === document.documentElement
    || [defence.button, defence.chip].includes(e.target);
  if (!overGame) return;
  const now = performance.now();
  if (now - lastWheelMs < WHEEL_STEP_MS) return;
  lastWheelMs = now;
  stepTactic(e.deltaY > 0 ? 1 : -1);
}

// ---- moves ----

/** Whether the moves are open. */
export function isMenuOpen() {
  return Boolean(movesMenu) && movesMenu.style.display !== 'none';
}

function closeMenu() {
  if (movesMenu) movesMenu.style.display = 'none';
}

/** Put the moves around the cursor, or beside their icon. */
function placeMenu(isAtCursor) {
  // the cursor often is on a bubble of the tutorial (z-index 2000)
  movesMenu.style.zIndex = State.isTutorial ? '2001' : '1001';
  if (!isAtCursor || State.isTouchDevice || State.usesGamepad || !State.mousePos) {
    Object.assign(movesMenu.style, { left: 'auto', top: 'auto', right: MENU_RIGHT, bottom: MENU_BOTTOM });
    return;
  }
  const canvasBox = State.canvas.getBoundingClientRect();
  const { offsetWidth: width, offsetHeight: height } = movesMenu;
  const clamp = (value, max) => Math.round(Math.max(MENU_EDGE, Math.min(value, max - MENU_EDGE)));
  const left = clamp(canvasBox.left + State.mousePos.x - width / 2, window.innerWidth - width);
  const top = clamp(canvasBox.top + State.mousePos.y - height / 2, window.innerHeight - height);
  Object.assign(movesMenu.style, { left: `${left}px`, top: `${top}px`, right: 'auto', bottom: 'auto' });
}

/** Open or close the moves; there are none to open while the team defends. */
export function toggleMoves(isAtCursor = false) {
  if (isMenuOpen()) { closeMenu(); return; }
  if (!hasTactics() || State.paused || Object.keys(State.tactics.moves).length === 0) return;
  buildMoveButtons();
  updateMoves();
  movesMenu.style.display = 'grid';
  seekers.hideChip(); // at the same place as the moves beside their icon
  placeMenu(isAtCursor);
}

/** The middle mouse button opens or closes the moves at the cursor; a left click beside open moves only closes them. */
function onMouseDown(e) {
  const isOverPitch = State.canvas.parentElement.contains(e.target);
  if (e.button === 1 && (isOverPitch || movesMenu.contains(e.target))) {
    e.preventDefault(); // no autoscroll
    toggleMoves(true);
  } else if (e.button === 0 && isMenuOpen() && !movesMenu.contains(e.target) && e.target !== movesButton) {
    closeMenu();
    if (isOverPitch) { e.preventDefault(); e.stopPropagation(); } // no throw
  }
}

/** A tap beside open moves only closes them; on the joystick's side it steers as well. */
function onTouchStart(e) {
  if (!isMenuOpen() || movesMenu.contains(e.target) || e.target === movesButton) return;
  closeMenu();
  const x = e.changedTouches[0].clientX - State.canvas.getBoundingClientRect().left;
  if (e.target === State.canvas && x > State.canvas.clientWidth / 3) e.stopPropagation(); // no throw
}

function requestMove(name) {
  if (!State.tactics || !State.tactics.moves[name]) return;
  send({ type: 'request_move', move: name });
  closeMenu();
}

/** Number key with the moves open: 1 is the first one. Returns whether it was used. */
export function chooseMove(number) {
  if (!isMenuOpen()) return false;
  const name = Object.keys(moveButtons)[number - 1];
  if (name) requestMove(name);
  return true;
}

function buildMoveButtons() {
  movesMenu.replaceChildren();
  moveButtons = {};
  Object.keys(State.tactics.moves).forEach((name, index) => {
    const btn = document.createElement('button');
    btn.dataset.move = name;
    const label = I18N.t(MOVE_NAMES[name] || name);
    btn.textContent = State.isTouchDevice ? label : `${index + 1} ${label}`;
    btn.style.cssText = 'min-height: 40px; padding: 2px 6px; background: rgba(0,0,0,0.75); color: white; '
      + `border: 2px solid ${PLAIN}; border-radius: 8px; font-size: 12px; font-family: sans-serif; line-height: 1.15; `
      + 'user-select: none; touch-action: manipulation;';
    onActivate(btn, () => { btn.blur(); requestMove(name); });
    movesMenu.appendChild(btn);
    moveButtons[name] = btn;
  });
}

function updateMoves() {
  const { moves, requested } = State.tactics;
  for (const [name, btn] of Object.entries(moveButtons)) {
    btn.style.opacity = moves[name] ? '1' : '0.4';
    btn.style.cursor = moves[name] ? 'pointer' : 'default';
    btn.setAttribute('aria-disabled', String(!moves[name]));
    btn.style.borderColor = requested === name ? GOLD : PLAIN;
  }
}

// ---- both ----

/** `glyph`: a character or the path of an SVG file. */
function makeIcon(id, glyph, title, bottom) {
  const btn = document.createElement('button');
  btn.id = id;
  if (glyph.endsWith('.svg')) {
    const img = document.createElement('img');
    img.src = glyph;
    img.alt = '';
    img.draggable = false;
    img.style.cssText = 'width: 26px; height: 26px; pointer-events: none;';
    btn.appendChild(img);
  } else {
    btn.textContent = glyph;
  }
  I18N.mark(btn, { title, 'aria-label': title });
  btn.style.cssText = buttonStyle(0);
  btn.style.top = 'auto';
  btn.style.bottom = `calc(${bottom}px + env(safe-area-inset-bottom, 0px))`;
  btn.style.display = 'none';
  document.body.appendChild(btn);
  return btn;
}

/** The seeker icon and its chip: above the other two, or beside them on low screens. */
function placeSeekerIcon() {
  const isLow = window.innerHeight < SEEKER_LOW_SCREEN;
  seekers.button.style.right = isLow ? '62px' : '10px';
  seekers.chip.style.right = isLow ? '114px' : '62px';
}

/** Create the icons, hidden, on the first call; they show once the server sent tactics. */
export function ensureTacticsButtons() {
  if (defence.button) return;
  const title = (name) => ICON_TITLES[State.isTouchDevice ? `${name}Touch` : name];
  defence.create({ id: 'tactic', glyph: '🛡', title: title('tactic'), bottom: 12 });
  seekers.create({ id: 'seekerTactic', glyph: '/client/assets/icons/flag_runner.svg', title: title('seeker'), bottom: 108 });
  placeSeekerIcon();
  window.addEventListener('resize', placeSeekerIcon);

  movesButton = makeIcon('movesButton', '📋', title('moves'), 60);
  onActivate(movesButton, () => { movesButton.blur(); toggleMoves(); });
  movesMenu = document.createElement('div');
  movesMenu.id = 'movesMenu';
  movesMenu.style.cssText = 'position: fixed; '
    + 'display: none; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; width: min(440px, calc(66vw - 70px));';
  document.body.appendChild(movesMenu);

  // capturing: before the listeners of main.js that throw
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('touchstart', onTouchStart, true);
  window.addEventListener('wheel', onWheel, { passive: true });
}

/** Show the icons that have something to offer; called after every message that can change it. */
export function updateTacticsButtons() {
  if (!defence.button) return;
  const visible = hasTactics();
  const hasMoves = visible && Object.keys(State.tactics.moves).length > 0;
  const display = (element, on) => { const value = on ? 'flex' : 'none'; if (element.style.display !== value) element.style.display = value; };
  const hasSeekers = visible && Boolean(State.tactics.seeker_tactic);
  const seekersEntered = hasSeekers && seekers.button.style.display === 'none';
  display(defence.button, visible);
  display(movesButton, hasMoves);
  display(seekers.button, hasSeekers);
  if (!visible) defence.clear();
  if (!hasSeekers) seekers.clear();
  if (seekersEntered) seekers.showChip();
  if (!hasMoves) closeMenu();
}

/** Handle a `tactics` message: the state of the own team's tactics, `team` null when it has none any more. */
export function handleTactics(message) {
  const before = State.tactics;
  State.tactics = message.team === null ? null : message;
  if (!defence.button) return; // sent before the initial state
  updateTacticsButtons();
  if (!hasTactics()) return;
  const isSameTeam = before && before.team === message.team;
  for (const [picker, key] of [[defence, 'choice'], [seekers, 'seeker_choice']]) {
    picker.onMessage();
    picker.updateText();
    if (isSameTeam && before[key] !== message[key]) picker.showChip(picker.isOwnStep && picker.chip.style.opacity === '1'); // maybe a teammate
  }
  if (message.phase !== 'defence' && !defence.isOwnStep) defence.hideChip();
  movesButton.style.borderColor = message.requested ? GOLD : PLAIN;
  if (isMenuOpen()) updateMoves();
}

/** Handle a `defence_call` message: a team starts to defend or changes its tactic. */
export function handleDefenceCall(message) {
  call = { team: message.team, tactic: message.tactic, startMs: performance.now() };
  if (State.tactics && message.team === State.tactics.team) defence.showChip();
}

/** Draw the speech bubble of the last defence call above the defending keeper, in every view. */
export function drawDefenceCall(ctx, gs) {
  if (!call) return;
  const age = performance.now() - call.startMs;
  if (age > SHOW_MS + FADE_MS) { call = null; return; }
  const keeper = Object.values(gs.players || {}).find((player) => Number(player.team) === call.team && String(player.role).toLowerCase() === 'keeper');
  if (!keeper) return;
  // looking through the keeper's eyes there is nobody to draw it above
  if (State.view.mode === 'player' && followedPlayerId() === keeper.id) return;
  const pos = keeper.position || keeper.pos || keeper;
  const anchor = View.worldToScreen(pos.x, pos.y, View.nameHeight(keeper));
  const { width: canvasWidth, height: canvasHeight } = State.canvas;
  if (!(anchor.x >= 0 && anchor.x <= canvasWidth && anchor.y >= 0 && anchor.y <= canvasHeight)) return;

  const fontPx = Math.max(13, Math.min(20, View.refScale() * 0.9));
  ctx.save();
  ctx.globalAlpha = age <= SHOW_MS ? 0.95 : 0.95 * Math.max(0, 1 - (age - SHOW_MS) / FADE_MS);
  ctx.font = `bold ${fontPx}px sans-serif`;
  const text = I18N.t(CALLS[call.tactic] || call.tactic);
  const w = ctx.measureText(text).width + fontPx * 1.2;
  const h = fontPx * 1.7;
  const tail = fontPx * 0.5;
  // above the player and the name of the human steering them, below them at the upper edge
  const gap = fontPx * 1.7;
  const isAbove = anchor.y - gap - tail - h >= 2;
  const x = Math.min(Math.max(anchor.x - w / 2, 2), canvasWidth - w - 2);
  const y = isAbove ? anchor.y - gap - tail - h : anchor.y + gap + tail;
  const r = h * 0.35;
  ctx.fillStyle = '#ffffff';
  ctx.strokeStyle = 'rgba(20,24,31,0.8)';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
  ctx.stroke();
  ctx.fill();
  const edge = isAbove ? y + h - 1 : y + 1;
  ctx.beginPath();
  ctx.moveTo(anchor.x - tail * 0.7, edge);
  ctx.lineTo(anchor.x, edge + (isAbove ? tail : -tail));
  ctx.lineTo(anchor.x + tail * 0.7, edge);
  ctx.fill();
  ctx.fillStyle = '#14181f';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, x + w / 2, y + h / 2);
  ctx.restore();
}
