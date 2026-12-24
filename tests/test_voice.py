"""The device as an Assist satellite – with aioesphomeapi's client playing Home
Assistant's ESPHome integration and its pipeline."""
import asyncio
import base64

from aioesphomeapi import APIClient, VoiceAssistantEventType as E
from aioesphomeapi.model import VoiceAssistantFeature

from ovos_phal_plugin_esphome.device import add_ovos, build
from tests.test_ovos import Bus


def test_a_satellite():
    bus = Bus()
    device = build({"system": False})
    add_ovos(device, bus, {"voice": True})
    played, heard_audio, finished = [], [], []
    ovos = device.voice

    def play(url, done):
        played.append(url)
        done(True)
    ovos.on_play = play
    pcm = bytes(range(256)) * 40

    async def main():
        await device.start(port=16056, host="127.0.0.1", announce=False)
        ha = APIClient("127.0.0.1", 16056, None)
        await ha.connect(login=True)
        info = await ha.device_info()
        assert info.voice_assistant_feature_flags & VoiceAssistantFeature.VOICE_ASSISTANT
        assert info.voice_assistant_feature_flags & VoiceAssistantFeature.API_AUDIO
        ended = asyncio.Event()

        async def start(conversation_id, flags, settings, wake_word):
            assert wake_word == "hey mycroft"
            return 0

        async def audio(data, data2=None):
            heard_audio.append(data)

        async def stop(abort):
            assert not abort
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_RUN_START, None)
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_STT_END, {"text": "turn on the light"})
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_INTENT_END, {"conversation_id": "c1",
                                                                         "continue_conversation": "1"})
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_TTS_START, {"text": "Which light?"})
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_TTS_END, {"url": "http://ha:8123/api/tts_proxy/a.mp3"})
            ha.send_voice_assistant_event(E.VOICE_ASSISTANT_RUN_END, None)
            ended.set()

        async def announced(msg):
            finished.append(msg.success)

        ha.subscribe_voice_assistant(handle_start=start, handle_stop=stop, handle_audio=audio,
                                     handle_announcement_finished=announced)
        await asyncio.sleep(0.2)
        bus.hear("recognizer_loop:wakeword", {"utterance": "hey mycroft"})
        bus.hear("ovos.esphome.voice.utterance", {"audio": base64.b64encode(pcm).decode(), "lang": "en-us"})
        await asyncio.wait_for(ended.wait(), 5)
        await asyncio.sleep(0.3)
        await ha.send_voice_assistant_announcement_await_response("http://ha/a.mp3", 5, text="Dinner!")
        await asyncio.sleep(0.2)
        await ha.disconnect()
        await device.stop()

    asyncio.run(main())
    assert b"".join(heard_audio).startswith(pcm)
    sent = {}
    for name, data in bus.sent:
        sent.setdefault(name, []).append(data)
    assert {"ok": True, "text": "turn on the light"} in sent["ovos.esphome.voice.heard"]
    assert played == ["http://ha:8123/api/tts_proxy/a.mp3", "http://ha/a.mp3"]
    assert "mycroft.mic.listen" in sent          # Home Assistant asked back
    assert finished == [True]
    assert ovos.conversation_id == "c1"


def test_no_home_assistant_no_voice():
    bus = Bus()
    device = build({"system": False})
    add_ovos(device, bus, {"voice": True})
    bus.hear("ovos.esphome.voice.utterance", {"audio": base64.b64encode(b"xx").decode()})
    assert any(n == "ovos.esphome.voice.heard" and not d["ok"] for n, d in bus.sent)


def test_without_voice_no_flags():
    device = build({"system": False})
    assert device.device_info().voice_assistant_feature_flags == 0


def test_the_listeners_ear():
    from ovos_phal_plugin_esphome.stt import ESPHomeSTT
    from tests.test_ovos import Msg

    class Audio:
        def get_raw_data(self, convert_rate=None, convert_width=None):
            assert (convert_rate, convert_width) == (16000, 2)
            return b"\x01\x02"

    class FakeBus:
        asked = []

        def wait_for_response(self, message, reply_type, timeout=3):
            self.asked.append((message.msg_type, reply_type, message.data["audio"]))
            return Msg(reply_type, {"ok": True, "text": "hello"})

    for keep, text in ((False, ""), (True, "hello")):
        stt = ESPHomeSTT({"keep_text": keep})
        stt._bus = FakeBus()
        assert stt.execute(Audio(), "en-us") == text
    assert FakeBus.asked[0] == ("ovos.esphome.voice.utterance", "ovos.esphome.voice.heard", "AQI=")


def test_the_ear_needs_no_esphome_library():
    import subprocess
    import sys
    code = ("import sys; sys.modules['aioesphomeapi'] = None; "
            "import ovos_phal_plugin_esphome.stt as s; print(s.ESPHomeSTT.__name__)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "ESPHomeSTT", out.stderr
