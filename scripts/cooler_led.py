#!/usr/bin/env python3
"""Set the CPU cooler LED through OpenRGB with a fixed, whitelisted vocabulary.

Usage:
    python3 scripts/cooler_led.py azul
    python3 scripts/cooler_led.py "#ff8800" 40      # color at 40% brightness
    python3 scripts/cooler_led.py respirar verde    # hardware breathing effect
    python3 scripts/cooler_led.py arco-iris
    python3 scripts/cooler_led.py off
    python3 scripts/cooler_led.py status
    python3 scripts/cooler_led.py ajuda

Dry run (prints the openrgb argv without touching the hardware):
    COOLER_LED_DRY_RUN=1 python3 scripts/cooler_led.py azul

Every argument is validated against the tables below before anything runs, and
openrgb is called with an argv list, never through a shell. This is what lets
Hermes pass Telegram text to it safely.

Solid colors use Direct mode on the cooler zone only and paint the other zones
black. Effects (breathing, rainbow, ...) are hardware modes of the whole
controller, so they also reach anything else plugged into the other headers.

Host-specific values come from the environment:
    OPENRGB_BIN            openrgb binary            (default: openrgb)
    OPENRGB_COOLER_DEVICE  device index or name      (default: 0)
    OPENRGB_COOLER_ZONE    zone index of the cooler  (default: 1)
    OPENRGB_ZONE_COUNT     zones on that device      (default: 3)
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unicodedata

COLORS = {
    "vermelho": "FF0000", "red": "FF0000",
    "verde": "00FF00", "green": "00FF00",
    "azul": "0000FF", "blue": "0000FF",
    "branco": "FFFFFF", "white": "FFFFFF",
    "amarelo": "FFC800", "yellow": "FFC800",
    "laranja": "FF5000", "orange": "FF5000",
    "roxo": "8000FF", "purple": "8000FF", "violeta": "8000FF",
    "rosa": "FF2080", "pink": "FF2080",
    "magenta": "FF00FF", "lilas": "C060FF",
    "ciano": "00FFFF", "cyan": "00FFFF", "turquesa": "00FFB0",
    "azul-claro": "00A0FF", "azul-escuro": "0010A0",
    "verde-claro": "60FF40", "verde-escuro": "006000",
    "dourado": "FFA000", "gold": "FFA000",
    "quente": "FF9040", "frio": "A0C8FF",
}

HELP_COLORS = (
    "vermelho", "verde", "azul", "branco", "amarelo", "laranja", "roxo", "rosa",
    "magenta", "lilas", "ciano", "turquesa", "dourado", "azul-claro",
    "azul-escuro", "verde-claro", "verde-escuro", "quente", "frio",
)

# Effect keyword -> (OpenRGB mode name, whether it takes a color).
EFFECTS = {
    "respirar": ("Breathing", True), "respirando": ("Breathing", True),
    "breathing": ("Breathing", True), "pulsar": ("Breathing", True),
    "piscar": ("Flashing", True), "piscando": ("Flashing", True),
    "flashing": ("Flashing", True),
    "arco-iris": ("Rainbow", False), "rainbow": ("Rainbow", False),
    "espectro": ("Spectrum Cycle", False), "ciclo": ("Spectrum Cycle", False),
    "spectrum": ("Spectrum Cycle", False),
}

OFF_WORDS = {"off", "desligar", "desliga", "desligado", "apagar", "apaga",
             "apagado", "preto", "black", "nenhuma"}
STATUS_WORDS = {"status", "estado"}
HELP_WORDS = {"ajuda", "help", "cores", "colors", "opcoes", "?"}

HEX_RE = re.compile(r"^#?([0-9a-f]{6})$")
# openrgb exits 0 even when it rejects a device, zone, mode or color; those
# failures are always printed as "Error: ..." lines. Other noise, such as the
# I2C/SMBus warnings or "Connection attempt failed" when no SDK server is
# running, is harmless for this USB controller and must not count.
ERROR_RE = re.compile(r"^\s*Error\b")

MAX_ARGS = 3


class UsageError(ValueError):
    pass


def normalize(token: str) -> str:
    decomposed = unicodedata.normalize("NFKD", token)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return plain.strip().lower().replace("_", "-")


def parse_color(token: str) -> str:
    key = normalize(token)
    if key in COLORS:
        return COLORS[key]
    match = HEX_RE.match(key)
    if match:
        return match.group(1).upper()
    raise UsageError(f"cor desconhecida: {token!r}")


def parse_brightness(token: str) -> int:
    value = normalize(token).rstrip("%")
    if not value.isdigit() or not 1 <= int(value) <= 100:
        raise UsageError(f"brilho deve ser 1-100, recebido {token!r}")
    return int(value)


def scale(hex_color: str, percent: int) -> str:
    channels = [int(hex_color[i:i + 2], 16) for i in (0, 2, 4)]
    return "".join(f"{round(c * percent / 100):02X}" for c in channels)


def merge_compound_names(tokens: list[str]) -> list[str]:
    """Join "azul claro" / "arco iris" into their hyphenated table keys."""
    merged: list[str] = []
    for token in tokens:
        if merged and f"{merged[-1]}-{token}" in COLORS.keys() | EFFECTS.keys():
            merged[-1] = f"{merged[-1]}-{token}"
        else:
            merged.append(token)
    return merged


def plan(argv: list[str]) -> dict:
    """Turn user tokens into an action, or raise UsageError."""
    tokens = merge_compound_names([normalize(a) for a in argv if a.strip()])
    if tokens and tokens[0] in {"cor", "color"}:
        tokens = tokens[1:]
    if not tokens or tokens[0] in HELP_WORDS:
        return {"action": "help"}
    if len(tokens) > MAX_ARGS:
        raise UsageError("argumentos demais")

    head, rest = tokens[0], tokens[1:]
    if head in STATUS_WORDS and not rest:
        return {"action": "status"}
    if head in OFF_WORDS and not rest:
        return {"action": "off"}

    if head in EFFECTS:
        mode, takes_color = EFFECTS[head]
        if not takes_color:
            if rest:
                raise UsageError(f"o efeito {head!r} nao aceita cor")
            return {"action": "effect", "mode": mode, "color": None}
        if len(rest) != 1:
            raise UsageError(f"o efeito {head!r} precisa de uma cor, ex.: {head} azul")
        return {"action": "effect", "mode": mode, "color": parse_color(rest[0])}

    color = parse_color(head)
    if len(rest) > 1:
        raise UsageError("use: <cor> [brilho 1-100]")
    if rest:
        color = scale(color, parse_brightness(rest[0]))
    return {"action": "color", "color": color}


def settings() -> dict:
    zone_count = int(os.environ.get("OPENRGB_ZONE_COUNT", "3"))
    zone = int(os.environ.get("OPENRGB_COOLER_ZONE", "1"))
    if not 0 <= zone < zone_count:
        raise UsageError("OPENRGB_COOLER_ZONE fora do intervalo de zonas")
    return {
        "bin": os.environ.get("OPENRGB_BIN", "openrgb"),
        "device": os.environ.get("OPENRGB_COOLER_DEVICE", "0"),
        "zone": zone,
        "zone_count": zone_count,
    }


def openrgb_argv(step: dict, cfg: dict) -> list[str]:
    base = [cfg["bin"]]
    device = cfg["device"]
    action = step["action"]
    if action == "status":
        return base + ["--list-devices"]
    if action == "off":
        return base + ["--device", device, "--mode", "Off"]
    if action == "effect":
        argv = base + ["--device", device, "--mode", step["mode"]]
        return argv + (["--color", step["color"]] if step["color"] else [])
    # Solid color: Direct mode, cooler zone lit, every other zone black, so a
    # previous Direct buffer never leaks onto the other headers.
    argv = base
    for zone in range(cfg["zone_count"]):
        color = step["color"] if zone == cfg["zone"] else "000000"
        argv += ["--device", device, "--zone", str(zone), "--mode", "Direct", "--color", color]
    return argv


def describe(step: dict) -> str:
    action = step["action"]
    if action == "off":
        return "LED do cooler desligado (modo Off)."
    if action == "effect":
        suffix = f" na cor #{step['color']}" if step["color"] else ""
        return f"Efeito {step['mode']}{suffix} aplicado (vale para todos os headers ARGB)."
    return f"LED do cooler em #{step['color']}."


def help_text() -> str:
    return "\n".join([
        "Uso: /cooler <cor> [brilho] | <efeito> [cor] | off | status",
        "Cores: " + ", ".join(HELP_COLORS) + ", ou hex #RRGGBB",
        "Efeitos: respirar <cor>, piscar <cor>, arco-iris, espectro",
        "Exemplos: /cooler azul  |  /cooler #ff8800 40  |  /cooler respirar roxo  |  /cooler off",
    ])


def summarize_status(output: str, device: str) -> str:
    lines = output.splitlines()
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(device)}: ", line) or (not device.isdigit() and device in line):
            block = [line.strip()]
            for follow in lines[i + 1:]:
                if re.match(r"^\d+: ", follow):
                    break
                if re.match(r"^\s+(Modes|Zones):", follow):
                    block.append(follow.strip())
            return "\n".join(block)
    return "Dispositivo do cooler nao encontrado no OpenRGB."


def main(argv: list[str]) -> int:
    try:
        step = plan(argv)
        cfg = settings()
    except UsageError as exc:
        print(f"Erro: {exc}\n\n{help_text()}")
        return 2
    if step["action"] == "help":
        print(help_text())
        return 0

    command = openrgb_argv(step, cfg)
    if os.environ.get("COOLER_LED_DRY_RUN") == "1":
        print("DRY RUN: " + " ".join(command))
        return 0

    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        print(f"Erro: binario do OpenRGB nao encontrado ({cfg['bin']}).")
        return 3
    except subprocess.TimeoutExpired:
        print("Erro: o OpenRGB nao respondeu em 60s.")
        return 4
    output = (result.stdout or "") + (result.stderr or "")

    if step["action"] == "status":
        report = "Modo ativo entre colchetes:\n" + summarize_status(output, cfg["device"])
        if "Connected to server" not in output:
            report += ("\n(Sem servidor SDK do OpenRGB: o modo mostrado e o padrao do driver, "
                       "nao o lido do hardware.)")
        print(report)
        return 0 if result.returncode == 0 else 1

    errors = [line for line in output.splitlines() if ERROR_RE.search(line)]
    if result.returncode != 0 or errors:
        print("Erro ao aplicar no OpenRGB:\n" + "\n".join(errors or output.splitlines()[-5:]))
        return 1
    print(describe(step))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
