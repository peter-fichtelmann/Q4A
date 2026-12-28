"""
Check that every language in client/i18n/ covers the English texts of the client.

The English text is the key of a translation (see client/i18n/i18n.js), so a changed English text
silently loses its translation. For each language this script lists
    missing       English texts without a translation; the client shows them in English
    unused        translations whose English text is not in the client (or main.py) anymore
    placeholders  translations with other {placeholders} or another number of lines than the English text

Texts are found by where they stand, without running the client:
    - elements of the HTML pages marked with data-i18n, data-i18n-title, ...
    - literals in I18N.t(...), t(...), I18N.mark(...) and updateStatus(...)
    - the text, quip, hint and label fields of the tutorial steps, and a few tables (see TABLES)
    - "error" messages and `return False, "..."` (or `success, reason = False, "..."`) reasons in main.py
A text that reaches I18N.t() only through a variable elsewhere is not found; add its table to TABLES.

Usage (from the repository root): python tools/check_translations.py
Exit code 1 when anything is listed.
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client"

# One JavaScript string literal without ${...}
STRING = r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\$]|\\.)*`"""
STRING_RE = re.compile(STRING)
COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
STRINGS_IN_BRACKETS_RE = re.compile(rf"\[\s*((?:{STRING})(?:\s*,\s*(?:{STRING}))*)\s*,?\s*\]")

# Tables whose string values are all shown to the player: file -> names of the constants.
TABLES = {
    "room_client.js": ["STARTUP_ROLE_LABELS", "STARTUP_ROLE_TITLES"],
    "appearance_editor.js": ["GROUP_LABELS", "FEATURE_LABELS", "CHOICE_LABELS", "OPTION_LABELS"],
    "js_game-client/startup.js": ["CALLS", "READY_QUESTIONS", "POSITION_TEXTS", "WAITING_TEXTS", "ROLE_TEXTS"],
    "js_game-client/settings.js": ["VIEW_NAMES"],
    "js_game-client/player_switch.js": ["REASON_MESSAGES"],
    "js_game-client/connection_notice.js": ["NOTICE_TEXTS"],
    "js_game-client/match_stats.js": ["TAB_LABELS", "STATISTIC_LABELS", "STATISTIC_NOTES"],
    "js_game-client/penalty_announcements.js": ["RULE_LABELS"],
    "js_game-client/tactics.js": ["DEFENCE_NAMES", "SEEKER_NAMES", "CALLS", "MOVE_NAMES", "ICON_TITLES"],
    "replay/replay_room.js": ["STATUS_TEXTS"],
    "tutorial/engine.js": ["SECTION_LABELS"],
    "tutorial/donatella.js": ["QUIPS"],
}
# Texts put together at run time (role and ball names, their plurals in referee calls), fallbacks.
EXTRA = [
    "Penalty",
    "keeper", "chaser", "beater", "seeker", "volleyball", "dodgeball",
    "two dodgeballs", "three dodgeballs", "two keepers", "two chasers", "three chasers", "two beaters", "two seekers",
]


def unquote(literal: str) -> str:
    """The value of a JavaScript string literal."""
    simple = {"n": "\n", "t": "\t"}
    return re.sub(r"\\(.)", lambda m: simple.get(m.group(1), m.group(1)), literal[1:-1])


def simplify(source: str, position: int = 0, until: str = "") -> tuple[str, int]:
    """
    The source from `position` up to an unmatched `until`, and the position behind it. Comments,
    which may contain apostrophes and example calls, are dropped; of a template string with
    ${...} only these expressions are left.
    """
    result = []
    depth = 0
    while position < len(source):
        literal = STRING_RE.match(source, position)
        comment = COMMENT_RE.match(source, position)
        if literal or comment:
            result.append(literal.group() if literal else " ")
            position = (literal or comment).end()
            continue
        char = source[position]
        position += 1
        if char == "`":
            while source[position] != "`":
                if source.startswith("${", position):
                    expression, position = simplify(source, position + 2, "}")
                    result.append(f" ({expression}) ")
                else:
                    position += 2 if source[position] == "\\" else 1
            position += 1
            continue
        if char == until and depth == 0:
            break
        depth += (char == "{") - (char == "}")
        result.append(char)
    return "".join(result), position


def read_js(path: Path) -> str:
    """A script as simplify() leaves it."""
    return simplify(path.read_text(encoding="utf-8"))[0]


def balanced(source: str, start: int) -> str:
    """The source from the bracket at `start` to its closing one; brackets in strings do not count."""
    depth = 0
    position = start
    while position < len(source):
        literal = STRING_RE.match(source, position)
        if literal:
            position = literal.end()
            continue
        char = source[position]
        depth += (char in "([{") - (char in ")]}")
        position += 1
        if depth == 0:
            break
    return source[start:position]


def first_argument(arguments: str) -> str:
    """'(a, b)' -> 'a'; also ends at a closing bracket that was not opened"""
    depth = 0
    position = 1
    while position < len(arguments) - 1:
        literal = STRING_RE.match(arguments, position)
        if literal:
            position = literal.end()
            continue
        char = arguments[position]
        if char == "," and depth == 0:
            break
        depth += (char in "([{") - (char in ")]}")
        if depth < 0:
            break
        position += 1
    return arguments[1:position]


def shown_strings(expression: str) -> set[str]:
    """
    Texts among the literals of an expression: the lines of an array are one text, literals that
    are compared with (x === 'topdown') or looked up (x['key']) are none.
    """
    texts = set()

    def take_lines(match):
        texts.add("\n".join(unquote(literal) for literal in STRING_RE.findall(match.group(1))))
        return " "

    rest = STRINGS_IN_BRACKETS_RE.sub(take_lines, expression)
    rest = re.sub(rf"[=!]==\s*(?:{STRING})", " ", rest)
    texts.update(unquote(literal) for literal in STRING_RE.findall(rest))
    return {text for text in texts if re.search(r"[A-Za-z]{2}", text)}


def field_value(source: str, start: int) -> str:
    """The source of an object field's value that begins at `start`, up to its comma or closing bracket."""
    return first_argument("(" + source[start:start + 3000] + ")")


def texts_of_script(path: Path) -> set[str]:
    source = read_js(path)
    texts = set()
    for match in re.finditer(r"(?<![\w.])(?:I18N\.t|t|I18N\.mark|(?:window\.)?updateStatus)\(", source):
        arguments = balanced(source, match.end() - 1)
        if "I18N.mark" in match.group():
            # mark(element, { text: ..., title: ... })
            arguments = "(" + arguments[len(first_argument(arguments)) + 2:]
            for field in re.finditer(r"(?:text|title|'aria-label'|placeholder):\s*", arguments):
                texts |= shown_strings(field_value(arguments, field.end()))
        else:
            texts |= shown_strings(first_argument(arguments))
    if path.parent.name == "tutorial":
        for field in re.finditer(r"(?<![\w.])(?:text|quip|hint|label):\s*(?!\{)", source):
            texts |= shown_strings(field_value(source, field.end()))
        for name in re.findall(r"dynamicHint: \(\) => ", source):
            start = source.index(name) + len(name)
            texts |= shown_strings(" ".join(re.findall(rf"return ({STRING})", balanced(source, start))))
        for tip in re.findall(rf"navButton\((?:{STRING}), ({STRING})", source):
            texts.add(unquote(tip))
    relative = path.relative_to(CLIENT).as_posix()
    for name in TABLES.get(relative, []):
        start = re.search(rf"const {name} = ", source).end()
        # the values only: keys may be quoted too
        for value in re.findall(rf":\s*({STRING})", balanced(source, start)):
            texts.add(unquote(value))
    if relative == "js_game-client/player_switch.js":
        texts.update(unquote(title) for title in re.findall(rf"title: ({STRING})", source))
    if relative == "js_game-client/view_buttons.js":
        for match in re.finditer(r"= makeButton\(", source):
            texts |= {text for text in shown_strings(balanced(source, match.end() - 1)) if " " in text}
    if relative == "replay/controls.js":
        texts.update(unquote(title) for title in re.findall(rf"iconButton\((?:{STRING}), ({STRING})", source))
    if relative == "tutorial/steps_game.js":
        for name in ("CAMERA_TEXTS",):
            texts |= shown_strings(balanced(source, re.search(rf"const {name} = ", source).end()))
    return texts


class MarkedTexts(HTMLParser):
    """Collects the marked texts of a page in `texts`."""

    def __init__(self):
        super().__init__()
        self.texts = set()
        self._open = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        for name, value in attributes.items():
            if name == "data-i18n":
                self._open = value or ""
            elif name.startswith("data-i18n-"):
                self.texts.add(value or attributes[name.removeprefix("data-i18n-")])

    def handle_data(self, data):
        if self._open is not None:
            self.texts.add(self._open or " ".join(data.split()))
            self._open = None


def texts_of_page(path: Path) -> set[str]:
    parser = MarkedTexts()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser.texts


def texts_of_server() -> set[str]:
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    found = re.findall(r'"error": "([^"]+)"|(?:return|reason =) False, "([^"]+)"|LANGUAGE_POLICY_ERROR = "([^"]+)"', source)
    # "room_not_found" and the like belong to the HTTP API
    return {text for groups in found for text in groups if " " in text}


def read_language(path: Path) -> dict[str, str]:
    """English text -> translation from a language file."""
    source = read_js(path)
    entries = re.findall(rf"^\s{{8}}({STRING}):\s*({STRING}),", source[source.index("texts:"):], re.M)
    return {unquote(key): unquote(value) for key, value in entries}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    english = set(EXTRA) | texts_of_server()
    for path in CLIENT.glob("*.html"):
        english |= texts_of_page(path)
    for path in [*CLIENT.glob("*.js"), *(CLIENT / "js_game-client").glob("*.js"), *(CLIENT / "tutorial").glob("*.js"), *(CLIENT / "replay").glob("*.js")]:
        english |= texts_of_script(path)
    english.update(["Language", "player {number}"])  # used by i18n.js itself

    problems = 0
    for path in sorted((CLIENT / "i18n").glob("*.js")):
        if path.stem == "i18n":
            continue
        translations = read_language(path)
        differing = [
            key for key, value in translations.items()
            if sorted(re.findall(r"\{\w+\}", key)) != sorted(re.findall(r"\{\w+\}", value))
            or key.count("\n") != value.count("\n")
        ]
        print(f"{path.stem}: {len(translations)} translations for {len(english)} English texts")
        for title, texts in (
            ("missing", sorted(english - translations.keys())),
            ("unused", sorted(translations.keys() - english)),
            ("placeholders", differing),
        ):
            problems += len(texts)
            for text in texts:
                print(f"  {title}: {text!r}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
