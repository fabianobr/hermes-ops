---
name: cooler-led
description: Use when the user asks to change, set, turn off or check the CPU cooler LED / RGB color through Hermes or Telegram - /cooler, muda/deixa/coloca a cor do cooler, LED do processador, RGB do PC, cooler azul/vermelho/verde/roxo, hex color, brilho, efeito respirar/piscar/arco-iris/espectro, desliga/apaga o LED do cooler, status do RGB. Run the fixed OpenRGB script with whitelisted arguments.
license: MIT
metadata:
  hermes:
    version: 1.0.0
    author: hermes-ops
    tags: [hardware, rgb, led, cooler, openrgb, telegram]
    related_skills: [check-system]
---

# Cooler LED

## Overview

Set the CPU cooler LED through OpenRGB with the fixed script:

```bash
python3 ~/AI/hermes-ops/scripts/cooler_led.py <args>
```

Accepted `<args>` (the script rejects anything else and prints its help):

| Request | Args |
|---|---|
| Solid color | `azul`, `vermelho`, `verde`, `branco`, `amarelo`, `laranja`, `roxo`, `rosa`, `magenta`, `lilas`, `ciano`, `turquesa`, `dourado`, `azul-claro`, `azul-escuro`, `verde-claro`, `verde-escuro`, `quente`, `frio`, or `#RRGGBB` |
| Color with brightness | `<cor> <1-100>`, e.g. `roxo 30` |
| Effect | `respirar <cor>`, `piscar <cor>`, `arco-iris`, `espectro` |
| Turn off | `off` |
| Current mode | `status` |
| Help | `ajuda` |

The `/cooler <args>` Telegram command (plugin `cooler-led`) runs the same script without involving the LLM, and clear phrases such as "deixa o cooler azul" are rewritten to it before reaching you. Use this skill for the requests that still reach the agent.

## Workflow

1. Map the request to one argument set from the table. Translate a color the table does not name into the closest `#RRGGBB` hex value.
2. Run the canonical command once with those arguments, each as a separate word. Never run bare `cooler` or `/cooler` in the shell; those are Telegram command names.
3. Return the script's one-line result. A non-zero exit is a failure: relay the error lines it printed and stop.
4. If the request is ambiguous (two colors, "liga o LED" without a color), ask which color instead of guessing.
5. Use Portuguese when the user writes in Portuguese.

## Notes

- Solid colors light only the cooler header and paint the other ARGB headers black. Effects are hardware modes of the whole motherboard controller and reach every header.
- The color lasts until the next boot or resume: the host's `openrgb-off` services reapply the "off" profile on login and after suspend. That is intended.

## Safety Rules

- Run only the canonical script. Do not call `openrgb` directly, load or save profiles, resize zones, or use `--i2c-tools`.
- Do not start, stop or restart OpenRGB or its SDK server, and never start a server bound to `0.0.0.0`.
- Do not edit udev rules, load kernel modules, use `sudo`, or change the `openrgb-off` services.

## Verification

```bash
cd ~/AI/hermes-ops && python3 -m unittest tests.test_cooler_led
COOLER_LED_DRY_RUN=1 python3 ~/AI/hermes-ops/scripts/cooler_led.py azul
```

Both are read-only. The dry run prints the `openrgb` argv it would execute.
