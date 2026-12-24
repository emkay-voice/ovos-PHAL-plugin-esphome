"""The device as an Assist satellite: Home Assistant hears, thinks and answers.

The device sends what was said – 16 kHz, 16 bit, mono – and Home Assistant runs
the pipeline chosen for it there (its speech-to-text, its agent, its voice), tells
how it goes, and gives the answer as an address to play. Home Assistant can also
make the device speak by itself (an announcement), and start a conversation.

    voice = Voice(device)
    voice.on_event = lambda name, data: ...    # "stt-end" {text}, "intent-end" {continue}, "error" …
    voice.on_play = lambda url, done: ...      # play it, then call done(ok)
    voice.run(pcm, wake_word="hey mycroft")    # from any thread; False when no Home Assistant listens

Only the protocol is here: who hears (a microphone, OpenVoiceOS' listener) and
who plays is the caller's.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Optional

from aioesphomeapi import api_pb2 as pb

LOG = logging.getLogger(__name__)

# ESPHome's VoiceAssistantFeature
VOICE_ASSISTANT, SPEAKER, API_AUDIO, TIMERS, ANNOUNCE, START_CONVERSATION = 1, 2, 4, 8, 16, 32
FEATURES = VOICE_ASSISTANT | API_AUDIO | ANNOUNCE | START_CONVERSATION
CHUNK = 1024 * 2        # bytes per message: 64 ms
RATE = 16000

EVENTS = {
    0: "error", 1: "run-start", 2: "run-end", 3: "stt-start", 4: "stt-end", 5: "intent-start",
    6: "intent-end", 7: "tts-start", 8: "tts-end", 9: "wake-word-start", 10: "wake-word-end",
    11: "stt-vad-start", 12: "stt-vad-end", 13: "wake-word-rejected", 98: "tts-stream-start",
    99: "tts-stream-end", 100: "intent-progress",
}


class Voice:
    def __init__(self, device):
        self.device = device
        self.on_event: Optional[Callable[[str, dict], None]] = None
        self.on_play: Optional[Callable[[str, Callable[[bool], None]], None]] = None
        self.conversation_id = ""
        self.busy = False
        self._started: Optional[asyncio.Future] = None
        self._continue = False

    # ---- what Home Assistant asks of the device (server.Connection calls these)
    @property
    def listening(self) -> bool:
        return any(c.voice for c in self.device.connections)

    def configuration(self):
        # the wake word is the device's own
        return pb.VoiceAssistantConfigurationResponse(available_wake_words=[], active_wake_words=[],
                                                      max_active_wake_words=0)

    def response(self, msg) -> None:
        if self._started is not None and not self._started.done():
            self._started.set_result(not msg.error)

    def event(self, msg) -> None:
        name = EVENTS.get(msg.event_type, str(msg.event_type))
        data = {d.name: d.value for d in msg.data}
        if name == "stt-end":
            data["text"] = data.get("text", "")
        elif name == "intent-end":
            self.conversation_id = data.get("conversation_id") or self.conversation_id
            self._continue = data.get("continue_conversation") == "1"
            data["continue"] = self._continue
        elif name == "tts-end":
            url = data.get("url") or ""
            if url:
                again = self._continue
                self._tell("tts-play", {"url": url})
                self._play(url, lambda ok: self._tell("tts-played", {"ok": ok, "continue": again}))
        elif name in ("run-end", "error"):
            self.busy = False
        self._tell(name, data)

    def announce(self, conn, msg) -> None:
        """Home Assistant says something by itself – and may want an answer."""
        urls = [u for u in (msg.preannounce_media_id, msg.media_id) if u]
        start = bool(getattr(msg, "start_conversation", False))
        self._tell("announce", {"text": msg.text, "start_conversation": start})

        def next_one(ok=True):
            if urls and ok:
                self._play(urls.pop(0), next_one)
                return
            self.device._soon(conn.send, [pb.VoiceAssistantAnnounceFinished(success=ok)])
            self._tell("announced", {"ok": ok, "continue": start})
        next_one()

    # ---- what the device does
    def run(self, pcm: bytes, wake_word: str = "", conversation_id: Optional[str] = None) -> bool:
        """What was said, to Home Assistant's pipeline. From any thread."""
        conn = next((c for c in self.device.connections if c.voice), None)
        loop = self.device.loop
        if conn is None or loop is None or self.busy:
            return False
        self.busy = True
        if conversation_id is not None:
            self.conversation_id = conversation_id
        asyncio.run_coroutine_threadsafe(self._run(conn, pcm, wake_word), loop)
        return True

    async def _run(self, conn, pcm: bytes, wake_word: str) -> None:
        self._continue = False
        self._started = self.device.loop.create_future()
        conn.send([pb.VoiceAssistantRequest(
            start=True, conversation_id=self.conversation_id, flags=0, wake_word_phrase=wake_word,
            audio_settings=pb.VoiceAssistantAudioSettings(noise_suppression_level=0, auto_gain=0,
                                                          volume_multiplier=1.0))])
        try:
            ok = await asyncio.wait_for(self._started, 10)
        except asyncio.TimeoutError:
            ok = False
        if not ok:
            self.busy = False
            self._tell("error", {"code": "not-started", "message": "Home Assistant did not start a pipeline"})
            return
        for i in range(0, len(pcm), CHUNK):
            conn.send([pb.VoiceAssistantAudio(data=pcm[i:i + CHUNK])])
            await asyncio.sleep(0)
        # a little silence, so Home Assistant's own ear hears the end too
        for _ in range(8):
            conn.send([pb.VoiceAssistantAudio(data=bytes(CHUNK))])
        conn.send([pb.VoiceAssistantAudio(end=True)])

    def stop(self) -> None:
        conn = next((c for c in self.device.connections if c.voice), None)
        if conn is not None:
            self.device._soon(conn.send, [pb.VoiceAssistantRequest(start=False)])
        self.busy = False

    def _play(self, url: str, done: Callable[[bool], None]) -> None:
        if self.on_play is None:
            done(False)
            return
        try:
            self.on_play(url, done)
        except Exception:  # noqa: BLE001
            LOG.exception("play %s", url)
            done(False)

    def _tell(self, name: str, data: dict) -> None:
        if self.on_event:
            try:
                self.on_event(name, data)
            except Exception:  # noqa: BLE001
                LOG.exception("voice event %s", name)
