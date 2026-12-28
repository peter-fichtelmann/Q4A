// Background of the game page (music during the line-up, the crowd bed from "Sticks up!" on), the
// cheer for a goal or a flag-runner catch, the referee's voice (speak) and the mute button.
// setBackground() says what should play; while the browser blocks audio it starts with the next gesture.
//
// A beat makes the crowd swell: the bed jumps to 1.75x and fades back over 1s. A beater catching an
// opponent dodgeball does the same with 1.5x.
//
// One atmosphere track plays at half volume; 1.5s before it ends a different one
// starts, so the two overlap briefly and the bed never drops to silence.
//
// Imports player_switch.js only for the shared button styling. It must not import
// network.js: network.js imports this module to mount the mute button, so that
// would create a module cycle.

import { buttonStyle } from './player_switch.js';
import { onActivate } from './utils.js';
import { flyingDodgeballTeam, isCaughtByOpponent } from './palette.js';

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

const LINE_UP_MUSIC = '/client/assets/music/battleThemeA.mp3';

const ATMOSPHERE_VOLUME = 0.5;
const MUSIC_VOLUME = 0.4;
// Ends within the quiet phase before "Sticks down!" (Config.STARTUP_QUIET_TIME).
const BACKGROUND_FADE_MS = 1200;
const FADE_STEP_MS = 40;
const EVENT_VOLUME = 1.0;
const WHISTLE_VOLUME = 0.5;
const WHISTLE_SECONDS = 0.55;
const CROSSFADE_LEAD_SECONDS = 1.5;
const BEAT_SWELL_FACTOR = 1.75;
const CATCH_SWELL_FACTOR = 1.5;
const SWELL_FADE_MS = 1000;
// A third-dodgeball interference penalty also knocks a player out. Its
// penalty_turnover message is broadcast just before the state that shows the
// knockout, so knockouts this soon after one are not taken for a beat.
const INTERFERENCE_SUPPRESS_MS = 500;

// Browsers refuse to start audio before the user has interacted with the page,
// so playback waits for one of these.
const UNLOCK_EVENTS = ['pointerdown', 'touchstart', 'keydown'];

// Continues the fullscreen / player-switch button column.
const MUTE_BUTTON_TOP = 154;

// What should be heard in the background: 'music', 'crowd' or null.
let background = null;
let started = false;
let music = null;
// Elements on their way out. Kept so muting reaches them.
const fadingElements = new Set();
// Crowd track loaded ahead of the start of the game: { index, element }.
let preparedTrack = null;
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
// Team of each dodgeball in flight (id -> letter or null) as of the previous state, to spot catches.
const lastFlyingTeam = new Map();
let swellStartMs = null;
let swellPeak = BEAT_SWELL_FACTOR;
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

/** How much louder than usual the bed is right now, 1 without a swell. */
function swellFactor() {
  if (swellStartMs === null) return 1;
  const progress = (performance.now() - swellStartMs) / SWELL_FADE_MS;
  return progress >= 1 ? 1 : swellPeak + (1 - swellPeak) * progress;
}

/** Bed volume right now: the base level, raised while a swell fades out. */
function atmosphereVolume() {
  return Math.min(1, baseAtmosphereVolume() * swellFactor());
}

/** Set the bed's volume once per animation frame until the swell has faded out. */
function applySwellFrame() {
  const volume = atmosphereVolume();
  for (const element of liveTracks) element.volume = volume;
  if (swellFactor() === 1) {
    swellStartMs = null;
    swellFrame = null;
    return;
  }
  swellFrame = requestAnimationFrame(applySwellFrame);
}

/** Jump the bed to `peak` times its volume and fade it back to normal over 1s; a new swell restarts it, unless the last one is still louder. */
export function swellAtmosphere(peak = BEAT_SWELL_FACTOR) {
  if (swellFactor() > peak) return;
  swellPeak = peak;
  swellStartMs = performance.now();
  if (swellFrame === null) applySwellFrame();
  else for (const element of liveTracks) element.volume = atmosphereVolume();
}

/** Play one atmosphere track and chain the next one to its end. Resolves once it plays. */
function playTrack(index) {
  const element = preparedTrack && preparedTrack.index === index ? preparedTrack.element : new Audio(ATMOSPHERE_TRACKS[index]);
  preparedTrack = null;
  element.volume = atmosphereVolume();
  element.muted = muted;
  element.preload = 'auto';
  liveTracks.add(element);

  let successorStarted = false;
  const startSuccessor = () => {
    // A track that is not live anymore was stopped or is fading out.
    if (successorStarted || !liveTracks.has(element)) return;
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
    startSuccessor();
    liveTracks.delete(element);
  });

  return toPromise(element.play());
}

/** Fade an element out and stop it. */
function fadeOut(element) {
  const startMs = performance.now();
  const startVolume = element.volume;
  fadingElements.add(element);
  const timer = setInterval(() => {
    const progress = (performance.now() - startMs) / BACKGROUND_FADE_MS;
    if (progress < 1) {
      element.volume = startVolume * (1 - progress);
      return;
    }
    clearInterval(timer);
    element.pause();
    fadingElements.delete(element);
  }, FADE_STEP_MS);
}

/** Start the music of the line-up. Idempotent; rejects while autoplay is still blocked. */
function startMusic() {
  if (music && !music.paused) return Promise.resolve();
  if (!music) {
    music = new Audio(LINE_UP_MUSIC);
    music.loop = true;
    music.volume = MUSIC_VOLUME * masterVolume;
    music.muted = muted;
  }
  // A blocked element is kept for the next try: a second one for the same file may wait for the first.
  return toPromise(music.play());
}

/** Play what setBackground() asked for, unless it plays already. Rejects while autoplay is still blocked. */
function playBackground() {
  if (background === 'music') return startMusic();
  if (background === 'crowd') return startAtmosphere();
  return Promise.resolve();
}

/** Change the background to 'music', 'crowd' or null (silence); what played before fades out. */
export function setBackground(next) {
  if (next === background) return;
  background = next;
  if (next !== 'music' && music) {
    fadeOut(music);
    music = null;
  }
  if (next !== 'crowd' && liveTracks.size > 0) {
    const tracks = [...liveTracks];
    liveTracks.clear();
    started = false;
    tracks.forEach(fadeOut);
  }
  playBackground().catch(() => {}); // the next gesture tries again
}

/** Load the crowd and wake up the whistle, so that both are heard without delay at "Sticks up!". */
export function prepareGameStart() {
  if (!preparedTrack && !started) {
    const index = Math.floor(Math.random() * ATMOSPHERE_TRACKS.length);
    const element = new Audio(ATMOSPHERE_TRACKS[index]);
    element.preload = 'auto';
    element.load();
    preparedTrack = { index, element };
  }
  wakeWhistle();
}

/** Start the crowd bed. Idempotent; rejects while autoplay is still blocked. */
function startAtmosphere() {
  if (started) return Promise.resolve();
  started = true;
  const index = preparedTrack ? preparedTrack.index : Math.floor(Math.random() * ATMOSPHERE_TRACKS.length);
  const [blocked] = liveTracks; // from an earlier try
  return (blocked ? toPromise(blocked.play()) : playTrack(index)).catch((err) => {
    if (background === 'crowd') started = false; // still blocked, a later gesture tries again
    throw err;
  });
}

/**
 * Start the background with a user gesture if the browser blocked it before. Listens for as long as
 * the page is open: some browsers block every new element, so also the crowd after the music.
 */
export function unlockOnGesture() {
  if (unlockRegistered) return;
  unlockRegistered = true;
  const onGesture = () => { playBackground().catch(() => {}); };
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

/** Get the audio context of the whistle running, which takes a moment. Returns null without Web Audio. */
function wakeWhistle() {
  const ContextClass = window.AudioContext || window.webkitAudioContext;
  if (!ContextClass) return null;
  if (!whistleContext) whistleContext = new ContextClass();
  whistleContext.resume().catch(() => {});
  return whistleContext;
}

/** One short blast of the referee's whistle, at the player's master volume. Synthesised, there is no recording. */
export function playWhistle() {
  if (muted) return;
  const ctx = wakeWhistle();
  if (!ctx) return;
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

/** The smaller swell for a beater catching an opponent dodgeball. */
export function swellForCatch() {
  swellAtmosphere(CATCH_SWELL_FACTOR);
}

/** Swell the crowd whenever a beater caught an opponent dodgeball. The first state only sets the baseline. */
export function noteDodgeballCatches(balls) {
  if (!balls) return;
  let caught = false;
  for (const [id, ball] of Object.entries(balls)) {
    if (isCaughtByOpponent(lastFlyingTeam.has(id) ? lastFlyingTeam.get(id) : null, ball)) caught = true;
    lastFlyingTeam.set(id, flyingDodgeballTeam(ball));
  }
  if (caught) swellForCatch();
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
function pickVoice(gender, language, preferInstalled) {
  const all = voicesFor(language);
  const installed = all.filter((voice) => voice.localService);
  const voices = preferInstalled && installed.length > 0 ? installed : all;
  const hints = gender === 'female' ? FEMALE_VOICE_HINTS : MALE_VOICE_HINTS;
  // 'female' contains 'male', so whole words are compared and female names are excluded for men.
  const matching = voices.filter((voice) => nameMatches(voice.name, hints)
    && (gender === 'female' || !nameMatches(voice.name, FEMALE_VOICE_HINTS)));
  if (matching.length > 0) return { voice: matching[Math.floor(Math.random() * matching.length)], pitch: 1 };
  return { voice: voices[0] || null, pitch: FALLBACK_PITCH[gender] };
}

/**
 * A random male or female referee for speak(): { language, voice, pitch, onsetMs }, null without speech.
 * preferInstalled: rather no online voice, which take longer and not always the same time to answer.
 * onsetMs: how long the voice took from speak() to the first word the last time, null if not known.
 */
export function pickReferee({ preferInstalled = false } = {}) {
  if (typeof window === 'undefined' || !window.speechSynthesis) return null;
  const gender = Math.random() < 0.5 ? 'female' : 'male';
  const language = spokenLanguage();
  return { language, ...pickVoice(gender, language, preferInstalled), onsetMs: null };
}

// Referenced until the next one: Chrome drops the events of an utterance that was garbage collected.
let lastUtterance = null;

/** Measure referee.onsetMs with this utterance, which is about to be spoken. */
function measureOnset(utterance, referee) {
  if (window.speechSynthesis.speaking || window.speechSynthesis.pending) return; // it has to wait for others
  const askedMs = performance.now();
  let wordHeard = false;
  utterance.onstart = () => { if (!wordHeard) referee.onsetMs = performance.now() - askedMs; };
  // Voices begin with about 0.1 s of silence. The installed ones report the sentence at its start
  // and the first word, also with index 0, when it is heard; online voices report neither.
  utterance.onboundary = (event) => {
    if (event.charIndex !== 0) return;
    referee.onsetMs = performance.now() - askedMs;
    wordHeard = true;
  };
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
  measureOnset(utterance, referee);
  lastUtterance = utterance;
  window.speechSynthesis.speak(utterance);
}

/** Load the voice of `referee` with something nobody hears: the first words of a voice can take a second. */
export function wakeReferee(referee) {
  if (muted || !referee) return;
  const utterance = new SpeechSynthesisUtterance('a');
  if (referee.voice) { utterance.voice = referee.voice; utterance.lang = referee.voice.lang; }
  utterance.volume = 0;
  utterance.rate = 2;
  window.speechSynthesis.speak(utterance);
}

/** Stop what is spoken or waits to be spoken, so that the next words are not late. */
export function interruptSpeech() {
  const synthesis = window.speechSynthesis;
  if (synthesis && (synthesis.speaking || synthesis.pending)) synthesis.cancel();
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
  if (music) music.volume = MUSIC_VOLUME * masterVolume;
}

/** Mute or unmute every sound of this page; unlike the volume this is not remembered. */
export function setMuted(nextMuted) {
  muted = !!nextMuted;
  for (const element of [...liveTracks, ...fadingElements]) element.muted = muted;
  if (music) music.muted = muted;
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
    if (!muted) playBackground().catch(() => {});
  });
  document.body.appendChild(btn);
  muteButton = btn;
  updateMuteButton();
}
