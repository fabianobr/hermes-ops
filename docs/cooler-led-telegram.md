# Cooler LED Through Telegram

## Purpose

Let the operator change the CPU cooler LED color from Telegram without giving
Hermes free access to `openrgb` (profiles, I2C tools, SDK server, zone resizing).

## Components

- [scripts/cooler_led.py](../scripts/cooler_led.py): the only thing that calls
  `openrgb`. Validates every argument against a fixed vocabulary and runs
  `openrgb` with an argv list, never a shell.
- [config/hermes-plugins/cooler-led/](../config/hermes-plugins/cooler-led/):
  registers `/cooler <args>` (runs the script, no LLM) and a
  `pre_gateway_dispatch` hook that rewrites clear phrases to `/cooler <args>`.
- [config/hermes-skills/cooler-led/SKILL.md](../config/hermes-skills/cooler-led/SKILL.md):
  the agent path for requests the router leaves alone.

## Hardware Mapping

The cooler is on one ARGB header of the motherboard's ASUS Aura USB
controller. Identify it once by lighting each zone a different color:

```bash
openrgb -d 0 -z 0 -m Direct -c FF0000 -d 0 -z 1 -m Direct -c 00FF00 -d 0 -z 2 -m Direct -c 0000FF
```

On the reference host the cooler showed green, so `OPENRGB_COOLER_ZONE=1`
(the script default). Override `OPENRGB_COOLER_DEVICE`, `OPENRGB_COOLER_ZONE`
and `OPENRGB_ZONE_COUNT` in the gateway environment if the hardware differs.

Solid colors use Direct mode on the cooler zone and paint the other zones
black. Effects (`respirar`, `piscar`, `arco-iris`, `espectro`) and `off` are
hardware modes of the whole controller.

When an OpenRGB SDK server is listening on `localhost:6742`, the CLI connects
to it (about 0.2 s). Otherwise it detects the hardware directly, which takes
longer and needs the `uaccess` ACL on `/dev/hidraw*` that only exists during
an active graphical session.

## Install

```bash
mkdir -p ~/.hermes/skills/hardware/cooler-led ~/.hermes/plugins/cooler-led
install -m 600 ~/AI/hermes-ops/config/hermes-skills/cooler-led/SKILL.md ~/.hermes/skills/hardware/cooler-led/SKILL.md
install -m 600 ~/AI/hermes-ops/config/hermes-plugins/cooler-led/plugin.yaml ~/.hermes/plugins/cooler-led/plugin.yaml
install -m 600 ~/AI/hermes-ops/config/hermes-plugins/cooler-led/__init__.py ~/.hermes/plugins/cooler-led/__init__.py
hermes plugins enable cooler-led      # decline the tool-override prompt
hermes gateway restart
```

## Usage

```text
/cooler azul
/cooler #ff8800 40
/cooler respirar roxo
/cooler arco-iris
/cooler off
/cooler status
/cooler ajuda
```

Phrases routed without the LLM (text messages only):

```text
deixa o cooler azul
muda o LED do processador pra vermelho
coloca o rgb em azul claro com brilho 40
faz o cooler respirar verde
desliga o led do cooler
```

The router needs a word that clearly targets the PC lighting (`cooler`, `rgb`,
`aio`, or `led` together with `processador`/`cpu`/`pc`/`computador`/`gabinete`)
and exactly one action. "Apaga a luz", questions, negations and mixed requests
go to the agent.

## Interaction With The Boot/Resume "off" Services

The host user services `openrgb-off.service` (login) and
`openrgb-off-sleepwatch.service` (resume) reapply the `off` profile, so a color
set from Telegram lasts until the next login or resume. If the LED still comes
up lit at power-on before login, that is the color stored in the Aura
controller itself; OpenRGB's Direct mode is not written to the device.

## Validation

```bash
python3 -m py_compile scripts/cooler_led.py config/hermes-plugins/cooler-led/__init__.py
python3 -m unittest tests.test_cooler_led
COOLER_LED_DRY_RUN=1 python3 scripts/cooler_led.py respirar verde
```
