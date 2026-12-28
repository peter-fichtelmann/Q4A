// The browser's speech voices: which language to speak and which male or female voice to take.
// Used by the referee (audio.js) and Donatella (tutorial/donatella_voice.js). It imports nothing,
// so that the pages without the game can load it too.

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
export function spokenLanguage() {
  const language = I18N.language;
  if (window.speechSynthesis.getVoices().length === 0 || voicesFor(language).length > 0) return language;
  return 'en';
}

/** A voice for `language` and the pitch to use for `gender`; `voice` is null without any. */
export function pickVoice(gender, language, preferInstalled) {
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

// Some browsers load the voice list asynchronously; touching it early starts that load.
if (typeof window !== 'undefined' && window.speechSynthesis) {
  try { window.speechSynthesis.getVoices(); } catch (e) {}
}
