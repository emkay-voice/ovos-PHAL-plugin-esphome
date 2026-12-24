"""The other way: Home Assistant's states and actions for OpenVoiceOS – with
aioesphomeapi's client playing Home Assistant, as its ESPHome integration does."""
import asyncio
import json

from aioesphomeapi import APIClient

from ovos_phal_plugin_esphome.device import add_ovos, build
from tests.test_ovos import Bus


def test_states_and_actions_both_ways():
    bus = Bus()
    device = build({"system": False, "watch": ["person.anna"]})
    add_ovos(device, bus, {"watch": ["person.anna"]})
    asked, calls = [], []

    async def main():
        await device.start(port=16055, host="127.0.0.1", announce=False)
        ha = APIClient("127.0.0.1", 16055, None)
        await ha.connect(login=True)

        def on_call(call):
            calls.append(call)
            if call.call_id:
                ha.send_homeassistant_action_response(call.call_id, True, "", json.dumps({"temp": 3}).encode())

        ha.subscribe_home_assistant_states_and_services(
            on_state=lambda s: None, on_service_call=on_call,
            on_state_sub=lambda entity_id, attribute: asked.append(entity_id))
        await asyncio.sleep(0.3)
        # a skill wants another one
        bus.hear("ovos.esphome.ha.watch", {"entity_id": "sun.sun"})
        await asyncio.sleep(0.2)
        ha.send_home_assistant_state("person.anna", None, "home")
        await asyncio.sleep(0.2)
        bus.hear("ovos.esphome.ha.get", {"entity_id": "person.anna"})
        bus.hear("ovos.esphome.ha.action", {"action": "light.turn_on", "data": {"entity_id": "light.kitchen",
                                                                                 "brightness": 120}})
        bus.hear("ovos.esphome.ha.action", {"action": "weather.get_forecasts", "response": True,
                                            "data": {"entity_id": "weather.home"}})
        await asyncio.sleep(0.3)
        await ha.disconnect()
        await device.stop()

    asyncio.run(main())
    assert asked == ["person.anna", "sun.sun"]
    sent = {}
    for name, data in bus.sent:
        sent.setdefault(name, []).append(data)
    assert {"entity_id": "person.anna", "attribute": "", "state": "home"} in sent["ovos.esphome.ha.state"]
    assert sent["ovos.esphome.ha.get.response"] == [{"state": "home", "known": True}]
    assert calls[0].service == "light.turn_on" and calls[0].data == {"entity_id": "light.kitchen"}
    assert calls[0].data_template == {"brightness": "120"}
    replies = sent["ovos.esphome.ha.action.response"]
    assert {"ok": True} in replies and {"ok": True, "response": {"temp": 3}, "error": ""} in replies
    assert {"connected": True, "actions": True} in sent["ovos.esphome.ha.link"]


def test_no_actions_without_home_assistant():
    bus = Bus()
    device = build({"system": False})
    add_ovos(device, bus, {})
    bus.hear("ovos.esphome.ha.action", {"action": "light.turn_on"})
    bus.hear("ovos.esphome.ha.action", {"action": "nonsense"})
    errors = [d for n, d in bus.sent if n == "ovos.esphome.ha.action.response"]
    assert len(errors) == 2 and not any(e["ok"] for e in errors)


def test_a_link_for_the_assist_pipeline():
    bus = Bus()
    device = build({"system": False})
    add_ovos(device, bus, {})
    calls = []

    async def main():
        await device.start(port=16059, host="127.0.0.1", announce=False)
        ha = APIClient("127.0.0.1", 16059, None)
        await ha.connect(login=True)

        def on_call(call):
            calls.append(call)
            ha.send_homeassistant_action_response(call.call_id, True, "", json.dumps({
                "response": {"speech": {"plain": {"speech": "Which light?"}}, "response_type": "question"},
                "conversation_id": "c9", "continue_conversation": True}).encode())

        ha.subscribe_home_assistant_states_and_services(on_state=lambda s: None, on_service_call=on_call,
                                                        on_state_sub=lambda e, a: None)
        await asyncio.sleep(0.3)
        bus.hear("ovos.assist.ping")
        bus.hear("ovos.assist.process", {"utterance": "turn on the light", "lang": "da-dk", "conversation_id": "c8"})
        await asyncio.sleep(0.3)
        await ha.disconnect()
        await device.stop()

    asyncio.run(main())
    assert calls[0].service == "conversation.process"
    assert calls[0].data == {"text": "turn on the light", "language": "da", "conversation_id": "c8"}
    available = [d for n, d in bus.sent if n == "ovos.assist.available"]
    assert {"available": True} in available
    answer = [d for n, d in bus.sent if n == "ovos.assist.process.response"][0]
    assert answer["speech"] == "Which light?" and answer["continue"] and answer["conversation_id"] == "c9"
