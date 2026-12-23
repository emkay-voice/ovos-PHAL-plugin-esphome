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

import asyncio

from .device import build, serve
from .entities import (CONFIG, DIAGNOSTIC, BinarySensor, Button, Entity, Light, Number, Select,  # noqa: F401
                       Sensor, Switch, Text, TextSensor, Update)
from .server import PORT, Device  # noqa: F401


try:
    from ovos_plugin_manager.phal import PHALPlugin
except ImportError:              # on its own, without OpenVoiceOS' plugin manager
    PHALPlugin = None


class ESPHomePlugin(PHALPlugin or object):
    """The PHAL plugin: this OpenVoiceOS in Home Assistant, as an ESPHome device."""

    def __init__(self, bus=None, config=None):
        super().__init__(bus=bus, name="ovos-PHAL-plugin-esphome", config=config)
        lang = "en-us"
        try:
            from ovos_config import Configuration
            lang = Configuration().get("lang", "en-us")
        except Exception:  # noqa: BLE001 - English names, then
            pass
        self.device = build(dict(self.config or {}), bus=self.bus, lang=lang)
        self.loop = serve(self.device, int((self.config or {}).get("port", PORT)))

    def shutdown(self):
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.device.stop(), self.loop)
        super().shutdown()
