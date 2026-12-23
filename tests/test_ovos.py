"""OpenVoiceOS' entities, with a bus that only remembers."""
from ovos_phal_plugin_esphome.ovos import Ovos


class Msg:
    def __init__(self, msg_type, data=None):
        self.msg_type, self.data = msg_type, data or {}


class Bus:
    def __init__(self):
        self.handlers, self.sent = {}, []

    def on(self, name, fn):
        self.handlers.setdefault(name, []).append(fn)

    def emit(self, message):
        self.sent.append((message.msg_type, message.data))

    def wait_for_response(self, message, timeout=3):
        return {"mycroft.volume.get": Msg("r", {"percent": 0.4}),
                "mycroft.mic.get_status": Msg("r", {"muted": False})}.get(message.msg_type)

    def hear(self, name, data=None):
        for fn in self.handlers.get(name, []):
            fn(Msg(name, data))


def make():
    bus, told = Bus(), []
    o = Ovos(bus, told.append)
    made = {e.object_id: e for e in o.entities()}
    o.start()
    return bus, o, made


def test_follows_what_it_hears_and_says():
    bus, o, e = make()
    bus.hear("recognizer_loop:wakeword")
    assert o.state == "listening"
    bus.hear("ovos.utterance.handle", {"utterances": ["hvad er klokken"]})
    assert o.heard == "hvad er klokken" and o.state == "thinking"
    # the same message under its old name, at once: a copy
    bus.hear("recognizer_loop:utterance", {"utterances": ["hvad er klokken"]})
    bus.hear("speak", {"utterance": "Den er ti"})
    bus.hear("recognizer_loop:audio_output_start")
    assert o.said == "Den er ti" and o.state == "speaking"
    bus.hear("recognizer_loop:audio_output_end")
    assert e["state"].state().state == "state.idle"


def test_sleep_and_microphone():
    bus, o, e = make()
    bus.hear("recognizer_loop:sleep")
    assert o.sleeping and o.state == "sleeping"
    bus.hear("mycroft.awoken")
    assert not o.sleeping and o.state == "idle"
    bus.hear("mycroft.mic.mute")
    assert e["microphone_off"].state().state is True


def test_home_assistant_commands_go_on_the_bus():
    from aioesphomeapi import api_pb2 as pb
    bus, o, e = make()
    e["say"].command(pb.TextCommandRequest(key=e["say"].key, state="Hej"))
    e["ask"].command(pb.TextCommandRequest(key=e["ask"].key, state="tænd lyset"))
    e["volume"].command(pb.NumberCommandRequest(key=e["volume"].key, state=30))
    e["listen"].command(pb.ButtonCommandRequest(key=e["listen"].key))
    e["microphone_off"].command(pb.SwitchCommandRequest(key=e["microphone_off"].key, state=True))
    e["restart_ovos"].command(pb.ButtonCommandRequest(key=e["restart_ovos"].key))
    sent = [s[0] for s in bus.sent]
    assert sent == ["speak", "recognizer_loop:utterance", "mycroft.volume.set", "mycroft.mic.listen",
                    "mycroft.mic.mute", "system.ovos.service.restart"]
    assert bus.sent[2][1]["percent"] == 0.3
