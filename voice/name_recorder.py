"""
Donatella says the name that a trainee entered: "Peter, huh?". Every other text is a recording made
beforehand, but a name is only known now, so the server makes this one (Ogg Opus, about a second).

It is made by a second process, which starts with the first name and ends after a while without work:
the voice needs memory, packages of its own and a moment of computing that must not stall the games.
tools/setup_voice.py installs it once in VOICE_DIR. Where that was not done, record_name() returns
None and the trainee's browser says the name with one of its own voices.
"""

import base64
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

logger = logging.getLogger("quadball")

VOICE_DIR = Path(os.environ.get("Q4A_VOICE_DIR") or Path.home() / ".q4a_voice")
MODELS = VOICE_DIR / "models"
PYTHON = VOICE_DIR / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

# The first phrase of the text after entering the name (client/tutorial/steps_room.js, client/i18n/de.js).
PHRASES = {"en": "{name}, huh?", "de": "{name}, hm?"}

IDLE_SECONDS = 300       # the process ends after this long without a name
ANSWER_SECONDS = 60      # it is stuck if it takes longer (the first name on a busy computer: half a minute)
MAX_WAITING = 4          # names in line; more are left to the browsers
CACHE_SIZE = 100


def spoken_name(name: str) -> str:
    """The name as part of one phrase. spokenName() in donatella_voice.js must do the same."""
    return re.sub(r"\s+", " ", re.sub(r"[.!?…:\[\]]", " ", name)).strip()


def is_available() -> bool:
    return PYTHON.exists() and MODELS.is_dir()


class _Recorder:
    """The second process: one JSON line in, one line out."""

    def __init__(self):
        self.lock = threading.Lock()
        self.waiting = 0
        self.process: Optional[subprocess.Popen] = None
        self.last_used = 0.0
        self.cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()

    def record(self, name: str, language: str) -> Optional[bytes]:
        if self.waiting >= MAX_WAITING:
            return None
        self.waiting += 1
        try:
            with self.lock:
                key = (language, name)
                if key not in self.cache:
                    sound = self._ask({"language": language, "phrase": PHRASES[language].replace("{name}", name)})
                    if not sound:
                        return None
                    self.cache[key] = sound
                    while len(self.cache) > CACHE_SIZE:
                        self.cache.popitem(last=False)
                self.cache.move_to_end(key)
                return self.cache[key]
        finally:
            self.waiting -= 1

    def _ask(self, job: dict) -> Optional[bytes]:
        if self.process is None or self.process.poll() is not None:
            lower_priority = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}
            self.process = subprocess.Popen(
                [str(PYTHON), "-m", "voice.name_recorder"], cwd=Path(__file__).resolve().parent.parent,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                **lower_priority)
            threading.Thread(target=self._stop_when_idle, args=(self.process,), daemon=True).start()
        process = self.process
        self.last_used = time.monotonic()
        stuck = threading.Timer(ANSWER_SECONDS, process.kill)
        stuck.start()
        try:
            process.stdin.write(json.dumps(job) + "\n")
            process.stdin.flush()
            answer = process.stdout.readline()
        except OSError:
            answer = ""
        finally:
            stuck.cancel()
            self.last_used = time.monotonic()
        if not answer:
            logger.warning("The voice process ended without recording a name")
            return None
        return base64.b64decode(answer) or None

    def _stop_when_idle(self, process: subprocess.Popen) -> None:
        while process.poll() is None:
            time.sleep(10)
            with self.lock:
                if time.monotonic() - self.last_used > IDLE_SECONDS:
                    process.stdin.close()  # it ends with its input
                    process.wait()


_recorder = _Recorder()


def record_name(name: str, language: str) -> Optional[bytes]:
    """The phrase with the name as an Ogg file, or None. Blocks for a moment: call it in a thread."""
    name = spoken_name(name)
    if language not in PHRASES or not name or not is_available():
        return None
    return _recorder.record(name, language)


def _main() -> None:
    """The second process."""
    import io
    from voice import lynx
    if os.name != "nt":
        os.nice(10)
    voices = {}
    for line in sys.stdin:
        job = json.loads(line)
        language = job["language"]
        sound = io.BytesIO()
        try:
            if language not in voices:
                voices[language] = lynx.load(MODELS / lynx.VOICES[language])
            lynx.record(voices[language], job["phrase"], language, sound)
        except Exception:  # a name of nothing but symbols has no sound
            sound = io.BytesIO()
        print(base64.b64encode(sound.getvalue()).decode(), flush=True)


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    _main()
