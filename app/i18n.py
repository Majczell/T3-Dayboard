"""The texts people read: the dashboard page and the report drafts. The texts agents read (plan.py, row.py) stay in
English.

A language's dictionary is app/i18n/<lang>.json when the repository ships one, with the user's own
<home>/i18n/<lang>.json over it (written by the agent at install for a language the repository does not ship, or to
change a text). A key missing from both falls back to English, so a new text never breaks the page.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
SHIPPED = HERE / "i18n"


def user_dir() -> Path:
    return Path(os.environ.get("T3_DAYBOARD_HOME") or HERE.parent) / "i18n"


def _read(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(lang: str) -> Dict[str, Any]:
    strings = _read(SHIPPED / "en.json")
    if lang != "en":
        strings.update(_read(SHIPPED / f"{lang}.json"))
    strings.update(_read(user_dir() / f"{lang}.json"))
    return strings


def t(strings: Dict[str, Any], key: str, **params: Any) -> str:
    text = strings.get(key, key)
    if not isinstance(text, str):
        return key
    for name, value in params.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def missing(lang: str) -> List[str]:
    """English keys the language's dictionaries do not have yet."""
    if lang == "en":
        return []
    have = set(_read(SHIPPED / f"{lang}.json")) | set(_read(user_dir() / f"{lang}.json"))
    return [key for key in _read(SHIPPED / "en.json") if key not in have]
