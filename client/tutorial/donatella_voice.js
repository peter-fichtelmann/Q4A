// Donatella's voice: recordings of a lynx that speaks (made by tools/donatella_voice.py), with a meow
// or a trill before the words and purring below and after them; these three are synthesised here.
// What has no recording, like a text that was just changed, is read by a female voice of the browser
// with a lynx accent ("nyow", "myore").
//
// A text is spoken phrase by phrase. So a referee call (js_game-client/audio.js), which uses the
// speech queue of the browser, waits for one phrase of the browser voice at most; a recording makes
// way at once. A phrase that a call cut off is said again.

import { pickVoice, spokenLanguage } from '../js_game-client/voices.js';
import { QUIPS } from './donatella.js';

const RECORDINGS = '/client/assets/voice/donatella';
const RECORDING_VOLUME = 0.9;
const OFF_STORAGE_KEY = 'q4a_donatella_voice';
const MASTER_VOLUME_STORAGE_KEY = 'q4a_master_volume'; // slider in the game's settings, see audio.js

// Pitch of the phrases in turn, on top of that of the voice.
const PITCHES = [1.4, 1.25, 1.5, 1.3];
const EXCITED_PITCH = 0.15; // added for ! and ?
const MAX_PITCH = 1.7;       // squeaky above
const RATE = 0.98;
const PHRASE_ATTEMPTS = 3;   // a phrase that was cut off this often is left out
const VOICE_LIST_WAIT_MS = 1000;
const FREE_CHECK_MS = 100;

const MEOW_SECONDS = 0.75;
const TRILL_SECONDS = 0.38;
const MEOW_VOLUME = 0.3;
const TRILL_VOLUME = 0.22;
const PURR_VOLUME = 0.08;       // below the words
const PURR_END_VOLUME = 0.25;    // after the last one
const PURR_END_SECONDS = 1.3;
const PURR_HERTZ = 26;

// How a language is pronounced: `glide` follows an n or m at the beginning of a word ("now" ->
// "nyow"), `words` are exceptions, `icons` says what the symbols in the texts are called.
// A language without an entry is spoken without the accent.
const ACCENTS = {
    en: {
        glide: 'y',
        words: { move: 'mewve', moves: 'mewves', moving: 'mewving', new: 'nyew', perfect: 'purrfect', name: 'nyame' },
        icons: {
            '🎥': 'the camera button', '🛡': 'the shield button', '🚩': 'the flag button', '📋': 'the clipboard button',
            '⚙': 'the gear', '⇆': 'the sideways arrows', '⇅': 'the up and down arrows', '/': ' or ',
        },
    },
    de: {
        glide: 'j',
        words: {},
        icons: {
            '🎥': 'das Kamerasymbol', '🛡': 'das Schildsymbol', '🚩': 'das Flaggensymbol', '📋': 'das Klemmbrett',
            '⚙': 'das Zahnrad', '⇆': 'die Pfeile zur Seite', '⇅': 'die Pfeile nach oben und unten', '/': ' oder ',
        },
    },
};

let isOn = true;
try { isOn = localStorage.getItem(OFF_STORAGE_KEY) !== 'off'; } catch (e) { /* ignore */ }
let muted = false; // the mute button of the game page

// What the bubble on screen says: { build, happy, key, phrases, next, attempts }; null without one.
let speech = null;
// Hints of this bubble: English text -> function that builds it. Each one is said once.
const hints = new Map();
// Changes whenever something else is to be said: whatever still runs for an old value gives up.
let session = 0;
// Referenced until the next one: Chrome drops the events of an utterance that was garbage collected.
let utterance = null;
let isTalking = false;       // `utterance` was handed to the browser and has not ended
let wantsGesture = false;    // the browser blocks sound until the trainee does something
let donatella = null;        // { language, voice, pitch, recordings }
let recording = null;        // the AudioBufferSourceNode that is playing

// ---- text ----

/** The translation function t(english, params) of a language. */
const translator = (language) => Object.assign((text, params) => I18N.tIn(language, text, params), { spoken: true });
const english = translator('en');

/** The lines of a text as one string. */
function joined(text) {
    return Array.isArray(text) ? text.join(' ') : (text || '');
}

/** A text of the bubbles as it is spoken in `language`. */
export function catSpeech(text, language) {
    const accent = ACCENTS[language];
    let result = text.replace(/\s+/g, ' ');
    // German gender forms: Dein:e -> Deine, der:die -> der die, Spieler:innen -> Spieler innen
    result = result.replace(/(\p{L}):(\p{L}+)/gu, (match, before, after) => (
        /^[enrs]$/.test(after) ? before + after : `${before} ${after}`));
    if (accent) {
        // "Q (or ⇆)": the key is enough
        result = result.replace(/ ?\([^()]*[🎥🛡🚩📋⚙⇆⇅][^()]*\)/gu, '');
        for (const [icon, name] of Object.entries(accent.icons)) result = result.replaceAll(icon, name);
    }
    result = result
        .replace(/[\p{Extended_Pictographic}\uFE0F"„“”]/gu, '')
        .replace(/WASD/g, 'W, A, S, D')
        .replace(/CPU/g, 'computer')
        .replace(/\p{Lu}{3,}/gu, (word) => word.toLowerCase()) // CLAIM would be spelled out
        .replace(/ [—–·] /g, ', ');
    if (accent) {
        result = result.replace(/\p{L}+/gu, (word) => {
            const own = accent.words[word.toLowerCase()];
            if (own) return /^\p{Lu}/u.test(word) ? own[0].toUpperCase() + own.slice(1) : own;
            return word.replace(/^([nm])(?=[aeiouäöü]\p{L})/iu, `$1${accent.glide}`);
        });
    }
    return result.trim();
}

/** The sentences of a text and their parts at a colon. phrases_of() in tools/donatella_voice.py must do the same. */
export function phrasesOf(text) {
    return (text.replace(/\s+/g, ' ').match(/.+?(?:[.!?…:]+(?=\s|$)|$)/gu) || [])
        .map((phrase) => phrase.trim())
        .filter((phrase) => /[\p{L}\d]/u.test(phrase));
}

// ---- recordings ----

const indexes = new Map(); // language -> promise of { phrase: file name }, null without recordings
const buffers = new Map(); // address -> promise of the AudioBuffer, null when it cannot be loaded

function loadIndex(language) {
    if (!indexes.has(language)) {
        indexes.set(language, fetch(`${RECORDINGS}/${language}/index.json`)
            .then((response) => (response.ok ? response.json() : null))
            .catch(() => null));
    }
    return indexes.get(language);
}

/** The recording of phrase number `index` of the current speech, null when there is none. */
function loadRecording(index) {
    const phrase = speech.phrases[index];
    const { language, recordings } = donatella;
    if (!audio || !recordings || !Object.prototype.hasOwnProperty.call(recordings, phrase)) return Promise.resolve(null);
    const address = `${RECORDINGS}/${language}/${recordings[phrase]}`;
    if (!buffers.has(address)) {
        buffers.set(address, fetch(address)
            .then((response) => (response.ok ? response.arrayBuffer() : Promise.reject(new Error(response.statusText))))
            .then((data) => audio.decodeAudioData(data))
            .catch(() => { buffers.delete(address); return null; }));
    }
    return buffers.get(address);
}

// ---- meow, trill and purr ----

let audio = null; // the AudioContext, created with the first sound
let purring = null; // { gain, stop(seconds) }

function masterVolume() {
    let stored = NaN;
    try { stored = parseFloat(localStorage.getItem(MASTER_VOLUME_STORAGE_KEY)); } catch (e) { /* ignore */ }
    return Number.isFinite(stored) ? Math.min(1, Math.max(0, stored)) : 1;
}

/** The running AudioContext, null without Web Audio. */
function wakeAudio() {
    const ContextClass = window.AudioContext || window.webkitAudioContext;
    if (!ContextClass) return null;
    if (!audio) audio = new ContextClass();
    if (audio.state !== 'running') audio.resume().catch(() => {});
    return audio;
}

/** Move `param` through [[fraction of the duration, value], ...]. */
function glideThrough(param, points, start, duration) {
    points.forEach(([at, value], index) => {
        if (index === 0) param.setValueAtTime(value, start);
        else param.linearRampToValueAtTime(value, start + at * duration);
    });
}

/**
 * A cat's call: a buzzing tone through three resonances of the mouth, which opens and closes.
 * tone, loudness: points for glideThrough(); formants: [points of the frequency, Q, level] each.
 */
function call(ctx, out, start, duration, { tone, loudness, formants, flutter }) {
    const source = ctx.createOscillator();
    source.type = 'sawtooth';
    glideThrough(source.frequency, tone, start, duration);
    const envelope = ctx.createGain();
    glideThrough(envelope.gain, loudness, start, duration);
    const sources = [source];
    for (const [points, q, level] of formants) {
        const mouth = ctx.createBiquadFilter();
        mouth.type = 'bandpass';
        mouth.Q.value = q;
        glideThrough(mouth.frequency, points, start, duration);
        const gain = ctx.createGain();
        gain.gain.value = level;
        source.connect(mouth).connect(gain).connect(envelope);
    }
    let end = envelope;
    if (flutter) { // the rolling r of a trill
        const roll = ctx.createGain();
        roll.gain.value = 0.55;
        const roller = ctx.createOscillator();
        roller.frequency.value = flutter;
        const depth = ctx.createGain();
        depth.gain.value = 0.45;
        roller.connect(depth).connect(roll.gain);
        end = envelope.connect(roll);
        sources.push(roller);
    }
    end.connect(out);
    for (const node of sources) { node.start(start); node.stop(start + duration); }
}

/** "Meow": m, i, a wide open a, and u while the pitch falls. */
export function meow(ctx, out, start) {
    const pitch = 0.92 + 0.16 * Math.random();
    call(ctx, out, start, MEOW_SECONDS, {
        tone: [[0, 430], [0.25, 640], [0.45, 690], [1, 400]].map(([at, hertz]) => [at, hertz * pitch]),
        loudness: [[0, 0], [0.12, 0.35], [0.35, 1], [0.6, 0.85], [1, 0]],
        formants: [
            [[[0, 350], [0.2, 450], [0.45, 1050], [0.7, 850], [1, 450]], 3, 1],
            [[[0, 1300], [0.2, 2400], [0.45, 1700], [0.7, 1250], [1, 850]], 5, 0.8],
            [[[0, 2800], [0.45, 3100], [1, 2700]], 7, 0.35],
        ],
    });
}

/** "Mrrp?": the short rolling sound with which cats greet. */
export function trill(ctx, out, start) {
    const pitch = 0.92 + 0.16 * Math.random();
    call(ctx, out, start, TRILL_SECONDS, {
        tone: [[0, 330], [0.5, 400], [1, 620]].map(([at, hertz]) => [at, hertz * pitch]),
        loudness: [[0, 0], [0.15, 0.8], [0.8, 1], [1, 0]],
        formants: [
            [[[0, 400], [1, 700]], 2, 1],
            [[[0, 1200], [1, 1800]], 4, 0.5],
        ],
        flutter: 27,
    });
}

/** Purring from `start` on: noise in pulses, breathing in and out. Returns { gain, stop(at) }. */
export function purr(ctx, out, start) {
    const seconds = 2;
    const buffer = ctx.createBuffer(1, seconds * ctx.sampleRate, ctx.sampleRate);
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) {
        // each pulse of the throat rings out quickly
        const phase = (i / ctx.sampleRate * PURR_HERTZ) % 1;
        samples[i] = (Math.random() * 2 - 1) * Math.exp(-6 * phase);
    }
    const noise = ctx.createBufferSource();
    noise.buffer = buffer;
    noise.loop = true;
    const throat = ctx.createBiquadFilter(); // high enough for the speakers of a laptop
    throat.type = 'bandpass';
    throat.frequency.value = 260;
    throat.Q.value = 0.7;
    const breath = ctx.createGain();
    breath.gain.value = 5; // little is left behind the filter
    const breathing = ctx.createOscillator();
    breathing.frequency.value = 0.8;
    const depth = ctx.createGain();
    depth.gain.value = 1.2;
    breathing.connect(depth).connect(breath.gain);
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0, start);
    noise.connect(throat).connect(breath).connect(gain).connect(out);
    noise.start(start);
    breathing.start(start);
    return { gain, stop(at) { noise.stop(at); breathing.stop(at); } };
}

/** Bring the purring to `volume` within `seconds`; it starts and ends as needed. */
function purrAt(volume, seconds) {
    const ctx = audio;
    if (!ctx || (!purring && volume === 0)) return;
    const now = ctx.currentTime;
    if (!purring) purring = purr(ctx, ctx.destination, now);
    const { gain } = purring.gain;
    gain.cancelScheduledValues(now);
    gain.setValueAtTime(gain.value, now);
    gain.linearRampToValueAtTime(volume * masterVolume(), now + seconds);
    if (volume === 0) {
        purring.stop(now + seconds);
        purring = null;
    }
}

let opening = null; // gain of the meow or trill that is playing

/** Meow or trill. Returns its length in seconds. */
function playOpening(happy) {
    const ctx = wakeAudio();
    if (!ctx) return 0;
    opening = ctx.createGain();
    opening.gain.value = (happy ? MEOW_VOLUME : TRILL_VOLUME) * masterVolume();
    opening.connect(ctx.destination);
    (happy ? meow : trill)(ctx, opening, ctx.currentTime + 0.03);
    return happy ? MEOW_SECONDS : TRILL_SECONDS;
}

// ---- speaking ----

/** Whether the browser lets the page be heard; if it does not say so, it is tried. */
function isSoundAllowed() {
    return !navigator.userActivation || navigator.userActivation.hasBeenActive;
}

/** Stop everything that is heard. */
function silence() {
    session += 1;
    wantsGesture = false;
    if (opening) { opening.disconnect(); opening = null; }
    purrAt(0, 0.15);
    stopRecording();
    const synthesis = window.speechSynthesis;
    // A referee call waiting behind the phrase would be cancelled as well: then the phrase may end.
    if (isTalking && synthesis && !synthesis.pending) synthesis.cancel();
    isTalking = false;
}

/** Say the current speech from its beginning, or as soon as the browser allows it. */
function start() {
    silence();
    if (!speech || !isOn || muted || document.hidden) return;
    if (!isSoundAllowed()) { wantsGesture = true; return; }
    const mine = session;
    speech.phrases = null;
    const seconds = playOpening(speech.happy);
    const index = loadIndex(I18N.language);
    setTimeout(async () => {
        const recordings = await index;
        if (recordings) begin(mine, recordings);
        else whenVoicesLoaded(() => begin(mine, null));
    }, seconds * 1000);
}

/** Some browsers load the list of voices late, and without it a man might speak. */
function whenVoicesLoaded(callback) {
    const synthesis = window.speechSynthesis;
    if (!synthesis || synthesis.getVoices().length > 0) { callback(); return; }
    const startedMs = performance.now();
    const timer = setInterval(() => {
        if (synthesis.getVoices().length === 0 && performance.now() - startedMs < VOICE_LIST_WAIT_MS) return;
        clearInterval(timer);
        callback();
    }, 50);
}

/** Build the phrases and speak the first one. recordings: those of the language on screen, or null. */
function begin(mine, recordings) {
    if (mine !== session || (!recordings && !window.speechSynthesis)) return;
    const language = recordings ? I18N.language : spokenLanguage();
    // The same voice for the whole visit.
    if (!donatella || donatella.language !== language || donatella.recordings !== recordings) {
        donatella = { language, recordings, voice: null, pitch: 1 };
    }
    const t = translator(language);
    const { quip, text } = speech.build(t);
    // The meow was heard already.
    const spokenQuip = quip && quip !== t(QUIPS.meow) ? joined(quip) : '';
    speech.phrases = [spokenQuip, joined(text), ...[...hints.values()].map((build) => joined(build(t)))]
        .flatMap(phrasesOf);
    speech.next = 0;
    speech.attempts = 0;
    purrAt(PURR_VOLUME, 0.5);
    speakNext(mine);
}

/** Whether the referee (or the browser voice) is speaking. */
function isSomebodySpeaking() {
    const synthesis = window.speechSynthesis;
    return Boolean(synthesis && (synthesis.speaking || synthesis.pending));
}

/** Speak the next phrase once nobody else is speaking; purr after the last one. */
async function speakNext(mine) {
    if (mine !== session) return;
    if (speech.next >= speech.phrases.length) {
        purrAt(PURR_END_VOLUME, 0.3);
        setTimeout(() => { if (mine === session) purrAt(0, 0.6); }, PURR_END_SECONDS * 1000);
        return;
    }
    const buffer = await loadRecording(speech.next);
    if (mine !== session) return;
    if (isSomebodySpeaking()) {
        setTimeout(() => speakNext(mine), FREE_CHECK_MS);
        return;
    }
    if (buffer) {
        if (speech.next + 1 < speech.phrases.length) loadRecording(speech.next + 1); // without a gap
        playRecording(mine, buffer);
    } else if (window.speechSynthesis) speakWithBrowser(mine);
    else phraseEnded(mine);
}

function phraseEnded(mine) {
    if (mine !== session) return;
    speech.next += 1;
    speech.attempts = 0;
    speakNext(mine);
}

/** The referee spoke into a phrase: it comes after the call. */
function phraseCutOff(mine) {
    if (mine !== session) return;
    speech.attempts += 1;
    if (speech.attempts < PHRASE_ATTEMPTS) setTimeout(() => speakNext(mine), FREE_CHECK_MS);
    else phraseEnded(mine);
}

function stopRecording() {
    if (!recording) return;
    recording.onended = null;
    recording.stop();
    recording = null;
}

function playRecording(mine, buffer) {
    const source = audio.createBufferSource();
    source.buffer = buffer;
    const gain = audio.createGain();
    gain.gain.value = RECORDING_VOLUME * masterVolume();
    source.connect(gain).connect(audio.destination);
    recording = source;
    const referee = setInterval(() => {
        if (recording !== source) { clearInterval(referee); return; }
        if (!isSomebodySpeaking()) return;
        clearInterval(referee);
        stopRecording();
        phraseCutOff(mine);
    }, FREE_CHECK_MS);
    source.onended = () => {
        clearInterval(referee);
        recording = null;
        phraseEnded(mine);
    };
    source.start();
}

/** Without a recording: a female voice of the browser. */
function speakWithBrowser(mine) {
    const { language } = donatella;
    if (!donatella.voice) Object.assign(donatella, pickVoice('female', language, true));
    const { voice, pitch } = donatella;
    const phrase = speech.phrases[speech.next];
    utterance = new SpeechSynthesisUtterance(catSpeech(phrase, language));
    if (voice) utterance.voice = voice;
    utterance.lang = voice ? voice.lang : I18N.speechTag(language);
    utterance.pitch = Math.min(MAX_PITCH, pitch * PITCHES[speech.next % PITCHES.length] + (/[!?]$/.test(phrase) ? EXCITED_PITCH : 0));
    utterance.rate = RATE;
    utterance.volume = masterVolume();
    utterance.onend = () => {
        if (mine !== session) return;
        isTalking = false;
        phraseEnded(mine);
    };
    utterance.onerror = (event) => {
        if (mine !== session) return;
        isTalking = false;
        if (event.error === 'not-allowed') {
            silence();
            wantsGesture = true;
        } else if (event.error === 'interrupted' || event.error === 'canceled') phraseCutOff(mine);
        else phraseEnded(mine);
    };
    isTalking = true;
    window.speechSynthesis.speak(utterance);
}

/**
 * Donatella says the text of a new bubble instead of what it said before. `build` gets a
 * translation function t(english, params), as the spoken language may differ from the one on screen
 * (see spokenLanguage()), and returns { quip, text }; t.spoken is true for it.
 * happy: begin with a meow instead of a trill; onlyIfNew: go on when the text is the same as before.
 */
export function say(build, { happy = false, onlyIfNew = false } = {}) {
    const { quip, text } = build(english);
    const key = `${joined(quip)}\n${joined(text)}`;
    if (onlyIfNew && speech && speech.key === key) return;
    hints.clear();
    speech = { build, happy, key, phrases: null, next: 0, attempts: 0 };
    start();
}

/** Say the hint of the bubble after its text. A hint that was said already is not repeated. */
export function sayHint(build) {
    const key = joined(build(english)).trim();
    if (!speech || !key || hints.has(key)) return;
    hints.set(key, build);
    if (!speech.phrases) return; // begin() takes it along, if there is anything to hear
    const { language } = donatella;
    const wasFinished = speech.next >= speech.phrases.length;
    speech.phrases.push(...phrasesOf(joined(build(translator(language)))));
    if (wasFinished && isOn && !muted) {
        session += 1; // the end of the purring is off
        purrAt(PURR_VOLUME, 0.3);
        speakNext(session);
    }
}

/** The bubble is closed. */
export function hush() {
    speech = null;
    hints.clear();
    silence();
}

// ---- button ----

function updateButton(button) {
    const title = I18N.t(isOn ? "Turn Donatella's voice off" : "Turn Donatella's voice on");
    button.textContent = isOn ? '🔊' : '🔇';
    if (button.dataset.withLabel) button.textContent += ` ${title}`;
    else button.dataset.tip = title;
    button.setAttribute('aria-label', title);
}

function updateButtons() {
    document.querySelectorAll('.tut-voice').forEach(updateButton);
}

/** A button that turns the voice on and off, which this browser remembers. */
export function voiceButton({ withLabel = false } = {}) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'tut-voice';
    if (withLabel) button.dataset.withLabel = '1';
    button.addEventListener('click', () => {
        isOn = !isOn;
        try { localStorage.setItem(OFF_STORAGE_KEY, isOn ? 'on' : 'off'); } catch (e) { /* ignore */ }
        updateButtons();
        start();
    });
    updateButton(button);
    return button;
}

// ---- events of the page ----

function onGesture(event) {
    // Not for the button itself: turning the voice off must not start it first.
    if (event.target instanceof Element && event.target.closest('.tut-voice')) return;
    if (wantsGesture && isSoundAllowed()) start();
}
for (const name of ['pointerdown', 'pointerup', 'click', 'keydown']) window.addEventListener(name, onGesture, true);

document.addEventListener('language-changed', updateButtons);
document.addEventListener('mute-changed', (event) => {
    muted = event.detail.muted;
    if (muted) silence();
});
document.addEventListener('visibilitychange', () => { if (document.hidden) silence(); });
// The browser would go on speaking on the next page.
window.addEventListener('pagehide', silence);
