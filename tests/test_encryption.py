"""ESPHome's encryption, with Home Assistant's own client."""
import asyncio

import pytest
from aioesphomeapi import APIClient
from aioesphomeapi.core import InvalidEncryptionKeyAPIError, RequiresEncryptionAPIError

from ovos_phal_plugin_esphome import Button, Device
from ovos_phal_plugin_esphome.device import encryption_key
from ovos_phal_plugin_esphome.server import decode_key, new_key


def run(device, port, key):
    async def main():
        await device.start(port=port, host="127.0.0.1", announce=False)
        client = APIClient("127.0.0.1", port, None, noise_psk=key)
        try:
            await client.connect(login=True)
            info = await client.device_info()
            entities, _ = await client.list_entities_services()
            await client.disconnect()
            return info, entities
        finally:
            await device.stop()
    return asyncio.run(main())


def test_with_the_key():
    key = new_key()
    device = Device("secret-ovos", "Secret", [Button("listen", "Listen", press=print)], encryption_key=key)
    info, entities = run(device, 16056, key)
    assert info.name == "secret-ovos" and info.api_encryption_supported
    assert [e.object_id for e in entities] == ["listen"]


def test_without_or_with_another_key():
    key = new_key()
    with pytest.raises(RequiresEncryptionAPIError):
        run(Device("s", "S", [], encryption_key=key), 16057, None)
    with pytest.raises(InvalidEncryptionKeyAPIError):
        run(Device("s", "S", [], encryption_key=key), 16058, new_key())


def test_key_file_made_once(tmp_path):
    f = tmp_path / "esphome.key"
    first = encryption_key({"encryption_key_file": str(f)})
    assert len(decode_key(first)) == 32 and encryption_key({"encryption_key_file": str(f)}) == first
    assert oct(f.stat().st_mode & 0o777) == "0o600"


def test_told_who_was_turned_away():
    key, refused = new_key(), []
    device = Device("s", "S", [], encryption_key=key)
    device.on_refused = refused.append
    with pytest.raises(RequiresEncryptionAPIError):
        run(device, 16059, None)
    with pytest.raises(InvalidEncryptionKeyAPIError):
        run(device, 16060, new_key())
    run(device, 16061, key)
    assert refused == ["no key", "another key"]
