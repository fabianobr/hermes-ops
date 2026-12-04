"""Behavior tests for the cooler LED script and its Hermes plugin."""

from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "cooler_led.py"
PLUGIN_PATH = REPO_ROOT / "config" / "hermes-plugins" / "cooler-led" / "__init__.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = _load("cooler_led_under_test", SCRIPT_PATH)
PLUGIN = _load("cooler_led_plugin_under_test", PLUGIN_PATH)

# Records its argv and prints whatever FAKE_OPENRGB_OUTPUT says, exiting 0 like
# the real binary does even on failure.
FAKE_OPENRGB = """\
#!/usr/bin/env bash
printf '%s\\n' "$*" >>"${FAKE_OPENRGB_LOG}"
printf '%s\\n' "${FAKE_OPENRGB_OUTPUT:-Connected to server}"
exit 0
"""


def run_script(*args: str, output: str = "Connected to server") -> tuple[int, str, list[str]]:
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "openrgb"
        fake.write_text(FAKE_OPENRGB)
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        log = Path(tmp) / "calls.log"
        log.touch()
        env = {
            **os.environ,
            "OPENRGB_BIN": str(fake),
            "FAKE_OPENRGB_LOG": str(log),
            "FAKE_OPENRGB_OUTPUT": output,
            "OPENRGB_COOLER_DEVICE": "0",
            "OPENRGB_COOLER_ZONE": "1",
            "OPENRGB_ZONE_COUNT": "3",
        }
        env.pop("COOLER_LED_DRY_RUN", None)
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), *args],
            capture_output=True, text=True, env=env, timeout=30,
        )
        return result.returncode, result.stdout, log.read_text().splitlines()


class PlanTests(unittest.TestCase):
    def test_named_and_hex_colors(self):
        self.assertEqual(SCRIPT.plan(["Azul"]), {"action": "color", "color": "0000FF"})
        self.assertEqual(SCRIPT.plan(["#ff8800"]), {"action": "color", "color": "FF8800"})
        self.assertEqual(SCRIPT.plan(["cor", "vermelho"])["color"], "FF0000")
        self.assertEqual(SCRIPT.plan(["azul", "claro"])["color"], "00A0FF")
        self.assertEqual(SCRIPT.plan(["lilás"])["color"], "C060FF")

    def test_brightness_scales_color(self):
        self.assertEqual(SCRIPT.plan(["branco", "50%"])["color"], "808080")
        for bad in ("0", "101", "muito"):
            with self.assertRaises(SCRIPT.UsageError):
                SCRIPT.plan(["branco", bad])

    def test_effects(self):
        self.assertEqual(
            SCRIPT.plan(["respirar", "verde"]),
            {"action": "effect", "mode": "Breathing", "color": "00FF00"},
        )
        self.assertEqual(SCRIPT.plan(["arco", "iris"])["mode"], "Rainbow")
        with self.assertRaises(SCRIPT.UsageError):
            SCRIPT.plan(["respirar"])
        with self.assertRaises(SCRIPT.UsageError):
            SCRIPT.plan(["arco-iris", "azul"])

    def test_off_status_help(self):
        self.assertEqual(SCRIPT.plan(["apagar"]), {"action": "off"})
        self.assertEqual(SCRIPT.plan(["status"]), {"action": "status"})
        self.assertEqual(SCRIPT.plan([]), {"action": "help"})

    def test_rejects_anything_outside_the_vocabulary(self):
        for args in (["azul;", "rm"], ["$(id)"], ["--device", "1"], ["a", "b", "c", "d"]):
            with self.assertRaises(SCRIPT.UsageError, msg=args):
                SCRIPT.plan(args)


class ScriptExecutionTests(unittest.TestCase):
    def test_solid_color_lights_only_the_cooler_zone(self):
        code, out, calls = run_script("azul")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertIn("--zone 0 --mode Direct --color 000000", calls[0])
        self.assertIn("--zone 1 --mode Direct --color 0000FF", calls[0])
        self.assertIn("--zone 2 --mode Direct --color 000000", calls[0])
        self.assertIn("#0000FF", out)

    def test_off_uses_hardware_off_mode(self):
        code, _, calls = run_script("off")
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["--device 0 --mode Off"])

    def test_invalid_input_never_calls_openrgb(self):
        code, out, calls = run_script("azul;rm")
        self.assertEqual(code, 2)
        self.assertEqual(calls, [])
        self.assertIn("Uso:", out)

    def test_openrgb_error_output_is_a_failure(self):
        code, out, _ = run_script("verde", output='Error: Cannot find device "0"')
        self.assertEqual(code, 1)
        self.assertIn("Cannot find device", out)

    def test_i2c_and_no_server_noise_is_not_a_failure(self):
        noise = "Connection attempt failed\n[i2c_smbus_linux] Failed to read i2c device PCI device ID"
        code, out, _ = run_script("verde", output=noise)
        self.assertEqual(code, 0, out)

    def test_status_summarizes_modes(self):
        listing = "0: Board\n  Type: Motherboard\n  Modes: [Direct] Off Static\n  Zones: 'A' 'B'"
        code, out, calls = run_script("status", output=listing)
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["--list-devices"])
        self.assertIn("Modes: [Direct] Off Static", out)
        self.assertNotIn("Type:", out)
        self.assertIn("Sem servidor SDK", out)


def make_event(text: str, message_type: str = "text"):
    return SimpleNamespace(
        text=text,
        message_type=SimpleNamespace(value=message_type),
        source=SimpleNamespace(platform=SimpleNamespace(value="telegram")),
    )


class RouterTests(unittest.TestCase):
    def extract(self, text: str):
        return PLUGIN.extract_cooler_args(text, SCRIPT)

    def test_routes_clear_requests(self):
        cases = {
            "deixa o cooler azul": "azul",
            "Muda o LED do processador pra vermelho": "vermelho",
            "cooler roxo 30%": "roxo 30",
            "coloca o rgb em azul claro com brilho 40": "azul-claro 40",
            "cooler #FF8800": "#ff8800",
            "faz o cooler respirar verde": "respirar verde",
            "coloca arco íris no cooler": "arco-iris",
            "desliga o led do cooler": "off",
            "apaga o RGB": "off",
        }
        for text, expected in cases.items():
            self.assertEqual(self.extract(text), expected, text)

    def test_leaves_ambiguous_or_unrelated_requests_to_the_agent(self):
        for text in (
            "apaga a luz da sala",
            "deixa o led azul",
            "como faço pra mudar a cor do cooler?",
            "não deixa o cooler azul",
            "cooler azul ou verde?",
            "desliga o cooler e deixa azul",
            "o cooler está fazendo barulho",
            "respirar azul no cooler com brilho 30",
            "qual a cor do cooler",
        ):
            self.assertIsNone(self.extract(text), text)

    def test_hook_rewrites_text_only(self):
        with patch.object(PLUGIN, "_load_vocabulary", return_value=SCRIPT):
            self.assertEqual(
                PLUGIN.route_cooler_led(event=make_event("deixa o cooler verde")),
                {"action": "rewrite", "text": "/cooler verde"},
            )
            self.assertIsNone(PLUGIN.route_cooler_led(event=make_event("/cooler verde")))
            self.assertIsNone(
                PLUGIN.route_cooler_led(event=make_event("deixa o cooler verde", "voice"))
            )

    def test_command_runs_script_without_shell(self):
        completed = subprocess.CompletedProcess([], 0, stdout="LED do cooler em #00FF00.\n")
        with patch.object(PLUGIN.subprocess, "run", return_value=completed) as run:
            with patch.dict(os.environ, {"COOLER_LED_SCRIPT": str(SCRIPT_PATH)}):
                reply = PLUGIN.cooler_command("verde 50")
        self.assertEqual(reply, "LED do cooler em #00FF00.")
        argv = run.call_args.args[0]
        self.assertEqual(argv[1:], [str(SCRIPT_PATH), "verde", "50"])
        self.assertNotIn("shell", run.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
