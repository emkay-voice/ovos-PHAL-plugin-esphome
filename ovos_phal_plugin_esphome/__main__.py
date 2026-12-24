"""On its own: python -m ovos_phal_plugin_esphome [--extras FILE] [--no-bus] …

The same device as the PHAL plugin, for a machine where OpenVoiceOS doesn't run
it – or doesn't run at all (OpenVoiceOS' entities come only when its bus answers).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import threading

from .device import add_ovos, build
from .server import PORT


def when_bus(then):
    """OpenVoiceOS' bus, whenever it answers – it may start after this, or not at all."""
    try:
        from ovos_bus_client import MessageBusClient
    except ImportError:
        return

    def wait():
        bus = MessageBusClient()
        bus.run_in_thread()
        bus.connected_event.wait()
        then(bus)
    threading.Thread(target=wait, name="esphome-bus", daemon=True).start()


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m ovos_phal_plugin_esphome", description=__doc__.splitlines()[0])
    p.add_argument("--name")
    p.add_argument("--friendly-name")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--lang", default="")
    p.add_argument("--model")
    p.add_argument("--manufacturer")
    p.add_argument("--project")
    p.add_argument("--version")
    p.add_argument("--extras", action="append", default=[], help="a Python file with entities(device, config)")
    p.add_argument("--config", help="a JSON file with the same keys as the plugin's config")
    p.add_argument("--no-bus", action="store_true", help="without OpenVoiceOS, even if it runs")
    p.add_argument("--no-system-buttons", action="store_true")
    p.add_argument("--voice", action="store_true",
                   help="an Assist satellite: Home Assistant hears, thinks and answers (needs the bus)")
    p.add_argument("--encryption-key-file", help="ESPHome's encryption, with the key in this file (made if missing)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = json.load(open(a.config, encoding="utf-8")) if a.config else {}
    for key in ("name", "friendly_name", "model", "manufacturer", "project", "version"):
        if getattr(a, key):
            config[key] = getattr(a, key)
    config["extras"] = list(config.get("extras") or []) + a.extras
    if a.encryption_key_file:
        config["encryption_key_file"] = a.encryption_key_file
    if a.no_system_buttons:
        config["system_buttons"] = False
    if a.voice:
        config["voice"] = True
    lang = a.lang
    if not lang:
        try:
            from ovos_config import Configuration
            lang = Configuration().get("lang", "en-us")
        except Exception:  # noqa: BLE001
            lang = "en-us"
    device = build(config, lang=lang)

    async def run():
        await device.start(port=a.port)
        if not a.no_bus:
            when_bus(lambda bus: add_ovos(device, bus, config))
        await device.run()
    asyncio.run(run())


if __name__ == "__main__":
    main()
