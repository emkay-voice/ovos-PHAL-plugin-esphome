"""The PHAL plugin: this OpenVoiceOS in Home Assistant, as an ESPHome device."""
from __future__ import annotations

import asyncio

from .device import build, serve
from .server import PORT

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
