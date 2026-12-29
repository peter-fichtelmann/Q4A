"""
How Donatella speaks: a text-to-speech voice reads a phrase and is then turned into a lynx:
    accent    "now" -> "nyow", "loud" -> "lyoud": a y after n and m at the start of a word and before "ow"
    pitch     high, with wide swings; stressed vowels rise and fall like a small meow, and the last
              one of a phrase is drawn out into a long one
    head      resonances of a smaller head
Used for the recordings of the tutorial (tools/donatella_voice.py) and for the names that trainees
enter (name_recorder.py). The packages it needs are in requirements-voice.txt.
"""

import hashlib
import re
from pathlib import Path

import numpy as np

VOICES = {"en": "en_US-ljspeech-medium.onnx", "de": "de_DE-kerstin-medium.onnx"}

# How symbols are read. Keep the names like those in client/tutorial/donatella_voice.js.
ICONS = {
    "en": {"🎥": "the camera button", "🛡": "the shield button", "🚩": "the flag button", "📋": "the clipboard button",
           "⚙": "the gear", "⇆": "the sideways arrows", "⇅": "the up and down arrows", "/": " or "},
    "de": {"🎥": "das Kamerasymbol", "🛡": "das Schildsymbol", "🚩": "das Flaggensymbol", "📋": "das Klemmbrett",
           "⚙": "das Zahnrad", "⇆": "die Pfeile zur Seite", "⇅": "die Pfeile nach oben und unten", "/": " oder "},
}

# English terms in the German texts, which the German voice would read letter by letter ("Te-am").
# Beginnings of words; the rest of the word is read in German.
ENGLISH_IN_GERMAN = {
    "team": "tˈiːm", "chaser": "tʃˈeɪsɜ", "beater": "bˈiːtɜ", "beaten": "bˈiːtən", "beat": "bˈiːt",
    "seeker": "sˈiːkɜ", "keeper": "kˈiːpɜ", "runner": "ɹˈanɜ", "coach": "kˈoʊtʃ", "trainee": "tɹeɪnˈiː",
    "referee": "ɹˌɛfəɹˈiː", "joystick": "dʒˈɔɪstɪk", "stick": "stˈɪk", "hoop": "hˈuːp",
    "dodgeball": "dˈɔdʒbɔːl", "dodgebäll": "dˈɔdʒbˌɛl", "volleyball": "vˈɔlibˌal", "volleybäll": "vˈɔlibˌɛl",
    "quadball": "kwˈɔdbɔːl", "flag": "flˈɛɡ", "live": "lˈaɪv", "dead": "dˈɛd", "reset": "ɹˈiːsɛt", "used": "jˈuːzd",
    "turnover": "tˈɜːnoʊvɜ", "countdown": "kˈaʊntdaʊn", "tackle": "tˈɛkl", "tackel": "tˈɛkəl", "focus": "fˈoʊkəs",
    "high guard": "hˈaɪ ɡˈɑːd", "get control": "ɡˈɛt kəntɹˈoʊl", "cherry pick": "tʃˈɛɹi pˈɪk", "ready go": "ɹˈɛdi ɡˈoʊ",
    "unloaded attack": "ʌnlˈoʊdɪd ətˈɛk", "stalled ball": "stˈɔːld bˈɔːl", "crossing": "kɹˈɔsɪŋ", "drive": "dɹˈaɪv",
}
ENDINGS = {"": "", "s": "s", "n": "n", "e": "ə", "en": "ən", "t": "t", "et": "ət", "eln": "əln", "elt": "əlt"}

FRAME_MS = 5.0
# How much of a cat each voice becomes, as far as it is still understood well (tried out with speech
# recognition: German gets hard to follow with the values of English).
#   pitch: middle of the voice in Hz; head: resonances this much higher;
#   stress_meow: semitones a stressed vowel rises and falls; last_meow: the last stressed one of a phrase
SOUND = {
    "en": {"pitch": 430.0, "head": 1.25, "stress_meow": 4.0, "last_meow": 8.0, "accent": True},
    "de": {"pitch": 385.0, "head": 1.2, "stress_meow": 3.0, "last_meow": 7.5, "accent": False},
}
SWING = 1.5              # how much wider than the original the pitch moves
SPEED = 1.12             # length of the phonemes
LAST_STRETCH = 2.0       # the last stressed vowel gets this much longer

VOWELS = set("aeiouyæøœɐɑɒɔəɘɚɛɜɝɤɨɪɯɵʉʊʌʏ")
STRESS = set("ˈˌ")
CREAK_BELOW = 0.72       # times the middle of the pitch
CREAK_FRAMES = 5
VOWEL_RANGE_DB = 16        # a vowel ends where it is this much quieter than at its loudest
VOICED = set("mnŋlɹrjwɫ")  # besides the vowels: sounds that are always sung with the throat


def is_vowel(phoneme: str) -> bool:
    return phoneme[0] in VOWELS  # some voices have diphthongs as one phoneme


def readable(phrase: str, language: str) -> str:
    """A phrase as the voice has to read it."""
    phrase = re.sub(r"([^\W\d_]):([^\W\d_]+)", lambda m: m.group(1) + ("" if re.fullmatch("[enrs]", m.group(2)) else " ") + m.group(2), phrase)
    phrase = re.sub(r" ?\([^()]*[🎥🛡🚩📋⚙⇆⇅][^()]*\)", "", phrase)  # "Q (or ⇆)": the key is enough
    for icon, name in ICONS[language].items():
        phrase = phrase.replace(icon, name)
    phrase = phrase.replace("WASD", "W, A, S, D").replace("CPU", "computer")
    phrase = re.sub(r"[A-ZÄÖÜ]{3,}", lambda m: m.group().lower(), phrase)
    phrase = re.sub(r" [—–·] ?", ", ", phrase)
    phrase = re.sub(r"[\"„“”🐾🔊\uFE0F()]", "", phrase).strip()
    phrase = re.sub(r"[:…]+$", ".", phrase)
    if language == "de":
        stems = "|".join(sorted(ENGLISH_IN_GERMAN, key=len, reverse=True))
        phrase = re.sub(rf"\b({stems})(\w*)([,.!?;]*)", _say_english, phrase, flags=re.IGNORECASE)
    return phrase


def _say_english(match: re.Match) -> str:
    """An English term as phonemes ([[...]] for piper), together with its German ending or second half."""
    sound = ENGLISH_IN_GERMAN[match[1].lower()]
    if match[2] in ENDINGS:
        return f"[[{sound}{ENDINGS[match[2]]}{match[3]}]]"  # piper would drop punctuation after the ]]
    return f"[[{sound}]] {match[2]}{match[3]}"


# ---- how it sounds ----

def add_accent(phonemes: list[str]) -> list[str]:
    result = []
    for i, phoneme in enumerate(phonemes):
        following = [p for p in phonemes[i:i + 4] if p not in STRESS]
        previous = next((p for p in reversed(result) if p not in STRESS), " ")
        # not in the name of the key V, German "Vau"
        is_key = previous == "f" and "".join(result[-3:]).strip("ˈˌ").strip() in ("f", "fˈ") and (phonemes[i + 2:] or [" "])[0] in " ,.!?"
        if (following[:2] == ["a", "ʊ"] or phoneme == "aʊ") and phoneme not in STRESS and previous != "j" and not is_key:
            # "ow" as in meow; the stress mark stays in front of the vowel
            position = len(result) - 1 if result and result[-1] in STRESS else len(result)
            result.insert(position, "j")
        result.append(phoneme)
        if phoneme in "nm" and previous == " " and len(following) > 1 and is_vowel(following[1]) and following[1][0] not in "iɪ":
            result.append("j")
    return result


def speak(voice, phrase: str, language: str) -> tuple[np.ndarray, list[tuple[str, bool, float, float]]]:
    """The plain voice with the accent: samples and (phoneme, stressed, start, end in s) of each phoneme."""
    from piper_tts.config import SynthesisConfig

    phonemes = [p for sentence in voice.phonemize(readable(phrase, language)) for p in [*sentence, " "]][:-1]
    if SOUND[language]["accent"]:
        phonemes = add_accent(phonemes)
    phonemes = [p for p in phonemes if p in voice.config.phoneme_id_map]
    # not always the same noise, but the same for a phrase
    import onnxruntime
    onnxruntime.set_seed(int(hashlib.sha1(phrase.encode()).hexdigest()[:6], 16))
    audio, lengths = voice.phoneme_ids_to_audio(voice.phonemes_to_ids(phonemes), SynthesisConfig(length_scale=SPEED), include_alignments=True)
    # ids: ^ _ then each phoneme followed by _, then $
    rate = voice.config.sample_rate
    ends = np.cumsum(lengths) / rate
    timing = []
    stressed = False
    for i, phoneme in enumerate(phonemes):
        first = 2 + 2 * i
        start, end = ends[first - 1], ends[min(first + 1, len(ends) - 1)]
        if phoneme in STRESS:
            stressed = True
            continue
        if phoneme == "ː" or (is_vowel(phoneme) and timing and is_vowel(timing[-1][0]) and not stressed):
            # one long vowel or diphthong
            if timing and is_vowel(timing[-1][0]):
                before = timing.pop()
                timing.append((before[0], before[1], before[2], end))
                continue
        timing.append((phoneme, stressed, start, end))
        if is_vowel(phoneme):
            stressed = False
    return audio.astype(np.float64), timing


def hum(audio: np.ndarray, rate: int, frames: int) -> np.ndarray:
    """Loudness below 1 kHz of each frame in dB: high in vowels, low in a t or s."""
    size = int(0.03 * rate)
    middles = (np.arange(frames) * FRAME_MS / 1000 * rate).astype(int)
    padded = np.pad(audio, (size // 2, size))
    windows = padded[middles[:, None] + np.arange(size)] * np.hanning(size)
    power = np.abs(np.fft.rfft(windows, axis=1)[:, 2:int(1000 * size / rate)]) ** 2
    return 10 * np.log10(power.sum(axis=1) + 1e-12)


def find_vowels(timing, loudness: np.ndarray):
    """
    `timing` with the vowels where they are heard. The voice tells when it says which sound, but is
    up to 0.1 s late for vowels: the end of its "i" in "it." is already the t.
    """
    result = []
    previous_end = 0.0
    for phoneme, stressed, start, end in timing:
        if is_vowel(phoneme):
            a = int(previous_end * 1000 / FRAME_MS)
            b = min(len(loudness), int(end * 1000 / FRAME_MS))
            if b - a > 2:
                peak = a + int(np.argmax(loudness[a:b]))
                quiet = loudness[a:b] < loudness[peak] - VOWEL_RANGE_DB
                before, after = np.flatnonzero(quiet[:peak - a]), np.flatnonzero(quiet[peak - a:])
                start = (a + before[-1] + 1 if len(before) else a) * FRAME_MS / 1000
                end = (peak + after[0] if len(after) else b) * FRAME_MS / 1000
        result.append((phoneme, stressed, start, end))
        previous_end = max(previous_end, end)
    return result


def steady_pitch(f0: np.ndarray, timing) -> tuple[np.ndarray, np.ndarray]:
    """
    The pitch without creaking: at the end of a sentence ("... on it.") a person's voice drops into a
    rattle without a clear pitch, which would become a purring noise. Such parts of vowels and voiced
    consonants get the pitch around them. Returns the pitch of each frame and where it was mended.
    """
    voiced = f0 > 0
    if not voiced.any():
        return f0, np.zeros(len(f0), bool)
    middle = np.median(f0[voiced])
    fine = voiced & (f0 > CREAK_BELOW * middle)
    sung = np.zeros(len(f0), bool)
    for phoneme, _, start, end in timing:
        if is_vowel(phoneme) or phoneme in VOICED:
            sung[int(start * 1000 / FRAME_MS):int(end * 1000 / FRAME_MS)] = True
    creak = sung & ~fine
    # a few frames without pitch beside another sound are no creak
    edges = np.flatnonzero(np.diff(np.concatenate([[0], creak, [0]])))
    for start, end in zip(edges[::2], edges[1::2]):
        if end - start < CREAK_FRAMES:
            creak[start:end] = False
    # and with it the wild measurements around it
    fine &= ~np.convolve(creak, np.ones(5), "same").astype(bool)
    if not creak.any() or not fine.any():
        return f0, np.zeros(len(f0), bool)
    frames = np.arange(len(f0))
    steady = np.interp(frames, frames[fine], f0[fine])
    mended = creak | (voiced & ~fine)
    return np.where(mended, steady, f0), mended


def smooth(values: np.ndarray, width: float) -> np.ndarray:
    """Gaussian blur along the first axis; `width` in frames."""
    reach = int(4 * width)
    weights = np.exp(-0.5 * (np.arange(-reach, reach + 1) / width) ** 2)
    weights /= weights.sum()
    padded = np.concatenate([np.repeat(values[:1], reach, 0), values, np.repeat(values[-1:], reach, 0)])
    if values.ndim == 1:
        return np.convolve(padded, weights, "valid")
    return np.apply_along_axis(np.convolve, 0, padded, weights, "valid")


def lynx(audio: np.ndarray, rate: int, timing, question: bool, language: str) -> np.ndarray:
    """The samples of a person turned into those of a lynx."""
    import pyworld
    sound = SOUND[language]

    f0, times = pyworld.harvest(audio, rate, f0_floor=80, f0_ceil=450, frame_period=FRAME_MS)
    timing = find_vowels(timing, hum(audio, rate, len(f0)))
    f0, mended = steady_pitch(f0, timing)
    envelope = pyworld.cheaptrick(audio, f0, times, rate)
    noisiness = pyworld.d4c(audio, f0, times, rate)
    clear = (f0 > 0) & ~mended
    if mended.any() and clear.any():
        # the single beats of the rattle melt together, and it sounds as clear as the rest of the voice
        share = smooth(mended.astype(float), 2)[:, None]
        envelope = np.exp((1 - share) * np.log(envelope) + share * smooth(np.log(envelope), 4))
        usual = np.median(noisiness[clear], axis=0)
        noisiness = np.where(mended[:, None], np.minimum(noisiness, usual), noisiness)

    frames = len(f0)
    stretch = np.ones(frames)
    meow = np.zeros(frames)
    vowels = [i for i, (phoneme, *_) in enumerate(timing) if is_vowel(phoneme)]
    vowels = [i for i in vowels if timing[i][1]] or vowels
    for i, (phoneme, stressed, start, end) in enumerate(timing):
        a, b = (min(frames, int(s * 1000 / FRAME_MS)) for s in (start, end))
        if b <= a:
            continue
        way = np.linspace(0, 1, b - a)
        if vowels and i == vowels[-1]:
            stretch[a:b] = LAST_STRETCH
            # up fast and far down again; a question stays up
            shape = np.interp(way, [0, 0.35, 1], [0, 1, 1.1 if question else -0.7])
            meow[a:b] = sound["last_meow"] * shape
            meow[b:] = meow[b - 1]
        elif stressed and is_vowel(phoneme):
            meow[a:b] = sound["stress_meow"] * np.sin(np.pi * way)
    stretch = smooth(stretch, 3)
    meow = smooth(meow, 3)

    voiced = f0 > 0
    if voiced.any():
        middle = np.median(np.log2(f0[voiced]))
        f0[voiced] = sound["pitch"] * 2 ** ((np.log2(f0[voiced]) - middle) * SWING + meow[voiced] / 12)
    f0 = np.where(voiced, np.clip(f0, 160, 900), 0)

    bins = np.arange(envelope.shape[1])
    source = bins / sound["head"]
    envelope = np.exp(np.array([np.interp(source, bins, frame) for frame in np.log(envelope)]))
    noisiness = np.array([np.interp(source, bins, frame) for frame in noisiness])

    # the stretched time: which old frame each new one takes
    clock = np.concatenate([[0], np.cumsum(stretch)])[:-1]
    old = np.interp(np.arange(int(clock[-1]) + 1), clock, np.arange(frames))
    nearest = np.minimum(np.round(old).astype(int), frames - 1)
    result = pyworld.synthesize(np.ascontiguousarray(f0[nearest]), np.ascontiguousarray(envelope[nearest]),
                                np.ascontiguousarray(noisiness[nearest]), rate, FRAME_MS)

    # nothing but breath is left after the last sound
    last = min(int(max(end for *_, end in timing) * 1000 / FRAME_MS), frames - 1) if timing else frames - 1
    end = int(clock[last] * FRAME_MS / 1000 * rate)
    fade = np.ones(len(result))
    fade[end:] = np.maximum(0, 1 - np.arange(len(result) - end) / (0.06 * rate))
    result *= fade

    loud = np.flatnonzero(np.abs(result) > 0.01 * np.abs(result).max())
    result = result[max(0, loud[0] - rate // 50):loud[-1] + rate // 12]
    level = np.sqrt(np.mean(result ** 2))
    return result * min(0.14 / level, 0.95 / np.abs(result).max())  # equally loud, but never clipped


# ---- from the voice to a file ----

def load(voice_file: str | Path):
    """A voice that uses one processor core."""
    from onnxruntime import InferenceSession, SessionOptions
    from piper_tts import PiperVoice
    voice = PiperVoice.load(str(voice_file))
    options = SessionOptions()
    options.intra_op_num_threads = 1
    voice.session = InferenceSession(str(voice_file), options, providers=["CPUExecutionProvider"])
    return voice


OPUS_RATE = 24000  # Opus knows only a few sample rates
OPUS_KBPS = 16  # enough for one voice


def record(voice, phrase: str, language: str, file) -> float:
    """Say a phrase as the lynx and write it to `file` (path or file object) as Ogg Opus. Returns its seconds."""
    import soundfile
    audio, timing = speak(voice, phrase, language)
    # punctuation is no sound of its own
    timing = [part for part in timing if part[0].isalpha() or part[0] in "ʔ"] or timing
    samples = lynx(audio, voice.config.sample_rate, timing, phrase.endswith("?"), language)
    seconds = len(samples) / voice.config.sample_rate
    spectrum = np.fft.rfft(samples)
    length = int(seconds * OPUS_RATE)
    samples = np.fft.irfft(np.pad(spectrum, (0, max(0, length // 2 + 1 - len(spectrum))))[:length // 2 + 1], length) * length / len(samples)
    soundfile.write(file, np.clip(samples, -1, 1), OPUS_RATE, format="OGG", subtype="OPUS", compression_level=(256 - OPUS_KBPS) / 250)
    return seconds
