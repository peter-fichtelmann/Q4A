// Crowd bed for the game page plus the cheer for a goal or a flag-runner catch, the
// referee's voice (speak) and the mute button.
// A beat makes the crowd swell: the bed jumps to 1.75x and fades back over 1s.
//
// One atmosphere track plays at half volume; 1.5s before it ends a different one
// starts, so the two overlap briefly and the bed never drops to silence.
//
// Imports player_switch.js only for the shared button styling. It must not import
// network.js: network.js imports this module to mount the mute button, so that
// would create a module cycle.

import { buttonStyle } from './player_switch.js';
import { onActivate } from './utils.js';

const ATMOSPHERE_TRACKS = [
  '/client/assets/sound_effects/pitch_atmosphere/itmightgetloud-1.mp3',
  '/client/assets/sound_effects/pitch_atmosphere/itmightgetloud-2.mp3',
  '/client/assets/sound_effects/pitch_atmosphere/itmightgetloud-3.mp3',
  '/client/assets/sound_effects/pitch_atmosphere/neilraouf.mp3',
];

const EVENT_SOUNDS = [
  '/client/assets/sound_effects/event_sounds/score_goal.mp3',
  '/client/assets/sound_effects/event_sounds/score_goal-2.mp3',
];

const ATMOSPHERE_VOLUME = 0.5;
const EVENT_VOLUME = 1.0;
const WHISTLE_VOLUME = 0.5;
const WHISTLE_SECONDS = 0.55;
const CROSSFADE_LEAD_SECONDS = 1.5;
const BEAT_SWELL_FACTOR = 1.75;
const BEAT_SWELL_FADE_MS = 1000;
// A third-dodgeball interference penalty also knocks a player out. Its
// penalty_turnover message is broadcast just before the state that shows the
// knockout, so knockouts this soon after one are not taken for a beat.
const INTERFERENCE_SUPPRESS_MS = 500;

// Browsers refuse to start audio before the user has interacted with the page,
// so playback waits for one of these.
const UNLOCK_EVENTS = ['pointerdown', 'touchstart', 'keydown'];

// Continues the fullscreen / player-switch button column.
const MUTE_BUTTON_TOP = 154;

let started = false;
let muted = false;
// Player-chosen loudness (0..1) applied on top of every sound; kept across games.
const VOLUME_STORAGE_KEY = 'q4a_master_volume';
let masterVolume = 1;
try {
  const stored = parseFloat(localStorage.getItem(VOLUME_STORAGE_KEY));
  if (Number.isFinite(stored)) masterVolume = Math.min(1, Math.max(0, stored));
} catch (e) {}
let unlockRegistered = false;
// Every atmosphere element that is still audible: the running track plus, during
// the crossfade, the one playing itself out. Kept so muting reaches both.
const liveTracks = new Set();
let muteButton = null;
// Running total of both teams' scores; null until the first state arrives.
let lastScoreTotal = null;
// is_knocked_out per player id as of the previous state, to spot new knockouts.
const lastKnockedOut = new Map();
let swellStartMs = null;
let swellFrame = null;
let interferenceAtMs = -Infinity;

/** Normalize `play()` across browsers that return nothing instead of a promise. */
function toPromise(playback) {
  return (playback && typeof playback.catch === 'function') ? playback : Promise.resolve();
}

/** A random track index that is never `excludeIndex`. */
function pickOtherTrackIndex(excludeIndex) {
  if (ATMOSPHERE_TRACKS.length < 2) return 0;
  let index = Math.floor(Math.random() * (ATMOSPHERE_TRACKS.length - 1));
  if (index >= excludeIndex) index += 1;
  return index;
}

/** Bed volume without a beat swell. */
function baseAtmosphereVolume() {
  return ATMOSPHERE_VOLUME * masterVolume;
}

/** Bed volume right now: the base level, raised while a beat swell fades out. */
function atmosphereVolume() {
  if (swellStartMs === null) return baseAtmosphereVolume();
  const progress = (performance.now() - swellStartMs) / BEAT_SWELL_FADE_MS;
  if (progress >= 1) return baseAtmosphereVolume();
  const factor = BEAT_SWELL_FACTOR + (1 - BEAT_SWELL_FACTOR) * progress;
  return Math.min(1, baseAtmosphereVolume() * factor);
}

/** Set the bed's volume once per animation frame until the swell has faded out. */
function applySwellFrame() {
  const volume = atmosphereVolume();
  for (const element of liveTracks) element.volume = volume;
  if (volume === baseAtmosphereVolume()) {
    swellStartMs = null;
    swellFrame = null;
    return;
  }
  swellFrame = requestAnimationFrame(applySwellFrame);
}

/** Jump the bed to 1.75x and fade it back to normal over 1s; a new beat restarts it. */
export function swellAtmosphere() {
  swellStartMs = performance.now();
  if (swellFrame === null) applySwellFrame();
  else for (const element of liveTracks) element.volume = atmosphereVolume();
}

/** Play one atmosphere track and chain the next one to its end. Resolves once it plays. */
function playTrack(index) {
  const element = new Audio(ATMOSPHERE_TRACKS[index]);
  element.volume = atmosphereVolume();
  element.muted = muted;
  element.preload = 'auto';
  liveTracks.add(element);

  let successorStarted = false;
  const startSuccessor = () => {
    if (successorStarted) return;
    successorStarted = true;
    playTrack(pickOtherTrackIndex(index)).catch(() => {});
  };

  // Scheduled on timeupdate (fires ~4x/s) rather than a timeout computed from
  // the duration up front, so a track that stalls while buffering still hands
  // over 1.5s before its real end.
  element.addEventListener('timeupdate', () => {
    // The length guard keeps a track shorter than the lead time from chaining the
    // whole playlist at once; such a track just hands over when it ends.
    if (!Number.isFinite(element.duration) || element.duration <= CROSSFADE_LEAD_SECONDS) return;
    if (element.duration - element.currentTime <= CROSSFADE_LEAD_SECONDS) startSuccessor();
  });
  // Safety net: if the duration never became known, nothing was scheduled above,
  // so chain here instead of letting the bed die. The old element is otherwise
  // left alone — playing out its last 1.5s under the new one is the crossfade.
  element.addEventListener('ended', () => {
    liveTracks.delete(element);
    startSuccessor();
  });

  return toPromise(element.play());
}

function stopAllTracks() {
  for (const element of liveTracks) element.pause();
  liveTracks.clear();
}

/** Start the crowd bed. Idempotent; rejects while autoplay is still blocked. */
export function startAtmosphere() {
  if (started) return Promise.resolve();
  started = true;
  const index = Math.floor(Math.random() * ATMOSPHERE_TRACKS.length);
  return playTrack(index).catch((err) => {
    // Still blocked: forget the attempt so a later gesture can retry.
    started = false;
    stopAllTracks();
    throw err;
  });
}

/** Wait for the first user gesture, then start the bed. */
export function unlockOnFirstGesture() {
  if (unlockRegistered) return;
  unlockRegistered = true;
  const onGesture = () => {
    startAtmosphere()
      .then(() => {
        for (const name of UNLOCK_EVENTS) window.removeEventListener(name, onGesture);
      })
      .catch(() => {});  // keep listening and retry on the next gesture
  };
  for (const name of UNLOCK_EVENTS) window.addEventListener(name, onGesture);
}

/** One of the two goal clips, at the player's master volume, over the atmosphere. */
export function playScoreSound() {
  if (muted) return;
  const url = EVENT_SOUNDS[Math.floor(Math.random() * EVENT_SOUNDS.length)];
  // A fresh element per call so goals in quick succession do not cut each other off.
  const element = new Audio(url);
  element.volume = EVENT_VOLUME * masterVolume;
  toPromise(element.play()).catch(() => {});
}

let whistleContext = null;

/** One short blast of the referee's whistle, at the player's master volume. Synthesised, there is no recording. */
export function playWhistle() {
  const ContextClass = window.AudioContext || window.webkitAudioContext;
  if (muted || !ContextClass) return;
  if (!whistleContext) whistleContext = new ContextClass();
  whistleContext.resume().catch(() => {});
  const ctx = whistleContext;
  const start = ctx.currentTime + 0.02;
  const end = start + WHISTLE_SECONDS;

  const out = ctx.createGain();
  out.gain.setValueAtTime(0, start);
  out.gain.linearRampToValueAtTime(WHISTLE_VOLUME * masterVolume, start + 0.02);
  out.gain.setValueAtTime(WHISTLE_VOLUME * masterVolume, end - 0.06);
  out.gain.linearRampToValueAtTime(0, end);
  out.connect(ctx.destination);

  // The pea in the whistle makes the tone flutter in loudness and pitch.
  const flutter = ctx.createGain();
  flutter.gain.value = 0.65;
  flutter.connect(out);
  const pea = ctx.createOscillator();
  pea.frequency.value = 34;
  const loudness = ctx.createGain();
  loudness.gain.value = 0.35;
  const pitchDepth = ctx.createGain();
  pitchDepth.gain.value = 60;
  pea.connect(loudness).connect(flutter.gain);
  pea.connect(pitchDepth);

  const sources = [pea];
  for (const [frequency, level] of [[2850, 0.6], [3080, 0.4], [5700, 0.1]]) {
    const tone = ctx.createOscillator();
    tone.frequency.value = frequency;
    pitchDepth.connect(tone.frequency);
    const gain = ctx.createGain();
    gain.gain.value = level;
    tone.connect(gain).connect(flutter);
    sources.push(tone);
  }
  for (const source of sources) { source.start(start); source.stop(end); }
}

/**
 * Fire the goal sound whenever the score went up.
 *
 * Both events the sound is for reach the client the same way: a quaffle goal adds
 * 1 (volleyball_logic._check_goals) and a caught flag runner adds 3
 * (flag_runner_logic.resolve_flag_catch). The score never decreases, so an increase is
 * exactly "something was scored". The first call only records the baseline, so a
 * client joining a running game does not cheer for goals it never saw.
 */
export function noteScore(score) {
  if (!Array.isArray(score)) return;
  const total = (Number(score[0]) || 0) + (Number(score[1]) || 0);
  if (lastScoreTotal !== null && total > lastScoreTotal) playScoreSound();
  lastScoreTotal = total;
}

/** Called for every penalty turnover; see INTERFERENCE_SUPPRESS_MS. */
export function notePenaltyTurnover(rule) {
  if (rule === 'third_dodgeball_interference') interferenceAtMs = performance.now();
}

/**
 * Swell the crowd whenever a player was newly knocked out, i.e. beaten.
 *
 * Like noteScore, a player seen for the first time only sets the baseline, so
 * joining a running game does not swell for players already knocked out.
 */
export function noteKnockouts(players) {
  if (!players) return;
  let beaten = false;
  for (const [id, player] of Object.entries(players)) {
    const knockedOut = !!player.is_knocked_out;
    if (knockedOut && lastKnockedOut.get(id) === false) beaten = true;
    lastKnockedOut.set(id, knockedOut);
  }
  if (beaten && performance.now() - interferenceAtMs > INTERFERENCE_SUPPRESS_MS) swellAtmosphere();
}

// Referee voice (penalty turnovers, inbounding, flag catch verdict).

// Speech voices carry no gender, so it is guessed from the voice name.
const FEMALE_VOICE_HINTS = ['female', 'woman', 'zira', 'samantha', 'victoria', 'karen', 'moira', 'tessa', 'fiona', 'hazel', 'susan', 'catherine', 'jenny', 'aria', 'libby', 'sonia', 'natasha', 'emma', 'serena', 'allison', 'ava', 'kate', 'linda', 'heather', 'michelle', 'clara', 'eva', 'amy', 'joanna', 'salli', 'kimberly', 'ivy', 'kendra',
  // German
  'katja', 'hedda', 'anna', 'amala', 'seraphina', 'petra', 'marlene', 'vicki', 'helena', 'gisela', 'elke', 'louisa', 'klarissa', 'maja', 'tanja', 'ingrid', 'leni', 'hannah'];
const MALE_VOICE_HINTS = ['male', 'man', 'david', 'mark', 'daniel', 'alex', 'fred', 'george', 'guy', 'ryan', 'james', 'thomas', 'oliver', 'arthur', 'aaron', 'rishi', 'tom', 'christopher', 'eric', 'brian', 'matthew', 'justin', 'joey', 'william', 'gordon', 'lee', 'richard', 'paul',
  // German
  'stefan', 'conrad', 'killian', 'florian', 'markus', 'hans', 'ralf', 'bernd', 'christoph', 'kasper', 'klaus', 'jonas', 'jan', 'karsten', 'michael', 'martin', 'yannick', 'viktor'];
// Pitch used to tell the genders apart when no matching voice is installed.
const FALLBACK_PITCH = { female: 1.35, male: 0.75 };

function nameMatches(name, hints) {
  const words = name.toLowerCase().split(/[^a-z]+/);
  return hints.some((hint) => words.includes(hint));
}

/** The voices that speak `language` ('en', 'de', ...); their tags look like de-DE, on Android de_DE. */
function voicesFor(language) {
  return window.speechSynthesis.getVoices().filter((voice) => voice.lang.toLowerCase().split(/[-_]/)[0] === language);
}

/**
 * The language to speak: the one on screen, or English when the browser has voices but none for it
 * (an English voice reading out another language is hard to follow). Without a voice list, which
 * some browsers load late, the browser is left to find a voice.
 */
function spokenLanguage() {
  const language = I18N.language;
  if (window.speechSynthesis.getVoices().length === 0 || voicesFor(language).length > 0) return language;
  return 'en';
}

/** A voice for `language` and the pitch to use for `gender`; `voice` is null without any. */
function pickVoice(gender, language) {
  const voices = voicesFor(language);
  const hints = gender === 'female' ? FEMALE_VOICE_HINTS : MALE_VOICE_HINTS;
  // 'female' contains 'male', so whole words are compared and female names are excluded for men.
  const matching = voices.filter((voice) => nameMatches(voice.name, hints)
    && (gender === 'female' || !nameMatches(voice.name, FEMALE_VOICE_HINTS)));
  if (matching.length > 0) return { voice: matching[Math.floor(Math.random() * matching.length)], pitch: 1 };
  return { voice: voices[0] || null, pitch: FALLBACK_PITCH[gender] };
}

/** A random male or female referee for speak(): { language, voice, pitch }, null without speech. */
export function pickReferee() {
  if (typeof window === 'undefined' || !window.speechSynthesis) return null;
  const gender = Math.random() < 0.5 ? 'female' : 'male';
  const language = spokenLanguage();
  return { language, ...pickVoice(gender, language) };
}

/**
 * Speak, unless muted. `buildText` gets the translation function t(english, params) of the
 * language that is spoken and returns the text. `referee`: keeps the voice over several calls.
 */
export function speak(buildText, referee = pickReferee()) {
  if (muted || !referee) return;
  const { language, voice, pitch } = referee;
  const utterance = new SpeechSynthesisUtterance(buildText((text, params) => I18N.tIn(language, text, params)));
  if (voice) { utterance.voice = voice; utterance.lang = voice.lang; } else { utterance.lang = I18N.speechTag(language); }
  utterance.pitch = pitch;
  utterance.volume = masterVolume;
  window.speechSynthesis.speak(utterance);
}

// Some browsers load the voice list asynchronously; touching it early starts that load.
if (typeof window !== 'undefined' && window.speechSynthesis) {
  try { window.speechSynthesis.getVoices(); } catch (e) {}
}

export function isMuted() { return muted; }

export function getMasterVolume() { return masterVolume; }

/** Set the player's volume (0..1, the settings menu's slider) and remember it for later games. */
export function setMasterVolume(volume) {
  masterVolume = Math.min(1, Math.max(0, Number(volume) || 0));
  try { localStorage.setItem(VOLUME_STORAGE_KEY, String(masterVolume)); } catch (e) {}
  for (const element of liveTracks) element.volume = atmosphereVolume();
}

/** Mute or unmute every sound of this page; unlike the volume this is not remembered. */
export function setMuted(nextMuted) {
  muted = !!nextMuted;
  for (const element of liveTracks) element.muted = muted;
  updateMuteButton();
}

function updateMuteButton() {
  if (!muteButton) return;
  muteButton.innerHTML = muted ? '🔇' : '🔊';
  I18N.mark(muteButton, { title: muted ? 'Unmute' : 'Mute' });
}

/** Create the mute button on the first call. */
export function ensureMuteButton() {
  if (muteButton) return;
  const btn = document.createElement('button');
  btn.id = 'muteButton';
  btn.style.cssText = buttonStyle(MUTE_BUTTON_TOP);
  btn.addEventListener('mouseenter', () => {
    btn.style.borderColor = 'rgba(255,255,255,0.6)';
    btn.style.transform = 'scale(1.05)';
  });
  btn.addEventListener('mouseleave', () => {
    btn.style.borderColor = 'rgba(255,255,255,0.3)';
    btn.style.transform = 'scale(1)';
  });
  onActivate(btn, () => {
    setMuted(!muted);
    // The tap is itself a gesture, so it can double as the autoplay unlock.
    if (!muted) startAtmosphere().catch(() => {});
  });
  document.body.appendChild(btn);
  muteButton = btn;
  updateMuteButton();
}
