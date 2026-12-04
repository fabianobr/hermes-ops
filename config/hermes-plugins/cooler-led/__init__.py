"""/cooler command and natural-language routing for the CPU cooler LED.

The command handler runs scripts/cooler_led.py with an argv list, never a
shell. The script owns the vocabulary (colors, effects, brightness) and rejects
anything outside it, so the arguments typed in Telegram never reach openrgb
unvalidated.

The router only rewrites messages that clearly target the cooler LED and name
exactly one action. Everything else, including any doubt, reaches the agent,
which can use the cooler-led skill or ask. Changing an LED color is harmless,
but "apaga a luz" or "deixa verde" belong to other skills (smart home), so the
target words are deliberately narrow.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)

_DEFAULT_SCRIPT = Path.home() / "AI" / "hermes-ops" / "scripts" / "cooler_led.py"
_TIMEOUT_SECONDS = 90

_MENU_DESCRIPTION = "CPU cooler LED: /cooler <cor|efeito|off|status>"

_CONCEPTUAL_PATTERN = re.compile(
    r"\b(?:o que|como (?:funciona|faco|posso|uso|usar|seria|configur\w*)|explic\w*|"
    r"por que|porque|qual (?:e|a|o)|quais|tem como|da pra|consegue|sabe)\b"
)
_NEGATION_PATTERN = re.compile(r"\b(?:nao|nunca|jamais|nem)\b")

# Words that unambiguously point at the cooler lighting. Bare "luz" is left out
# on purpose: room lights are a smart-home request.
_STRONG_TARGET_PATTERN = re.compile(r"\b(?:cooler|watercooler|water cooler|aio|rgb)\b")
_LED_PATTERN = re.compile(r"\bleds?\b")
_PC_PATTERN = re.compile(r"\b(?:processador|cpu|pc|computador|maquina|gabinete)\b")

_OFF_VERBS = {"desliga", "desligue", "desligar", "apaga", "apague", "apagar", "off"}
_HEX_PATTERN = re.compile(r"(?<![0-9a-z])#([0-9a-f]{6})\b")
_PERCENT_PATTERN = re.compile(r"\b(\d{1,3}) ?%")
_BRIGHTNESS_PATTERN = re.compile(r"\bbrilho (?:de |em |a )?(\d{1,3})\b")


def _script_path() -> Path:
    return Path(os.environ.get("COOLER_LED_SCRIPT", str(_DEFAULT_SCRIPT))).expanduser()


_VOCAB_CACHE: dict[str, Any] = {}


def _load_vocabulary() -> Any | None:
    """Import the script as a module so routing and execution share one table."""
    path = _script_path()
    if str(path) in _VOCAB_CACHE:
        return _VOCAB_CACHE[str(path)]
    try:
        spec = importlib.util.spec_from_file_location("cooler_led_script", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (OSError, SyntaxError, ImportError):
        logger.warning("cooler-led: could not load %s", path, exc_info=True)
        return None
    _VOCAB_CACHE[str(path)] = module
    return module


def normalize_request(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(c for c in decomposed if not unicodedata.combining(c))
    words_only = re.sub(r"[^a-z0-9%#-]+", " ", ascii_text.lower())
    return " ".join(words_only.split())


def _mentions_cooler(normalized: str) -> bool:
    if _STRONG_TARGET_PATTERN.search(normalized):
        return True
    return bool(_LED_PATTERN.search(normalized) and _PC_PATTERN.search(normalized))


def extract_cooler_args(text: str, vocab: Any | None = None) -> str | None:
    """Return the /cooler arguments for an unambiguous request, else None."""
    vocab = vocab or _load_vocabulary()
    if vocab is None:
        return None

    normalized = normalize_request(text)
    if not normalized or not _mentions_cooler(normalized):
        return None
    if _CONCEPTUAL_PATTERN.search(normalized) or _NEGATION_PATTERN.search(normalized):
        return None

    hexes = _HEX_PATTERN.findall(normalized)
    words = vocab.merge_compound_names(
        [w.strip("-") for w in re.sub(r"#[0-9a-f]{6}", " ", normalized).split()]
    )
    colors = [w for w in words if w in vocab.COLORS] + [f"#{h}" for h in hexes]
    effects = [w for w in words if w in vocab.EFFECTS]
    off = any(w in _OFF_VERBS for w in words)

    brightness = _PERCENT_PATTERN.findall(normalized) + _BRIGHTNESS_PATTERN.findall(normalized)

    if off:
        if colors or effects or brightness:
            return None
        return "off"

    if len(colors) > 1 or len(effects) > 1 or len(set(brightness)) > 1:
        return None
    if effects:
        if brightness:
            return None
        args = [effects[0]] + colors
    elif colors:
        args = colors + brightness[:1]
    else:
        return None

    try:
        vocab.plan(args)
    except vocab.UsageError:
        return None
    return " ".join(args)


def _message_type_value(event: Any) -> str:
    message_type = getattr(event, "message_type", "")
    return str(getattr(message_type, "value", message_type)).lower()


def _platform_value(event: Any) -> str:
    source = getattr(event, "source", None)
    platform = getattr(source, "platform", "")
    return str(getattr(platform, "value", platform)).lower()


def route_cooler_led(**kwargs: Any) -> dict[str, str] | None:
    """Rewrite matching text requests to /cooler <args>. Voice is not routed."""
    event = kwargs.get("event")
    if event is None:
        return None

    text = str(getattr(event, "text", "") or "").strip()
    if not text or text.startswith("/"):
        return None
    if _message_type_value(event) not in {"", "text"}:
        return None

    args = extract_cooler_args(text)
    if args is None:
        return None

    logger.info(
        "Routing natural cooler LED request to /cooler (platform=%s)",
        _platform_value(event) or "unknown",
    )
    return {"action": "rewrite", "text": f"/cooler {args}"}


def cooler_command(raw_args: str) -> str:
    """Run the fixed script with whitespace-split arguments (no shell)."""
    script = _script_path()
    if not script.is_file():
        return f"Script do cooler nao encontrado: {script}"
    argv = (raw_args or "").split()
    try:
        result = subprocess.run(
            [sys.executable, str(script), *argv],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return "O script do cooler nao respondeu a tempo."
    output = (result.stdout or result.stderr or "").strip()
    return output or f"Script do cooler terminou com codigo {result.returncode}."


def register(ctx: Any) -> None:
    ctx.register_hook("pre_gateway_dispatch", route_cooler_led)
    ctx.register_command(
        "cooler",
        cooler_command,
        description=_MENU_DESCRIPTION,
        args_hint="<cor|efeito|off|status>",
    )
