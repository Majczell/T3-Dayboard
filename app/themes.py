"""The dashboard's colours. A theme is three colours per appearance (page, text, accent), as in T3 Code; the page
derives every other tone from them. T3 Code's palettes are copied here from its source as shipped in the app
(December 2026): the stock look from T3_CODE_LIGHT_THEME_COLORS and T3_CODE_DARK_THEME_COLORS in
packages/shared/src/themePalettes.ts, the built-in themes from BUILT_IN_THEME_PALETTES. A custom T3 theme is read
from T3's themes folder each time (the EnvironmentTheme format: `appearance`, `canvas`, `accent`, `colors`, and
`variants.light` / `variants.dark` for the other appearance), so an edit to it shows up on its own.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import t3client

T3_THEMES_DIR = Path(os.environ.get("T3_DAYBOARD_T3_THEMES", str(Path.home() / ".t3/userdata/themes")))
DEFAULT_THEME = "t3-code"
MODES = ("light", "dark")

# id -> appearance -> (page, text, accent)
BUILT_IN: Dict[str, Dict[str, Tuple[str, str, str]]] = {
    # T3 Code's stock look, used when no theme is chosen: canvas, text, accent.
    "t3-code": {"light": ("#fcfcfc", "#27272a", "#1b4ed8"), "dark": ("#0a0a0a", "#f5f5f5", "#346bf1")},
    "t3-chat": {
        "light": ("oklch(0.982446 0.010114 325.653)", "oklch(0.325698 0.116116 325.037)", "oklch(0.591646 0.217985 0.584)"),
        "dark": ("oklch(0.22813 0.020366 307.469)", "oklch(0.980735 0.004092 301.426)", "oklch(0.460685 0.185347 4.099)"),
    },
    "grove": {
        "light": ("oklch(0.972369 0.005497 157.15)", "oklch(0.222003 0.03479 328.979)", "oklch(0.523295 0.112292 158.089)"),
        "dark": ("oklch(0.260865 0.02152 162.75)", "oklch(0.990339 0.008411 325.64)", "oklch(0.796228 0.133058 157.319)"),
    },
    "ocean": {
        "light": ("oklch(0.974199 0.002856 241.597)", "oklch(0.222003 0.03479 328.979)", "oklch(0.536684 0.120219 247.01)"),
        "dark": ("oklch(0.242641 0.024125 250.573)", "oklch(0.990339 0.008411 325.64)", "oklch(0.758933 0.105833 241.548)"),
    },
    "ember": {
        "light": ("oklch(0.976527 0.002685 60.725)", "oklch(0.222003 0.03479 328.979)", "oklch(0.552831 0.129438 44.656)"),
        "dark": ("oklch(0.245899 0.019144 42.044)", "oklch(0.990339 0.008411 325.64)", "oklch(0.762174 0.124117 52.082)"),
    },
    "iris": {
        "light": ("oklch(0.976531 0.003855 303.226)", "oklch(0.222003 0.03479 328.979)", "oklch(0.525348 0.15373 294.176)"),
        "dark": ("oklch(0.225975 0.031062 293.741)", "oklch(0.990339 0.008411 325.64)", "oklch(0.671712 0.169136 293.929)"),
    },
    # The dashboard's own: a terminal green.
    "terminal": {"light": ("#f2f5f3", "#141916", "#0a8a3d"), "dark": ("#0b0e0c", "#d9e2db", "#3fe07c")},
}
GLOWING = {"terminal"}

# A working thread's colour must not be mistaken for the accent: the first of these far enough from the accent's hue.
WORKING = [(245.0, "#1f6fa8", "#5cc8e8"), (200.0, "#0f7b83", "#5cc8c8"), (300.0, "#6d4bb5", "#b39cf0")]
COLOR = re.compile(r"^(#[0-9a-fA-F]{3,8}|(?:oklch|oklab|rgb|rgba|hsl|hsla|lch|lab|color)\([0-9a-zA-Z.,%/ +-]+\))$")


def safe(color: Any) -> Optional[str]:
    """A colour from a theme file goes into the page's styles, so anything that is not a plain colour is refused."""
    return color.strip() if isinstance(color, str) and COLOR.match(color.strip()) else None


def lightness_hue(color: str) -> Optional[Tuple[float, float]]:
    """The colour's OKLCH lightness (0 to 1) and hue (degrees), for hex and oklch() colours."""
    match = re.match(r"oklch\(\s*([\d.]+)(%?)\s+[\d.]+%?\s+([\d.]+)", color)
    if match:
        try:
            return float(match.group(1)) / (100 if match.group(2) else 1), float(match.group(3)) % 360
        except ValueError:  # e.g. "1..2"
            return None
    if not color.startswith("#"):
        return None
    digits = color[1:]
    if len(digits) in (3, 4):
        digits = "".join(c * 2 for c in digits)
    try:
        r, g, b = (int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return None
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, math.degrees(math.atan2(bb, a)) % 360


def working(accent: str, mode: str) -> str:
    found = lightness_hue(accent)
    for candidate, light, dark in WORKING:
        if found is None or min(abs(found[1] - candidate), 360 - abs(found[1] - candidate)) >= 40:
            return light if mode == "light" else dark
    return WORKING[0][1 if mode == "light" else 2]


def accent_text(accent: str, text: str, mode: str) -> str:
    """The accent as a text colour. T3's accents are made for buttons, so one too dark for a dark page (or too light
    for a light one) is mixed with the text colour until it reads."""
    a, t = lightness_hue(accent), lightness_hue(text)
    if a is None or t is None or a[0] == t[0]:
        return accent
    target = 0.70 if mode == "dark" else 0.56
    if (mode == "dark" and a[0] >= target) or (mode == "light" and a[0] <= target):
        return accent
    share = max(0.0, min(1.0, (target - t[0]) / (a[0] - t[0])))
    return f"color-mix(in oklab, {accent} {round(share * 100)}%, {text})"


def _mode(page: str, text: str, accent: str, mode: str, glow: bool = False) -> Dict[str, Any]:
    return {"bg": page, "ink": text, "accent": accent, "accent_text": accent_text(accent, text, mode),
            "working": working(accent, mode), "glow": glow and mode == "dark"}


def custom(theme_id: str) -> Optional[Dict[str, Dict[str, Any]]]:
    """A custom T3 theme from T3's themes folder: its page and accent colours, per appearance where it has them. An
    appearance the theme does not describe keeps T3 Code's own page with the theme's accent."""
    if not re.match(r"^[A-Za-z0-9._-]+$", theme_id):
        return None
    try:
        data = json.loads((T3_THEMES_DIR / f"{theme_id}.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    def pick(source: Any, *names: str) -> Optional[str]:
        if not isinstance(source, dict):
            return None
        colors = source.get("colors") if isinstance(source.get("colors"), dict) else {}
        for name in names:
            found = safe(colors.get(name)) or safe(source.get(name))
            if found:
                return found
        return None

    own = data.get("appearance") if data.get("appearance") in MODES else None
    variants = data.get("variants") if isinstance(data.get("variants"), dict) else {}
    out = {}
    for mode in MODES:
        base = BUILT_IN[DEFAULT_THEME][mode]
        sources = [variants.get(mode)] + ([data] if own in (None, mode) else [])
        accent = next((c for c in (pick(s, "accent") for s in sources + [data]) if c), base[2])
        page = next((c for c in (pick(s, "canvas", "background") for s in sources) if c), base[0])
        text = next((c for c in (pick(s, "text", "foreground") for s in sources) if c), base[1])
        out[mode] = _mode(page, text, accent, mode)
    return out


def available() -> List[str]:
    files = sorted(p.stem for p in T3_THEMES_DIR.glob("*.json")) if T3_THEMES_DIR.is_dir() else []
    return list(BUILT_IN) + [f for f in files if f not in BUILT_IN]


def resolve(theme_id: Optional[str]) -> Dict[str, Any]:
    """The colours for a theme id; an unknown id falls back to T3 Code's own look."""
    theme_id = theme_id or DEFAULT_THEME
    if theme_id not in BUILT_IN:
        found = custom(theme_id)
        if found is not None:
            return {"id": theme_id, **found}
        theme_id = DEFAULT_THEME
    return {"id": theme_id, **{mode: _mode(*BUILT_IN[theme_id][mode], mode, theme_id in GLOWING) for mode in MODES}}


# ---- Following T3 Code -----------------------------------------------------------------------------------------------

# Names T3 Code stored for its built-in themes in earlier versions.
LEGACY = {"t3-chat-dark": "t3-chat", "t3-grove": "grove", "t3-ocean": "ocean", "t3-ember": "ember", "t3-iris": "iris"}
_app: Dict[str, Any] = {"choice": {}, "at": 0.0, "busy": False}


def app_choice() -> Dict[str, Optional[str]]:
    """What is chosen in the T3 Code app: "theme", when it is one the dashboard can show ("light", "dark" and
    "system" there are appearances of T3's stock look, not themes), and "appearance" when the app forces light or
    dark instead of following the system."""
    stored = t3client.choices()
    chosen = LEGACY.get(stored.get("theme", ""), stored.get("theme"))
    appearance = stored.get("appearance")
    if stored.get("theme") in MODES and appearance not in MODES:
        appearance = stored["theme"]
    return {"theme": chosen if chosen and (chosen in BUILT_IN or custom(chosen) is not None) else None,
            "appearance": appearance if appearance in MODES else None}


def _refresh() -> None:
    try:
        _app["choice"] = app_choice()
    finally:
        _app["at"], _app["busy"] = time.time(), False


def app_choice_cached() -> Dict[str, Optional[str]]:
    """For the server: never waits. The app's storage is read in the background every few seconds, so a change of
    theme or appearance in T3 Code reaches the dashboard on its own."""
    if time.time() - _app["at"] > 6 and not _app["busy"]:
        _app["busy"] = True
        threading.Thread(target=_refresh, daemon=True).start()
    return _app["choice"]


def active(settings: Dict[str, Any], wait: bool = True) -> Dict[str, Any]:
    """The theme to show: the user's own choice, else the one chosen in the T3 Code app, else the configured one
    (which the day thread keeps equal to T3's environment theme). "appearance" is "light" or "dark" when the app
    (or the `appearance` setting) forces one, else "system": the page then follows the browser."""
    choice = app_choice() if wait else app_choice_cached()
    forced = settings.get("appearance") if settings.get("appearance") in MODES + ("system",) else choice.get("appearance")
    appearance = forced or "system"
    if settings.get("theme_follows_t3", True) and choice.get("theme"):
        return dict(resolve(choice["theme"]), source="app", appearance=appearance)
    return dict(resolve(settings.get("theme")), source="settings", appearance=appearance)
