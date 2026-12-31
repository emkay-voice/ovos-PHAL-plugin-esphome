"""Putting a device together: the machine's sensors, OpenVoiceOS' entities when
there is a bus, and the extras of whoever runs it – then serving it."""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import socket
import threading
from importlib import metadata
from pathlib import Path

from . import system
from .server import PORT, Device

LOG = logging.getLogger(__name__)


def plain_name(text: str) -> str:
    """A name ESPHome accepts: lower case letters, digits and dashes."""
    return re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")[:31] or "ovos"


def load_extras(path: str):
    """A Python file with ``entities(device, config) -> list`` – a device's own things
    (an update, a screen, where it thinks …)."""
    spec = importlib.util.spec_from_file_location(f"esphome_extras_{Path(path).stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def encryption_key(config: dict):
    """The key from the config, or from its file – made there the first time if it isn't yet."""
    if config.get("encryption_key"):
        return config["encryption_key"]
    path = config.get("encryption_key_file")
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.exists():
        from .server import new_key
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(new_key() + "\n")
        LOG.info("a new encryption key in %s – Home Assistant asks for it when the device is added", p)
    return p.read_text().strip()


def ovos_version() -> str:
    for pkg in ("ovos-core", "ovos-utils"):
        try:
            return metadata.version(pkg)
        except metadata.PackageNotFoundError:
            continue
    return ""


def build(config: dict, bus=None, lang: str = "en-us") -> Device:
    """The device, as the config says:

        name, friendly_name   how Home Assistant knows it (the host name, "OpenVoiceOS <host>")
        port                  6054
        model, manufacturer, project, version
        system                the machine's sensors (true)
        system_buttons        restart OpenVoiceOS, restart, shut down – over the bus (true)
        data_path             where free space is measured ("/")
        mac                   the MAC Home Assistant knows it by (one of its own, from the machine's id)
        encryption_key        ESPHome's encryption: 32 bytes, base64 – or encryption_key_file, made if missing
        extras                Python files with entities(device, config)
        watch                 Home Assistant entities whose states go on the bus from the start
        assist_link           a link for ovos-assist-pipeline-plugin, Home Assistant's Assist through actions (true)
        voice                 an Assist satellite: Home Assistant hears, thinks and answers (false) –
                              with ovos-stt-plugin-esphome as the listener's speech-to-text
        sendspin_control_socket   sendspin-cli's control socket: Home Assistant hands its pairing
                              token to Music Assistant, which pairs the player by itself (needs encryption)
    """
    host = socket.gethostname().split(".")[0]
    device = Device(plain_name(config.get("name") or host), config.get("friendly_name") or f"OpenVoiceOS {host}",
                    lang=lang, model=config.get("model", "OpenVoiceOS"),
                    manufacturer=config.get("manufacturer", "OpenVoiceOS"),
                    project=config.get("project", "OpenVoiceOS.ovos"),
                    version=config.get("version") or ovos_version(),
                    suggested_area=config.get("area", ""), mac=config.get("mac"),
                    encryption_key=encryption_key(config), sendspin=sendspin_player(config))
    made = []
    if config.get("system", True):
        made += system.entities(config.get("data_path", "/"))
    for path in config.get("extras") or []:
        try:
            made += list(load_extras(path).entities(device, config))
        except Exception:  # noqa: BLE001 - the rest of the device still comes
            LOG.exception("extras %s", path)
    device.set_entities(made)
    if bus is not None:
        add_ovos(device, bus, config)
    return device


def sendspin_player(config: dict):
    path = config.get("sendspin_control_socket")
    if not path:
        return None
    from .sendspin import SendspinPlayer
    return SendspinPlayer(path)


def add_ovos(device: Device, bus, config: dict) -> None:
    """OpenVoiceOS' entities, next to what the device has (Home Assistant asks again)."""
    from .ovos import Ovos
    if config.get("voice"):
        from .voice import Voice
        device.voice = Voice(device)
    ovos = Ovos(bus, device.changed, device.name_of, config.get("system_buttons", True), device=device,
                watch=config.get("watch") or [], assist_link=config.get("assist_link", True),
                voice=device.voice)
    device.set_entities(ovos.entities() + device.entities)
    ovos.start()


def serve(device: Device, port: int = PORT) -> asyncio.AbstractEventLoop:
    """Serve the device in a thread of its own (a PHAL plugin must not block)."""
    loop = asyncio.new_event_loop()
    started = threading.Event()

    def run():
        asyncio.set_event_loop(loop)

        async def main():
            await device.start(port=port)
            started.set()
            await device.run()
        try:
            loop.run_until_complete(main())
        except Exception:  # noqa: BLE001
            LOG.exception("the ESPHome device stopped")
            started.set()
    threading.Thread(target=run, name="esphome-device", daemon=True).start()
    started.wait(10)
    return loop
