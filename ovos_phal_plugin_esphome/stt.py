"""Home Assistant's ear for OpenVoiceOS' listener: ``ovos-stt-plugin-esphome``.

OpenVoiceOS still hears the wake word and records what is said; this sends it to
Home Assistant through the ESPHome device (``"voice": true`` in its config), and
Home Assistant's pipeline does the rest: its speech-to-text, its agent, its
voice. The device plays the answer.

    "stt": {"module": "ovos-stt-plugin-esphome",
            "ovos-stt-plugin-esphome": {"keep_text": false, "timeout": 20}}

What Home Assistant heard is given back to the listener only with ``keep_text``
– then OpenVoiceOS' own skills get it too, after Home Assistant has answered.
Without it the listener gets nothing, which is right when Home Assistant does
the thinking.
"""
from __future__ import annotations

import base64

try:
    from ovos_plugin_manager.templates.stt import STT
except ImportError:  # pragma: no cover - only in OpenVoiceOS' listener
    STT = object


class ESPHomeSTT(STT):
    def __init__(self, config=None):
        if STT is not object:
            super().__init__(config)
        self.config = config or getattr(self, "config", {}) or {}
        self._bus = None

    @property
    def bus(self):
        if self._bus is None:
            from ovos_bus_client import MessageBusClient
            self._bus = MessageBusClient()
            self._bus.run_in_thread()
            self._bus.connected_event.wait(10)
        return self._bus

    def execute(self, audio, language=None):
        from ovos_bus_client.message import Message
        pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
        ask = Message("ovos.esphome.voice.utterance",
                      {"audio": base64.b64encode(pcm).decode(), "lang": language or getattr(self, "lang", "")},
                      {"source": "listener", "destination": "esphome"})
        reply = self.bus.wait_for_response(ask, "ovos.esphome.voice.heard",
                                           timeout=float(self.config.get("timeout", 20)))
        if not reply or not reply.data.get("ok"):
            return ""
        return reply.data.get("text", "") if self.config.get("keep_text") else ""

    @property
    def available_languages(self) -> set:
        return set()        # whatever Home Assistant's pipeline speaks
