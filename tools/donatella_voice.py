"""
Make the recordings of Donatella's voice for the tutorial (client/assets/voice/donatella/), in the
voice of voice/lynx.py. Run it after changing or translating a text of the tutorial: only new phrases
are spoken, and recordings nobody needs anymore are deleted. Phrases without a recording are spoken by
a voice of the browser instead (client/tutorial/donatella_voice.js).

Usage (from the repository root):
    python tools/setup_voice.py             once, installs the voice
    python tools/donatella_voice.py [--all]
        --all: speak every phrase anew, after changing the sound of the voice
"""

import hashlib
import json
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import check_translations as texts

sys.path.insert(0, str(texts.ROOT))
from voice import name_recorder

OUT = texts.CLIENT / "assets" / "voice" / "donatella"
WORKERS = 10  # takes a few minutes for everything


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
    }
    result = set()
    for text in english - labels:
        if "{name}" in text:  # the phrase with the name is recorded when it is known (voice/name_recorder.py)
            result.update(phrase for phrase in phrases_of(t(text, name="{name}")) if "{name}" not in phrase)
            continue
        placeholder = re.search(r"\{(\w+)\}", text)
        for params in fillings[placeholder.group(1)] if placeholder else [{}]:
            result.update(phrases_of(t(text, **params)))
    return result


# ---- recording ----

_voice = None


def _load(language: str) -> None:
    global _voice
    from voice import lynx
    _voice = lynx.load(name_recorder.MODELS / lynx.VOICES[language])


def record(job: tuple[str, str, str]) -> None:
    from voice import lynx
    phrase, language, path = job
    unfinished = path + ".part"  # so that an interrupted run leaves no broken recording
    with open(unfinished, "wb") as file:
        lynx.record(_voice, phrase, language, file)
    Path(unfinished).replace(path)


def main() -> int:
    if not name_recorder.is_available():
        print("The voice is missing: python tools/setup_voice.py")
        return 2
    if Path(sys.prefix).resolve() != name_recorder.PYTHON.parent.parent.resolve():
        return subprocess.run([name_recorder.PYTHON, *sys.argv]).returncode
    import soundfile
    sys.stdout.reconfigure(encoding="utf-8")
    for language in name_recorder.PHRASES:
        out = OUT / language
        out.mkdir(parents=True, exist_ok=True)
        names = {phrase: hashlib.sha1(phrase.encode()).hexdigest()[:10] + ".ogg" for phrase in sorted(spoken_phrases(language))}
        jobs = [(phrase, language, str(out / name)) for phrase, name in names.items()
                if "--all" in sys.argv or not (out / name).exists()]
        with ProcessPoolExecutor(WORKERS, initializer=_load, initargs=(language,)) as pool:
            list(pool.map(record, jobs, chunksize=4))
        for old in {path.name for path in out.iterdir()} - set(names.values()) - {"index.json"}:
            (out / old).unlink()
        # phrase -> [file, seconds]
        index = {phrase: [name, round(soundfile.info(str(out / name)).duration, 1)] for phrase, name in names.items()}
        lines = ",\n".join(f"{json.dumps(phrase, ensure_ascii=False)}: {json.dumps(entry)}" for phrase, entry in index.items())
        (out / "index.json").write_text(f"{{\n{lines}\n}}\n", encoding="utf-8", newline="\n")
        size = sum((out / name).stat().st_size for name in names.values())
        print(f"{language}: {len(names)} phrases, {len(jobs)} spoken anew, {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
