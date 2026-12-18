# Smart IR Hub

Control infrared appliances from Home Assistant, and follow what you press on their own remotes.

**English** · [Tiếng Việt](README.vi.md)

![The Smart IR Hub panel](docs/images/panel.png)

*Screenshots show sample devices.*

## Progress

"Untested on hardware" means covered by simulated tests only.

| State | Feature |
|---|---|
| Done | Air conditioners, fans and TVs from the bundled library; test before saving |
| Done | State follows the real remote; correction button for toggle fans |
| Done | Fan remote keys as buttons and presets; English and Vietnamese; icon |
| Done, untested on hardware | Lights, switches, projector screens and curtains |
| Done, untested on hardware | Projectors, speakers, amplifiers, boxes, disc players and more |
| Done, untested on hardware | Other appliances: learn keys from a remote |
| Done, untested on hardware | Find the code set by pressing the remote |
| Done, untested on hardware | Online library (Flipper-IRDB) merged into the brand list; more sources |
| Done, untested on hardware | Air conditioners by protocol: Coolix, Fujitsu, Gree, LG, Midea, Panasonic, Samsung |
| Done, untested on hardware | Paste or import: Pronto, Broadlink, raw, Flipper .ir, SmartIR .json; export |
| Done, untested on hardware | Broadlink, Zigbee2MQTT and Tuya (cloud, LocalTuya, Tuya Local) transmitters |
| Done, untested on hardware | Radio (RF): learn from a receiver or paste Flipper .sub RAW files; send |
| Done, untested on hardware | Power or on/off sensor to correct the state; sleep timer |
| Done, untested on hardware | **Reconfigure** an appliance; every remote key fires an event |
| Done, untested on hardware | Sidebar panel and dashboard card |
| To do | Confirm air conditioner and TV sync on real hardware |

## Features

- **Add by brand:** bundled codes and online files appear in one list (🌐 marks online ones). For air conditioners, fans, TVs and lights you can also press a key on the remote.
- **What an online file gives:** TVs, projectors, speakers, amplifiers, boxes, players and lights get a control entity when the key names allow it, plus buttons. Air conditioners, fans and other appliances get buttons only.
- **Switch, screen, curtain:** choose a file by brand, or learn the keys (on/off, or open/close/stop).
- **Other appliances:** add one, press **Configure**, and learn its keys. An event entity fires when you press them on the real remote.
- **More sources:** in the brand step, add GitHub repositories holding Flipper `.ir` files. The built-in online library is [Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB).
- **Sidebar panel:** *Smart IR Hub* (administrators only) shows every device as a remote (TV arrows and OK laid out as a cross), filtered by area, with learn, paste, rename, delete and export. **Sources** lists where codes come from and adds or removes GitHub repositories.
- **Dashboard card:** add a card and pick *Smart IR Hub remote*.

## Requirements

- Home Assistant 2026.8 or later, with an integration that provides `infrared` entities
  (for example ESPHome `ir_rf_proxy`).

## Install

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=thanhnhu&repository=ha-smart-ir-hub&category=integration)

1. In HACS, open ⋮ → **Custom repositories**, add `https://github.com/thanhnhu/ha-smart-ir-hub`
   with type **Integration**, then download **Smart IR Hub**.
   Without HACS, copy `custom_components/smart_ir_hub` into `config/custom_components`.
2. Restart Home Assistant.
3. Add **Smart IR Hub** under *Settings → Devices & services*, once per device. After the first
   one, the *Smart IR Hub* page appears in the sidebar and has its own **Add device** button.

The language follows your Home Assistant profile; English is the fallback.

## Limits of following the remote

The appliance never reports back. Home Assistant only knows what the receiver heard:
buttons on the appliance itself, or presses the receiver missed, are not seen. A fan
with a single cycle button is tracked by counting presses, so one missed press puts it
out of step. If on and off end up swapped, press **Correct on/off state** on the device page.

For air conditioners, set `idle: 50ms` on the ESPHome `remote_receiver` so a long press
is not cut into pieces.

## Development

```
python -m venv .venv && .venv/bin/pip install pytest-homeassistant-custom-component infrared-protocols
.venv/bin/pytest -n 4
```

## Credits

The code library under `custom_components/smart_ir_hub/codes` comes from
[AR Smart IR](https://github.com/marsh4200/ar_smart_ir) (MIT, see
[licenses/AR_SMART_IR.txt](licenses/AR_SMART_IR.txt)), which builds on the
[SmartIR](https://github.com/smartHomeHub/SmartIR) code files; sets missing there were added from SmartIR (MIT, [licenses/SMARTIR.txt](licenses/SMARTIR.txt)). Two-way sync was inspired
by [HAIR](https://github.com/DAB-LABS/HAIR); no code was taken from it.
