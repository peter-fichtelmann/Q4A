// The controls at the bottom of the replay room: play in both directions, speed, and the timeline
// with the events of the game. Those of team A stand above the slider, those of team B below it,
// everything else (phases of the game, penalties) in a row on top.

import { getColors } from '../js_game-client/palette.js';
import { SPEEDS } from './playback.js';
import { clockText, eventText } from './events.js';

const LEAD_SECONDS = 3;    // real seconds of play before an event that one jumps to
const CAPTION_SECONDS = 4; // of play at speed 1 for which the last event is named

const ICONS = {
  previous: 'M5 5h2.5v14H5zM20 5v14L9 12z',
  next: 'M16.5 5H19v14h-2.5zM4 5v14l11-7z',
  backward: 'M18 4v16L5 12z',
  forward: 'M6 4v16l13-8z',
  statistics: 'M4 11h4v9H4zM10 4h4v16h-4zM16 14h4v6h-4z',
  pause: 'M6 5h4v14H6zM14 5h4v14h-4z',
};
// Drawn in a box of 12 x 12
const MARKERS = {
  goal: '<circle cx="6" cy="6" r="4.5"/>',
  catch: '<path d="M6 0l1.7 4 4.3.4-3.3 2.8 1 4.3L6 9.2l-3.7 2.3 1-4.3L0 4.4l4.3-.4z"/>',
  penalty_turnover: '<path d="M6 1l5.5 10H.5z"/>',
  flag_runner: '<path d="M2 0h2v12H2zM4 1h7L9 4l2 3H4z"/>',
  seekers: '<path d="M2 0h2v12H2zM4 1h7L9 4l2 3H4z"/>',
  overtime: '<path d="M6 .5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM5 3h1.6v3l2.2 1.7-1 1.2L5 6.8z"/>',
  game_over: '<path d="M1.5 1.5h9v9h-9z"/>',
};
const NEUTRAL_COLORS = { penalty_turnover: '#ffb300', flag_runner: '#fff176', seekers: '#fff176' };

function iconButton(id, title, icon) {
  const button = document.createElement('button');
  button.type = 'button';
  button.id = id;
  button.className = 'replay-button';
  I18N.mark(button, { title, 'aria-label': title });
  setIcon(button, icon);
  return button;
}

function setIcon(button, icon) {
  if (button.dataset.icon === icon) return;
  button.dataset.icon = icon;
  button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[icon]}"/></svg>`;
}

/**
 * Build the controls in `host`. Returns { update }, to be called on every frame.
 * Everything acts on `playback` (playback.js), except the button that calls `toggleStats`.
 */
export function createControls(host, recording, playback, toggleStats) {
  const { lastFrame, framesPerSecond } = recording;
  const leadFrames = LEAD_SECONDS * framesPerSecond;
  const events = recording.header.events.filter((event) => eventText(event) !== null);

  // ---- buttons ----
  const row = document.createElement('div');
  row.className = 'replay-row';
  const previous = iconButton('replayPrevious', 'Previous event (P)', 'previous');
  const backward = iconButton('replayBackward', 'Play backwards (B)', 'backward');
  const forward = iconButton('replayForward', 'Play (space)', 'forward');
  const next = iconButton('replayNext', 'Next event (N)', 'next');
  const speed = document.createElement('select');
  speed.id = 'replaySpeed';
  I18N.mark(speed, { title: 'Speed (arrow keys up and down)', 'aria-label': 'Speed (arrow keys up and down)' });
  for (const value of SPEEDS) speed.add(new Option(`${value}×`, String(value)));
  const time = document.createElement('span');
  time.className = 'replay-time';
  const caption = document.createElement('span');
  caption.className = 'replay-caption';
  const statistics = iconButton('replayStatistics', 'Statistics (S)', 'statistics');
  row.append(previous, backward, forward, next, speed, statistics, time, caption);

  // ---- timeline ----
  const timeline = document.createElement('div');
  timeline.className = 'replay-timeline';
  const lanes = {};
  const slider = document.createElement('input');
  slider.type = 'range';
  slider.id = 'replaySlider';
  slider.min = '0';
  slider.max = String(lastFrame);
  slider.step = '1';
  I18N.mark(slider, { 'aria-label': 'Position in the game' });
  for (const name of ['neutral', 'a']) lanes[name] = addLane(name);
  timeline.appendChild(slider);
  lanes.b = addLane('b');
  const tooltip = document.createElement('div');
  tooltip.className = 'replay-tooltip';
  tooltip.hidden = true;
  timeline.appendChild(tooltip);
  host.append(row, timeline);

  function addLane(name) {
    const lane = document.createElement('div');
    lane.className = `replay-lane replay-lane-${name}`;
    timeline.appendChild(lane);
    return lane;
  }

  /** `share`: 0 to 1 along the slider. */
  function showTooltip(text, share) {
    tooltip.textContent = text;
    tooltip.hidden = false;
    // kept inside the timeline
    const half = tooltip.offsetWidth / 2;
    const width = timeline.clientWidth;
    tooltip.style.left = `${Math.max(half, Math.min(width - half, share * width))}px`;
  }
  const hideTooltip = () => { tooltip.hidden = true; };

  function describe(event) {
    return `${clockText(recording.gameTimeAt(event.frame))} · ${eventText(event)}`;
  }

  function jumpTo(event) {
    playback.seek(event.frame - leadFrames);
  }

  const colors = getColors();
  const markers = events.map((event) => {
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = `replay-marker replay-marker-${event.type}`;
    // The slider has the keys for all of this, and there are dozens of events.
    marker.tabIndex = -1;
    marker.innerHTML = `<svg viewBox="0 0 12 12" aria-hidden="true">${MARKERS[event.type]}</svg>`;
    marker.style.setProperty('--share', String(event.frame / lastFrame));
    const isTeams = event.type === 'goal' || event.type === 'catch';
    marker.style.color = isTeams ? (event.team === 0 ? colors.teamA : colors.teamB) : (NEUTRAL_COLORS[event.type] || '#ffffff');
    marker.addEventListener('pointerenter', () => showTooltip(describe(event), event.frame / lastFrame));
    marker.addEventListener('pointerleave', hideTooltip);
    marker.addEventListener('click', () => jumpTo(event));
    (isTeams ? lanes[event.team === 0 ? 'a' : 'b'] : lanes.neutral).appendChild(marker);
    return marker;
  });
  const labelMarkers = () => markers.forEach((marker, i) => marker.setAttribute('aria-label', describe(events[i])));
  labelMarkers();
  document.addEventListener('language-changed', labelMarkers);

  // ---- acting on the replay ----
  /** To the moment before the previous (-1) or next (1) event. */
  function stepEvent(step) {
    // The moments jumped to count, not the events: else one would stay at the same event forever.
    const moment = (event) => Math.max(0, event.frame - leadFrames);
    if (step > 0) {
      const event = events.find((e) => moment(e) > playback.position + 1);
      if (event) jumpTo(event);
      return;
    }
    // While it plays on from an event, "previous" means the one before it.
    const tolerance = playback.playing ? framesPerSecond * playback.speed : 1;
    const earlier = events.filter((e) => moment(e) < playback.position - tolerance);
    if (earlier.length > 0) jumpTo(earlier[earlier.length - 1]); else playback.seek(0);
  }

  previous.addEventListener('click', () => stepEvent(-1));
  next.addEventListener('click', () => stepEvent(1));
  backward.addEventListener('click', () => playback.toggle(-1));
  forward.addEventListener('click', () => playback.toggle(1));
  statistics.addEventListener('click', toggleStats);
  speed.addEventListener('change', () => { playback.speed = Number(speed.value); speed.blur(); });

  slider.addEventListener('input', () => playback.seek(Number(slider.value)));
  slider.addEventListener('pointerdown', () => { playback.held = true; });
  for (const name of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(name, () => { playback.held = false; });
  slider.addEventListener('pointermove', (e) => {
    const box = slider.getBoundingClientRect();
    const share = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
    showTooltip(clockText(recording.gameTimeAt(share * lastFrame)), share);
  });
  for (const name of ['pointerleave', 'pointerup', 'pointercancel']) slider.addEventListener(name, hideTooltip);

  window.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target instanceof HTMLSelectElement) return;
    // space on a focused button presses that button
    if (e.key === ' ' && (e.target instanceof HTMLButtonElement || e.target instanceof HTMLAnchorElement)) return;
    const actions = {
      ' ': () => { if (playback.playing) playback.playing = false; else playback.toggle(1); },
      b: () => playback.toggle(-1),
      n: () => stepEvent(1),
      p: () => stepEvent(-1),
      arrowleft: () => playback.skipSeconds(-5),
      arrowright: () => playback.skipSeconds(5),
      arrowup: () => playback.changeSpeed(1),
      arrowdown: () => playback.changeSpeed(-1),
      ',': () => { playback.playing = false; playback.seek(Math.ceil(playback.position) - 1); },
      '.': () => { playback.playing = false; playback.seek(Math.floor(playback.position) + 1); },
      s: toggleStats,
      home: () => playback.seek(0),
      end: () => playback.seek(lastFrame),
    };
    const action = actions[e.key.toLowerCase()];
    if (!action) return;
    e.preventDefault();
    action();
  });
  // Without this the space bar would press the button clicked last instead of pausing.
  host.addEventListener('pointerup', (e) => { const button = e.target.closest('button'); if (button) button.blur(); });

  const endText = clockText(recording.gameTimeAt(lastFrame));

  function update() {
    const frame = Math.floor(playback.position);
    const isRunning = (direction) => playback.playing && playback.direction === direction;
    setIcon(backward, isRunning(-1) ? 'pause' : 'backward');
    setIcon(forward, isRunning(1) ? 'pause' : 'forward');
    if (document.activeElement !== speed) speed.value = String(playback.speed);
    slider.value = String(frame);
    slider.style.setProperty('--share', String(playback.position / lastFrame));
    const now = `${clockText(recording.gameTimeAt(frame))} / ${endText}`;
    if (time.textContent !== now) { time.textContent = now; slider.setAttribute('aria-valuetext', now); }
    let latest = null;
    for (const event of events) {
      if (event.frame > playback.position) break;
      // a goal says more than the end of the game in the same moment
      if (!latest || event.frame > latest.frame || latest.type !== 'goal') latest = event;
    }
    const isRecent = latest && playback.position - latest.frame < CAPTION_SECONDS * framesPerSecond * Math.max(1, playback.speed);
    const text = isRecent ? eventText(latest) : '';
    if (caption.textContent !== text) caption.textContent = text;
  }

  return { update };
}
