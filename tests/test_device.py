"""The device as Home Assistant meets it: with aioesphomeapi's own client, the one
Home Assistant's ESPHome integration uses."""
import asyncio

import pytest
from aioesphomeapi import APIClient, UpdateCommand

from ovos_phal_plugin_esphome import Button, Device, Light, Number, Sensor, Switch, Text, TextSensor, Update
from ovos_phal_plugin_esphome.server import frame, names_for, varint


def test_varint():
    assert varint(0) == b"\x00"
    assert varint(300) == b"\xac\x02"


def test_names_every_language_has_every_key():
    en = names_for("en-us")
    for code in ("da-dk", "de-de", "sv-se", "eu-es", "pt-br"):
        assert set(names_for(code)) == set(en)
    assert names_for("da-dk")["volume"] == "Lydstyrke"
    assert names_for("da")["volume"] == "Lydstyrke"


def test_same_object_id_twice_is_refused():
    with pytest.raises(ValueError):
        Device("x", "X", [Button("a", "A", press=print), Button("a", "B", press=print)])


async def _talk(device, port, work):
    await device.start(port=port, host="127.0.0.1", announce=False)
    client = APIClient("127.0.0.1", port, None)
    await client.connect(login=True)
    try:
        return await work(client)
    finally:
        await client.disconnect()
        await device.stop()


def test_home_assistant_sees_and_uses_it():
    seen = {"pressed": 0, "switch": False, "volume": 0, "said": "", "light": None, "install": 0}
    device = Device("test-ovos", "Test", [
        Button("listen", "listen", press=lambda: seen.__setitem__("pressed", seen["pressed"] + 1)),
        Switch("microphone_off", "microphone_off", get=lambda: seen["switch"], set=lambda on: seen.__setitem__("switch", on)),
        Number("volume", "volume", get=lambda: seen["volume"], set=lambda v: seen.__setitem__("volume", v)),
        Sensor("temperature", "temperature", get=lambda: 42.5, unit="°C"),
        TextSensor("heard", "heard", get=lambda: None),
        Text("say", "say", set=lambda t: seen.__setitem__("said", t)),
        Light("screen", "Screen", get=lambda: (True, 0.5), set=lambda on, b: seen.__setitem__("light", (on, b))),
        Update("firmware", "Emkay", get=lambda: {"current": "1", "latest": "2"},
               install=lambda: seen.__setitem__("install", 1)),
    ], lang="da-dk")

    async def work(client):
        info = await client.device_info()
        assert info.name == "test-ovos" and info.friendly_name == "Test"
        entities, _ = await client.list_entities_services()
        by_id = {e.object_id: e for e in entities}
        assert by_id["volume"].name == "Lydstyrke"
        assert by_id["screen"].name == "Screen"           # not a key: as it is
        states = {}
        client.subscribe_states(lambda s: states.__setitem__(s.key, s))
        await asyncio.sleep(0.3)
        assert states[by_id["temperature"].key].state == 42.5
        assert states[by_id["heard"].key].missing_state
        assert states[by_id["firmware"].key].latest_version == "2"
        client.button_command(by_id["listen"].key)
        client.switch_command(by_id["microphone_off"].key, True)
        client.number_command(by_id["volume"].key, 150)
        client.text_command(by_id["say"].key, "  hello  ")
        client.light_command(by_id["screen"].key, state=False)
        client.update_command(by_id["firmware"].key, UpdateCommand.INSTALL)
        await asyncio.sleep(0.3)
        assert states[by_id["microphone_off"].key].state is True

    asyncio.run(_talk(device, 16054, work))
    assert seen == {"pressed": 1, "switch": True, "volume": 100, "said": "hello", "light": (False, None), "install": 1}


def test_frame_is_esphome_plaintext():
    from aioesphomeapi import api_pb2 as pb
    f = frame(pb.PingResponse())
    assert f[0] == 0 and f[1] == 0


def test_ovos_comes_later_first_in_the_list():
    from ovos_phal_plugin_esphome.device import add_ovos, build
    from tests.test_ovos import Bus
    device = build({"system": True})
    before = [e.object_id for e in device.entities]
    add_ovos(device, Bus(), {})
    ids = [e.object_id for e in device.entities]
    assert ids[0] == "state" and ids[-len(before):] == before


def test_a_mac_of_its_own_or_the_one_given():
    from ovos_phal_plugin_esphome.device import build
    assert build({"name": "a"}).mac == build({"name": "a"}).mac
    assert build({"mac": "02:11:22:33:44:55"}).mac == "02:11:22:33:44:55"
