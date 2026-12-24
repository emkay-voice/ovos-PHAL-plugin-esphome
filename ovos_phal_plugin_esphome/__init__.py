"""ovos-PHAL-plugin-esphome: OpenVoiceOS as an ESPHome device in Home Assistant.

Home Assistant finds the device by itself and adds it with ESPHome, which it
has built in – no integration to install. The device shows what OpenVoiceOS
hears and says and what it is doing, its volume, microphone and sleep, buttons
to listen, stop and restart, boxes to make it say or do something, and the
machine's temperature, memory and free space.

It runs as a PHAL plugin in any OpenVoiceOS, or on its own –
``python -m ovos_phal_plugin_esphome`` – with or without OpenVoiceOS (a device
whose voice is something else, such as Linux Voice Assistant). See the README.
"""
from __future__ import annotations

# Nothing is imported until it is used: ovos-stt-plugin-esphome (in the listener,
# often without aioesphomeapi) loads this package too.
_WHERE = {
    "ESPHomePlugin": "plugin", "build": "device", "serve": "device", "PORT": "server", "Device": "server",
    **{n: "entities" for n in ("CONFIG", "DIAGNOSTIC", "BinarySensor", "Button", "Entity", "Light", "Number",
                               "Select", "Sensor", "Switch", "Text", "TextSensor", "Update")},
}
__all__ = sorted(_WHERE)


def __getattr__(name):
    if name in _WHERE:
        import importlib
        return getattr(importlib.import_module(f".{_WHERE[name]}", __name__), name)
    raise AttributeError(name)
