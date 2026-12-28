"""
Make the recordings of Donatella's voice for the tutorial (client/assets/voice/donatella/).

A text-to-speech voice reads every phrase of the tutorial, and is then turned into a lynx:
    accent    "now" -> "nyow", "loud" -> "lyoud": a y after n and m at the start of a word and before "ow"
    pitch     high, with wide swings; stressed vowels rise and fall like a small meow, and the last
              one of a phrase is drawn out into a long one
    throat    resonances of a smaller head, every r rolls like a purr, a light growl everywhere
Run it after changing or translating a text of the tutorial: only new phrases are spoken, and
recordings nobody needs anymore are deleted. Phrases without a recording are spoken by a voice of
the browser instead (client/tutorial/donatella_voice.js).

Setup, in an environment of its own (the game itself needs none of this):
    pip install piper-tts onnx pyworld-prebuilt soundfile scipy
    Download the .onnx and .onnx.json files of the voices from https://huggingface.co/rhasspy/piper-voices
        en/en_US/ljspeech/medium  (public domain),  de/de_DE/kerstin/low  (CC0)
    python -m piper_tts.patch_voice_with_alignment <voice>.onnx      for both

Usage (from the repository root): python tools/donatella_voice.py <folder of the voices> [--all]
    --all: speak every phrase anew, after changing the sound of the voice
"""

import hashlib
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import check_translations as texts

OUT = texts.CLIENT / "assets" / "voice" / "donatella"
VOICES = {"en": "en_US-ljspeech-medium.onnx", "de": "de_DE-kerstin-low.onnx"}
WORKERS = 10  # takes about two minutes for everything

# How symbols are read. Keep the names like those in donatella_voice.js.
ICONS = {
    "en": {"🎥": "the camera button", "🛡": "the shield button", "🚩": "the flag button", "📋": "the clipboard button",
           "⚙": "the gear", "⇆": "the sideways arrows", "⇅": "the up and down arrows", "/": " or "},
    "de": {"🎥": "das Kamerasymbol", "🛡": "das Schildsymbol", "🚩": "das Flaggensymbol", "📋": "das Klemmbrett",
           "⚙": "das Zahnrad", "⇆": "die Pfeile zur Seite", "⇅": "die Pfeile nach oben und unten", "/": " oder "},
}

FRAME_MS = 5.0
# How much of a cat each voice becomes, as far as it is still understood well (tried out with speech
# recognition: German gets hard to follow with the values of English).
#   pitch: middle of the voice in Hz; head: resonances this much higher;
#   stress_meow: semitones a stressed vowel rises and falls; last_meow: the last stressed one of a phrase
SOUND = {
    "en": {"pitch": 430.0, "head": 1.25, "stress_meow": 4.0, "last_meow": 8.0},
    "de": {"pitch": 385.0, "head": 1.2, "stress_meow": 3.0, "last_meow": 7.5},
}
SWING = 1.5              # how much wider than the original the pitch moves
SPEED = 1.12             # length of the phonemes
LAST_STRETCH = 2.0       # the last stressed vowel gets this much longer
ROLL_STRETCH = 1.5       # of an r
PURR_HERTZ = 27.0
ROLL_DEPTH = 0.75
GROWL_DEPTH = 0.16

VOWELS = set("aeiouyæøœɐɑɒɔəɘɚɛɜɝɤɨɪɯɵʉʊʌʏ")
RS = set("rɹɾʁʀɚɝ")
STRESS = set("ˈˌ")


# ---- what is said ----

def phrases_of(text: str) -> list[str]:
    """Like phrasesOf() in donatella_voice.js: the recordings are looked up by these."""
    text = re.sub(r"\s+", " ", text)
    found = [phrase.strip() for phrase in re.findall(r".+?(?:[.!?…:]+(?=\s|$)|$)", text)]
    return [phrase for phrase in found if re.search(r"[^\W_]", phrase)]


def table(path: str, name: str) -> list[str]:
    """The string values of a constant of a tutorial script."""
    source = texts.read_js(texts.CLIENT / "tutorial" / path)
    start = re.search(rf"const {name} = ", source).end()
    return [texts.unquote(value) for value in re.findall(rf":\s*({texts.STRING})", texts.balanced(source, start))]


def spoken_phrases(language: str) -> set[str]:
    """Every phrase Donatella can say in a language."""
    translations = {} if language == "en" else texts.read_language(texts.CLIENT / "i18n" / f"{language}.js")

    def t(text, **params):
        text = translations.get(text, text)
        return re.sub(r"\{(\w+)\}", lambda match: params[match.group(1)], text)

    english = set()
    labels = set(table("engine.js", "SECTION_LABELS"))
    folder = texts.CLIENT / "tutorial"
    for name in ("steps_game.js", "steps_room.js", "engine.js", "donatella.js", "tutorial_room.js"):
        english |= texts.texts_of_script(folder / name)
        source = texts.read_js(folder / name)
        labels |= {texts.unquote(value) for value in re.findall(rf"(?<!\w)label:\s*({texts.STRING})", source)}
    parts = [texts.unquote(value) for value in re.findall(rf"label:\s*({texts.STRING})", texts.read_js(folder / "parts.js"))]

    steps = texts.read_js(folder / "steps_game.js")
    moves = [(number, texts.unquote(label)) for number, label in
             re.findall(rf"number:\s*(\d+),\s*label:\s*({texts.STRING})", steps)]
    fillings = {
        "part": [{"part": t(part)} for part in parts],
        "move": [{"move": t(label)} for _, label in moves],
        "number": [{"number": number} for number, _ in moves],
        "name": [{"name": t("Trainee")}],  # a recording cannot know the name
    }
    result = set()
    for text in english - labels:
        placeholder = re.search(r"\{(\w+)\}", text)
        for params in fillings[placeholder.group(1)] if placeholder else [{}]:
            result.update(phrases_of(t(text, **params)))
    return result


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
    return re.sub(r"[:…]+$", ".", phrase)


# ---- how it sounds ----

def add_accent(phonemes: list[str]) -> list[str]:
    result = []
    for i, phoneme in enumerate(phonemes):
        following = [p for p in phonemes[i:i + 4] if p not in STRESS]
        previous = next((p for p in reversed(result) if p not in STRESS), " ")
        # not in the name of the key V, German "Vau"
        is_key = previous == "f" and "".join(result[-3:]).strip("ˈˌ").strip() in ("f", "fˈ") and (phonemes[i + 2:] or [" "])[0] in " ,.!?"
        if following[:2] == ["a", "ʊ"] and phoneme not in STRESS and previous != "j" and not is_key:
            # "ow" as in meow; the stress mark stays in front of the vowel
            position = len(result) - 1 if result and result[-1] in STRESS else len(result)
            result.insert(position, "j")
        result.append(phoneme)
        if phoneme in "nm" and previous == " " and len(following) > 1 and following[1] in VOWELS - set("iɪ"):
            result.append("j")
    return result


def speak(voice, phrase: str, language: str) -> tuple[np.ndarray, list[tuple[str, bool, float, float]]]:
    """The plain voice with the accent: samples and (phoneme, stressed, start, end in s) of each phoneme."""
    from piper_tts.config import SynthesisConfig

    phonemes = add_accent([p for sentence in voice.phonemize(readable(phrase, language)) for p in [*sentence, " "]][:-1])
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
        if phoneme == "ː" or (phoneme in VOWELS and timing and timing[-1][0] in VOWELS and not stressed):
            # one long vowel or diphthong
            if timing and timing[-1][0] in VOWELS:
                before = timing.pop()
                timing.append((before[0], before[1], before[2], end))
                continue
        timing.append((phoneme, stressed, start, end))
        if phoneme in VOWELS:
            stressed = False
    return audio.astype(np.float64), timing


def lynx(audio: np.ndarray, rate: int, timing, question: bool, language: str) -> np.ndarray:
    """The samples of a person turned into those of a lynx."""
    import pyworld
    sound = SOUND[language]
    from scipy.ndimage import gaussian_filter1d

    f0, times = pyworld.harvest(audio, rate, f0_floor=80, f0_ceil=450, frame_period=FRAME_MS)
    envelope = pyworld.cheaptrick(audio, f0, times, rate)
    noisiness = pyworld.d4c(audio, f0, times, rate)

    frames = len(f0)
    stretch = np.ones(frames)
    meow = np.zeros(frames)
    roll = np.zeros(frames)
    vowels = [i for i, (phoneme, *_) in enumerate(timing) if phoneme in VOWELS]
    vowels = [i for i in vowels if timing[i][1]] or vowels
    for i, (phoneme, stressed, start, end) in enumerate(timing):
        a, b = (min(frames, int(s * 1000 / FRAME_MS)) for s in (start, end))
        if b <= a:
            continue
        way = np.linspace(0, 1, b - a)
        if phoneme in RS:
            stretch[a:b] = ROLL_STRETCH
            roll[a:b] = 1
        if vowels and i == vowels[-1]:
            stretch[a:b] = LAST_STRETCH
            # up fast and far down again; a question stays up
            shape = np.interp(way, [0, 0.35, 1], [0, 1, 1.1 if question else -0.7])
            meow[a:b] = sound["last_meow"] * shape
            meow[b:] = meow[b - 1]
        elif stressed and phoneme in VOWELS:
            meow[a:b] = sound["stress_meow"] * np.sin(np.pi * way)
    stretch = gaussian_filter1d(stretch, 3)
    meow = gaussian_filter1d(meow, 3)
    roll = gaussian_filter1d(roll, 2)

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

    seconds = np.arange(len(result)) / rate
    depth = GROWL_DEPTH + (ROLL_DEPTH - GROWL_DEPTH) * np.interp(seconds * 1000 / FRAME_MS, np.arange(len(nearest)), roll[nearest])
    pulse = 0.5 + 0.5 * np.cos(2 * np.pi * PURR_HERTZ * seconds)
    result *= 1 - depth * pulse

    loud = np.flatnonzero(np.abs(result) > 0.01 * np.abs(result).max())
    result = result[max(0, loud[0] - rate // 50):loud[-1] + rate // 12]
    level = np.sqrt(np.mean(result ** 2))
    return np.tanh(result * 0.14 / level)


_voice = None


def _load(voice_file: str) -> None:
    global _voice
    from onnxruntime import InferenceSession, SessionOptions
    from piper_tts import PiperVoice
    _voice = PiperVoice.load(voice_file)
    options = SessionOptions()
    options.intra_op_num_threads = 1  # the workers would fight over all cores otherwise
    _voice.session = InferenceSession(voice_file, options, providers=["CPUExecutionProvider"])


def record(job: tuple[str, str, str]) -> None:
    import soundfile
    phrase, language, path = job
    audio, timing = speak(_voice, phrase, language)
    rate = _voice.config.sample_rate
    result = lynx(audio, rate, timing, phrase.endswith("?"), language)
    unfinished = path + ".part"  # so that an interrupted run leaves no broken recording
    soundfile.write(unfinished, result, rate, format="MP3", subtype="MPEG_LAYER_III", bitrate_mode="VARIABLE", compression_level=0.75)
    Path(unfinished).replace(path)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    folders = [argument for argument in sys.argv[1:] if not argument.startswith("--")]
    if len(folders) != 1:
        print(__doc__)
        return 2
    for language, voice_file in VOICES.items():
        out = OUT / language
        out.mkdir(parents=True, exist_ok=True)
        names = {phrase: hashlib.sha1(phrase.encode()).hexdigest()[:10] + ".mp3" for phrase in sorted(spoken_phrases(language))}
        jobs = [(phrase, language, str(out / name)) for phrase, name in names.items()
                if "--all" in sys.argv or not (out / name).exists()]
        with ProcessPoolExecutor(WORKERS, initializer=_load, initargs=(str(Path(folders[0]) / voice_file),)) as pool:
            list(pool.map(record, jobs, chunksize=4))
        for old in {path.name for path in out.glob("*.mp3*")} - set(names.values()):
            (out / old).unlink()
        (out / "index.json").write_text(json.dumps(names, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
        size = sum((out / name).stat().st_size for name in names.values())
        print(f"{language}: {len(names)} phrases, {len(jobs)} spoken anew, {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
