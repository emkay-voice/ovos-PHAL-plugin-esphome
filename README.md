# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-PHAL-plugin-esphome/main/res/icon.png' card_color='#18BCF2' width='50' height='50' style='vertical-align:bottom'/> ovos-PHAL-plugin-esphome

Any OpenVoiceOS as a device in Home Assistant – found by itself and added with
ESPHome, which Home Assistant has built in, so there is **no integration to
install**. It works on any OpenVoiceOS: ovos-installer, raspOVOS, a Mark II,
[Emkay](https://emkay.ai) …

> **Alpha** – it works, and its entities may still change a little before 0.1.0.

## What Home Assistant gets

One device, named after the machine, with:

| | Entity | |
|---|---|---|
| **Voice** | State | idle, listening, thinking, speaking or asleep |
| | Last heard, Last said | what it heard and what it answered |
| | Say | type a text, and it says it out loud |
| | Ask | type a question or a command, as if it was said |
| | Listen, Stop | as the wake word, and as "stop" |
| **Controls** | Volume | 0–100 % |
| | Microphone off | the microphone muted, or not |
| | Asleep | sleep mode: it only listens for "wake up" |
| **Configuration** | Restart the services, Restart, Shut down | done by [ovos-PHAL-plugin-system](https://github.com/OpenVoiceOS/ovos-PHAL-plugin-system), where it is installed |
| **Diagnostics** | Temperature, Memory in use, Free space, Wi-Fi signal, Up for | the machine's |

The names are in the device's language (14 languages), and neutral – the device's
own name, maker and model say what it is. The states arrive the
moment they change, so an automation can follow what is said: *when Last heard
changes*, *when State is speaking*, or *Say* "dinner is ready" in the kitchen.

## Adding it to Home Assistant

Install it next to OpenVoiceOS and restart PHAL:

```sh
pip install ovos-PHAL-plugin-esphome
```

Home Assistant shows the device under **Settings → Devices & services →
Discovered** within a minute: press **Add**. If it doesn't find it (another
network, mDNS blocked), add the **ESPHome** integration by hand with the
device's address and port **6054**.

## Home Assistant for OpenVoiceOS

It goes the other way too: OpenVoiceOS gets Home Assistant's states on its bus
and can do Home Assistant's actions – a skill needs no address or token of its
own, and nothing is set up twice.

- **States** – a skill asks for an entity (`ovos.esphome.ha.watch`), and Home
  Assistant tells its state at once and every time it changes
  (`ovos.esphome.ha.state`): who is home, the sun, a door, the weather. The
  `watch` setting asks for some from the start.
- **Actions** – `ovos.esphome.ha.action` with `{"action": "light.turn_on",
  "data": {"entity_id": "light.kitchen"}}`, and with `"response": true` Home
  Assistant's answer comes back (a forecast, a calendar's events). Home
  Assistant only takes actions from a device it is allowed to: in the device's
  options (*Settings → Devices & services → ESPHome → the device → Configure*),
  turn on **Allow the device to perform Home Assistant actions**.

```python
self.bus.emit(Message("ovos.esphome.ha.watch", {"entity_id": "person.anna"}))
self.add_event("ovos.esphome.ha.state", self.handle_state)    # {entity_id, attribute, state}
self.bus.emit(Message("ovos.esphome.ha.action", {"action": "scene.turn_on",
                                                 "data": {"entity_id": "scene.movie"}}))
```

**Home Assistant's Assist in the pipeline, or as the brain** – the device is also a
link for [ovos-assist-pipeline-plugin](https://github.com/emkay-voice/ovos-assist-pipeline-plugin):
with its brain stage last in OpenVoiceOS' pipeline, everything the device's own
skills don't take goes to the assistant chosen in Home Assistant, through the
action `conversation.process` – again no token, only *Allow the device to
perform Home Assistant actions*. `assist_link: false` leaves that to another link.

All the messages are in [docs/bus.yaml](https://github.com/emkay-voice/ovos-PHAL-plugin-esphome/blob/main/docs/bus.yaml).

## An Assist satellite

With `"voice": true` the device is also a voice satellite in Home Assistant, as
an ESPHome voice device is: Home Assistant gives it an *Assist satellite* entity
and lets you choose its pipeline. OpenVoiceOS still hears the wake word and
records what is said; the speech-to-text plugin that comes in this package
sends it to Home Assistant, and Home Assistant's pipeline does the rest – its
speech-to-text, its agent (an LLM too), its voice. The answer is played on the
device, Home Assistant can ask back, and announcements from Home Assistant
(`assist_satellite.announce`, *start conversation*) are spoken here.

```json
"listener": {"stt": {"module": "ovos-stt-plugin-esphome"}},
"PHAL": {"ovos-PHAL-plugin-esphome": {"voice": true}}
```

The listener then gets no text of its own, as Home Assistant does the thinking;
`"ovos-stt-plugin-esphome": {"keep_text": true}` gives it what Home Assistant
heard, for OpenVoiceOS' skills too. The wake word stays OpenVoiceOS', so
Home Assistant's wake-word choice is empty. (For OpenVoiceOS' own skills with
Home Assistant only as the brain, use ovos-assist-pipeline-plugin above instead.)

## Without the control panel

The settings are in `~/.config/mycroft/mycroft.conf`, under `PHAL` → `ovos-PHAL-plugin-esphome`:

| Setting | Default | What it does |
|---|---|---|
| `name` | not set | The device's name on the network (lower case, digits, dashes). Not set: the host name |
| `friendly_name` | not set | What Home Assistant calls it. Not set: "OpenVoiceOS *host*" |
| `area` | `""` | The area Home Assistant suggests for it |
| `port` | `6054` | The port it answers on (6053 is left for Linux Voice Assistant on the same machine) |
| `system` | `true` | The machine's sensors |
| `system_buttons` | `true` | The restart and shut-down buttons |
| `watch` | `[]` | Home Assistant entities whose states go on the bus from the start |
| `assist_link` | `true` | A link for [ovos-assist-pipeline-plugin](https://github.com/emkay-voice/ovos-assist-pipeline-plugin) |
| `voice` | `false` | An Assist satellite, above |
| `encryption_key_file` | not set | ESPHome's encryption: the key is made in this file the first time (32 bytes, base64), and Home Assistant asks for it when the device is added |
| `encryption_key` | not set | The key itself, instead of the file |
| `sendspin_control_socket` | not set | A [Sendspin player](#a-sendspin-player-paired-by-home-assistant) on the same machine: the control socket of its `sendspin-cli` |
| `extras` | `[]` | Files with a device's own entities, below |
| `model` | `"OpenVoiceOS"` | Shown on the device page |
| `manufacturer` | `"OpenVoiceOS"` | Shown on the device page |
| `project` | `"OpenVoiceOS.ovos"` | Shown on the device page |
| `version` | not set | Shown on the device page. Not set: OVOS' own |
| `mac` | not set | The device's MAC address. Not set: it finds one |
| `data_path` | `"/"` | The disk whose free space is shown |
| `enabled` | `true` | The plugin itself. `false` turns it off |

For example, a device in the kitchen, with encryption:

```json
{
  "PHAL": {
    "ovos-PHAL-plugin-esphome": {
      "friendly_name": "Kitchen",
      "area": "Kitchen",
      "encryption_key_file": "~/.config/ovos-esphome.key"
    }
  }
}
```

If `mycroft.conf` already has a `PHAL` part, put the plugin's part inside it. Restart OpenVoiceOS
afterwards.

When a client is turned away by the encryption – Home Assistant from before the key, or with an old one –
the device calls `device.on_refused("no key")` or `device.on_refused("another key")`, if it is set (in an
extra's `entities(device, config)`, for example). Home Assistant itself only says it wants a key; this is
where the device can say where to find it.

Without a key the connection is plaintext – fine on a home network you trust, but anyone on it can then read
what goes over it.

The speech-to-text plugin in the package has two settings, under `stt` → `ovos-stt-plugin-esphome`: `keep_text`
(`false`, [above](#an-assist-satellite)) and `timeout` (`20` seconds).

## A Sendspin player, paired by Home Assistant

Music Assistant has to pair with a Sendspin player before it may play on it. When
[`sendspin-cli`](https://github.com/Sendspin/sendspin-cpp-cli) runs on the same machine, set
`sendspin_control_socket` to its control socket (for a user service,
`/run/user/1000/sendspin-cli-8928.sock` by default, or what its `--control-socket` says). The
device then tells Home Assistant the player's client id, and hands Home Assistant the player's
pairing token when it asks; Music Assistant gets it from Home Assistant and pairs the player by
itself. Nothing to type in.

It needs Home Assistant 2026.11 or newer, Music Assistant 2.11 or newer with Home Assistant
added to it, and encryption (`encryption_key_file`): without a key the device hands out no token.
The token is a secret; it is never written to the log.

## A device's own entities

A device has things of its own – a screen's light, an update, a LED ring. An
extras file is a Python file with one function, giving the entities:

```python
from ovos_phal_plugin_esphome import Light, Select, Update

def entities(device, config):
    return [
        Light("screen", "Screen", get=lambda: (True, 0.8), set=lambda on, brightness: ...),
        Select("shows", "Screen shows", options=["Face", "Clock"], get=lambda: "Face", set=lambda o: ...),
        Update("firmware", "My device", get=lambda: {"current": "1.0", "latest": "1.1"}, install=...),
    ]
```

There are `Button`, `Switch`, `Number`, `Sensor`, `TextSensor`, `BinarySensor`,
`Text`, `Select`, `Light` and `Update` – see
[entities.py](https://github.com/emkay-voice/ovos-PHAL-plugin-esphome/blob/main/ovos_phal_plugin_esphome/entities.py).
Call `device.changed(entity)` when something changes by itself, and Home
Assistant is told at once (otherwise every 10 seconds).

## Without OpenVoiceOS

The same device runs on its own, for a machine where OpenVoiceOS doesn't run
it – or where another voice does, such as Linux Voice Assistant:

```sh
python -m ovos_phal_plugin_esphome --extras my_device.py
```

The voice entities come only when OpenVoiceOS' bus answers (`--no-bus` leaves
them out); the machine's sensors and the extras are always there. For example,
Emkay does this when Home Assistant is its brain: Linux Voice Assistant is the voice,
and this device is everything else – its update, where it thinks, its screen.

## How it works

It speaks ESPHome's native API (plaintext, or encrypted with Noise as ESPHome's own devices – both as Linux Voice Assistant does) with
the messages of [aioesphomeapi](https://github.com/esphome/aioesphomeapi), and
announces itself on the network with mDNS, as an ESPHome device does. On the
OpenVoiceOS side it only hears and sends bus messages
([docs/bus.yaml](https://github.com/emkay-voice/ovos-PHAL-plugin-esphome/blob/main/docs/bus.yaml)),
under both their Mycroft-era and their `ovos.*` names.

## Languages

English, Danish, German, Swedish, Norwegian, Dutch, French, Spanish, Italian,
Portuguese (Portugal and Brazil), Catalan, Galician and Basque –
`tools/names.py` writes them.

## Category
**Home**

## Tags
#homeassistant #esphome #smarthome #phal

## Questions and ideas

Ask, share an idea or show what you made in [Emkay's discussions](https://github.com/orgs/emkay-voice/discussions) – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-PHAL-plugin-esphome/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.

The icon is ESPHome's logo, from [Home Assistant's brands](https://github.com/home-assistant/brands);
ESPHome is a project of the Open Home Foundation.
