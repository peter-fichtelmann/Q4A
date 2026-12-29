"""
Install Donatella's voice, once per computer: needed to record changed texts of the tutorial
(tools/donatella_voice.py) and for a server that says the names of trainees (voice/name_recorder.py).

Makes a Python environment of its own and downloads the two voices, together about 330 MB, into
~/.q4a_voice, or the folder in the environment variable Q4A_VOICE_DIR (the server needs it, too).

Usage (from the repository root): python tools/setup_voice.py
"""

import subprocess
import sys
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from voice.name_recorder import MODELS, PYTHON, VOICE_DIR

SOURCE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
# LJ Speech is in the public domain, Kerstin is CC0.
VOICES = [
    "en/en_US/ljspeech/medium/en_US-ljspeech-medium.onnx",
    "de/de_DE/kerstin/medium/de_DE-kerstin-medium.onnx",
]
ATTEMPTS = 5


def download(address: str, target: Path) -> None:
    unfinished = target.with_name(target.name + ".part")
    for attempt in range(ATTEMPTS):
        try:
            urllib.request.urlretrieve(address, unfinished)
            unfinished.replace(target)
            return
        except OSError as error:  # includes a download that ended too early
            print(f"  {error}, trying again")
    sys.exit(f"Could not download {address}")


def main() -> None:
    if not PYTHON.exists():
        print(f"Environment in {VOICE_DIR} ...")
        venv.create(VOICE_DIR / "venv", with_pip=True)
    subprocess.run([PYTHON, "-m", "pip", "install", "--quiet", "-r", ROOT / "requirements-voice.txt"], check=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    for path in VOICES:
        model = MODELS / Path(path).name
        if model.exists():
            continue
        print(f"{model.name} ...")
        download(f"{SOURCE}{path}.json", model.with_name(model.name + ".json"))
        fresh = model.with_name("new_" + model.name)
        download(SOURCE + path, fresh)
        # makes the voice tell when it says which sound
        subprocess.run([PYTHON, "-m", "piper_tts.patch_voice_with_alignment", fresh], check=True)
        fresh.replace(model)
    print("Done.")


if __name__ == "__main__":
    main()
