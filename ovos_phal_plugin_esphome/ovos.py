"""OpenVoiceOS in Home Assistant: what it hears and says, its microphone, volume
and sleep, and buttons to listen, stop and restart – all over the bus.

    Ovos(bus, device_changed, names).entities()

And Home Assistant for OpenVoiceOS – its states on the bus, its actions from
it (a skill needs no token of its own):

    ovos.esphome.ha.watch   {entity_id (or entity_ids), attribute?} – tell its state now and on each change
    ovos.esphome.ha.state   (sent) {entity_id, attribute, state}
    ovos.esphome.ha.get     {entity_id, attribute?} -> {state, known}
    ovos.esphome.ha.action  {action, data?, response?} -> {ok, error?, response?}
    ovos.esphome.ha.link    (sent, and answered when asked) {connected, actions}

With ``"voice": true`` it is an Assist satellite too: OpenVoiceOS' listener hears
the wake word and records, ovos-stt-plugin-esphome sends what was said here,
and Home Assistant's pipeline hears, thinks and answers; the answer is played
here.

    ovos.esphome.voice.utterance  {audio: base64 PCM 16 kHz 16 bit mono, lang} – to Home Assistant
    ovos.esphome.voice.heard      (sent) {ok, text, error?} – what Home Assistant heard
    ovos.esphome.voice.event      (sent) {event, data} – how the pipeline goes (stt-end, tts-start …)

And it is a link for ovos-assist-pipeline-plugin, so Home Assistant's Assist can
be a stage of OpenVoiceOS' pipeline, or its brain – through the action
conversation.process, so again no token:

    ovos.assist.ping / ovos.assist.available    {available} – Home Assistant takes actions from us
    ovos.assist.process     {utterance, lang, agent?, conversation_id?} -> {speech, conversation_id, continue}
    ovos.assist.recognize   -> {match: false}: recognising alone is no action (another link may know better)

Every value is kept here as the bus tells it, so Home Assistant is answered at
once; the volume and the microphone are asked for when it starts and after a
change. Messages are heard under both their Mycroft-era and their ``ovos.*``
names (OpenVoiceOS' specifications) and sent under the old one, which every
core understands.
"""
from __future__ import annotations

import threading
import time

from ovos_bus_client.message import Message

from .entities import CONFIG, Button, Number, Switch, Text, TextSensor

#: the ovos.* names of the messages heard here (ovos-spec-tools' MIGRATION_MAP)
NEW = {
    "recognizer_loop:utterance": "ovos.utterance.handle",
    "speak": "ovos.utterance.speak",
    "recognizer_loop:audio_output_start": "ovos.audio.output.started",
    "recognizer_loop:audio_output_end": "ovos.audio.output.ended",
    "recognizer_loop:record_begin": "ovos.listener.record.started",
    "recognizer_loop:record_end": "ovos.listener.record.ended",
    "recognizer_loop:sleep": "ovos.listener.sleep",
    "mycroft.awoken": "ovos.listener.awoken",
}
STATES = ("idle", "listening", "thinking", "speaking", "sleeping")


class Ovos:
    def __init__(self, bus, changed, names=lambda k: k, system_buttons=True, device=None, watch=(),
                 assist_link=True, voice=None):
        self.bus = bus
        self.voice = voice              # a voice.Voice: Home Assistant runs the voice
        self._wake_word = ""
        self._player = None
        self.assist_link = assist_link
        self.device = device
        for entity_id in watch:
            device and device.watch(entity_id)
        self.changed = changed          # changed(entity=None): tell Home Assistant now
        self.name = names
        self.system_buttons = system_buttons
        self.state = "idle"
        self.heard = None
        self.said = None
        self.muted = False
        self.volume = None
        self.sleeping = False
        self._seen = {}                 # (name, utterance) -> time: one message under two names
        self._made = []

    # ---- the bus
    def on(self, name, handler):
        def once(message):
            key = (id(handler), NEW.get(name, name), repr(sorted((message.data or {}).items()))[:200])
            now = time.monotonic()
            if now - self._seen.get(key, 0) < 2:
                return
            self._seen[key] = now
            handler(message)
        self.bus.on(name, once)
        if name in NEW:
            self.bus.on(NEW[name], once)

    def emit(self, name, data=None):
        self.bus.emit(Message(name, data or {}, {"source": "esphome", "destination": ["audio", "skills"]}))

    def start(self):
        self.on("recognizer_loop:wakeword", lambda m: self._set("listening"))
        self.on("recognizer_loop:record_begin", lambda m: self._set("listening"))
        self.on("recognizer_loop:record_end", lambda m: self._set("thinking"))
        self.on("recognizer_loop:utterance", self._heard)
        self.on("speak", self._said)
        self.on("recognizer_loop:audio_output_start", lambda m: self._set("speaking"))
        self.on("recognizer_loop:audio_output_end", lambda m: self._set("idle"))
        self.on("ovos.utterance.handled", lambda m: self.state == "thinking" and self._set("idle"))
        self.on("complete_intent_failure", lambda m: self.state == "thinking" and self._set("idle"))
        self.on("recognizer_loop:sleep", lambda m: self._sleep(True))
        self.on("mycroft.awoken", lambda m: self._sleep(False))
        self.on("recognizer_loop:wake_up", lambda m: self._sleep(False))
        self.on("mycroft.mic.mute", lambda m: self._mute(True))
        self.on("mycroft.mic.unmute", lambda m: self._mute(False))
        for name in ("mycroft.volume.set", "mycroft.volume.increase", "mycroft.volume.decrease",
                     "mycroft.volume.mute", "mycroft.volume.unmute", "mycroft.ready"):
            self.on(name, lambda m: self.ask_later())
        self.ask_later(0.5)
        if self.device is not None:
            d = self.device
            d.on_ha_state = lambda entity_id, attribute, state: self.emit(
                "ovos.esphome.ha.state", {"entity_id": entity_id, "attribute": attribute, "state": state})
            d.on_link = lambda connected, actions: self.emit(
                "ovos.esphome.ha.link", {"connected": connected, "actions": actions})
            self.bus.on("ovos.esphome.ha.watch", self._watch)
            self.bus.on("ovos.esphome.ha.get", self._get)
            self.bus.on("ovos.esphome.ha.action", self._action)
            self.bus.on("ovos.esphome.ha.link", lambda m: m.data.get("connected") is None and self._answer(
                m, {"connected": d.linked, "actions": d.can_act}))
            if self.assist_link:
                link_changed = d.on_link

                def on_link(connected, actions):
                    link_changed(connected, actions)
                    self.emit("ovos.assist.available", {"available": actions})
                d.on_link = on_link
                self.bus.on("ovos.assist.ping", lambda m: self.emit("ovos.assist.available", {"available": d.can_act}))
                self.bus.on("ovos.assist.process", self._process)
                self.bus.on("ovos.assist.recognize", lambda m: self._answer(m, {"match": False}))
        if self.voice is not None:
            self._voice_start()

    # ---- an Assist satellite: Home Assistant hears, thinks and answers
    def _voice_start(self):
        v = self.voice
        v.on_event = self._voice_event
        v.on_play = self._play
        self.on("recognizer_loop:wakeword", lambda m: setattr(self, "_wake_word",
                                                              str(m.data.get("utterance") or "")))
        self.bus.on("ovos.esphome.voice.utterance", self._voice_utterance)
        self.bus.on("mycroft.stop", lambda m: self._stop_playing())

    def _voice_utterance(self, message):
        import base64
        try:
            pcm = base64.b64decode(message.data.get("audio") or "")
        except ValueError:
            pcm = b""
        if not pcm or not self.voice.run(pcm, wake_word=self._wake_word):
            self.emit("ovos.esphome.voice.heard", {"ok": False, "text": "", "error":
                      "no Home Assistant runs this device's voice" if pcm else "no audio"})
            self._set("idle")
            return
        self._set("thinking")

    def _voice_event(self, name, data):
        self.emit("ovos.esphome.voice.event", {"event": name, "data": data})
        if name == "stt-end":
            self.heard = data.get("text", "")
            self.changed(self.e_heard)
            self.emit("ovos.esphome.voice.heard", {"ok": True, "text": self.heard})
        elif name == "tts-start" and data.get("text"):
            self.said = data["text"]
            self.changed(self.e_said)
        elif name == "announce" and data.get("text"):
            self.said = data["text"]
            self.changed(self.e_said)
        elif name == "error":
            self.emit("ovos.esphome.voice.heard", {"ok": False, "text": "", "error": data.get("message", "")})
            self.state != "speaking" and self._set("idle")
        elif name in ("tts-played", "announced"):
            if data.get("continue"):
                self.emit("mycroft.mic.listen")
        elif name == "run-end" and self.state == "thinking":
            self._set("idle")

    def _play(self, url, done):
        """Fetch the answer and play it as OpenVoiceOS plays sounds; done(ok) after."""
        def run():
            import os
            import tempfile
            import urllib.request
            ok = False
            path = None
            try:
                ext = os.path.splitext(url.split("?")[0])[1] or ".mp3"
                fd, path = tempfile.mkstemp(suffix=ext, prefix="esphome-")
                with os.fdopen(fd, "wb") as f, urllib.request.urlopen(url, timeout=15) as r:
                    f.write(r.read())
                from ovos_utils.sound import play_audio
                self.emit("recognizer_loop:audio_output_start")
                self._player = play_audio(path)
                ok = self._player is not None and self._player.wait() == 0
            except Exception:  # noqa: BLE001
                import logging
                logging.getLogger(__name__).exception("playing %s", url)
            finally:
                self._player = None
                self.emit("recognizer_loop:audio_output_end")
                if path:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass
                done(ok)
        threading.Thread(target=run, daemon=True).start()

    def _stop_playing(self):
        p = getattr(self, "_player", None)
        if p is not None:
            p.terminate()
        if self.voice.busy:
            self.voice.stop()

    # ---- a link for ovos-assist-pipeline-plugin
    def _process(self, message):
        data = message.data
        ask = {"text": str(data.get("utterance") or ""),
               "language": str(data.get("lang") or "en").split("-")[0]}
        if data.get("agent"):
            ask["agent_id"] = data["agent"]
        if data.get("conversation_id"):
            ask["conversation_id"] = data["conversation_id"]

        def reply(ok, resp, error):
            resp = resp if isinstance(resp, dict) else {}
            answer = resp.get("response") or {}
            speech = ((answer.get("speech") or {}).get("plain") or {}).get("speech", "")
            self._answer(message, {"speech": speech, "response_type": answer.get("response_type", ""),
                                   "conversation_id": resp.get("conversation_id"),
                                   "continue": bool(resp.get("continue_conversation")),
                                   "ok": ok, "error": error})
        if not self.device.ha_action("conversation.process", ask, reply=reply):
            self._answer(message, {"speech": "", "ok": False, "error": "Home Assistant takes no actions from this device"})

    # ---- Home Assistant for OpenVoiceOS
    def _answer(self, message, data):
        if hasattr(message, "response"):
            self.bus.emit(message.response(data))
        else:
            self.emit(message.msg_type + ".response", data)

    def _watch(self, message):
        ids = message.data.get("entity_ids") or [message.data.get("entity_id")]
        attribute = message.data.get("attribute") or ""
        for entity_id in filter(None, ids):
            self.device.watch(entity_id, attribute)
        self._answer(message, {"ok": True, "states": {e: self.device.ha_state(e, attribute) for e in ids if e}})

    def _get(self, message):
        state = self.device.ha_state(message.data.get("entity_id", ""), message.data.get("attribute") or "")
        self._answer(message, {"state": state, "known": state is not None})

    def _action(self, message):
        action = str(message.data.get("action") or "")
        if "." not in action:
            return self._answer(message, {"ok": False, "error": "an action is domain.name"})
        data = message.data.get("data") or {}
        if message.data.get("response"):
            ok = self.device.ha_action(action, data, reply=lambda ok, resp, err: self._answer(
                message, {"ok": ok, "response": resp, "error": err}))
        else:
            ok = self.device.ha_action(action, data)
            ok and self._answer(message, {"ok": True})
        if not ok:
            self._answer(message, {"ok": False, "error": "Home Assistant takes no actions from this device – "
                                   "allow it in the device's options (ESPHome)"})

    def _set(self, state):
        if self.sleeping and state == "idle":
            state = "sleeping"
        self.state = state
        self.changed(self.e_state)

    def _heard(self, message):
        utts = message.data.get("utterances") or []
        if utts:
            self.heard = utts[0]
            self.changed(self.e_heard)
        self._set("thinking")

    def _said(self, message):
        self.said = message.data.get("utterance") or ""
        self.changed(self.e_said)

    def _sleep(self, on):
        self.sleeping = on
        self.changed(self.e_sleep)
        self._set("sleeping" if on else "idle")

    def _mute(self, on):
        self.muted = on
        self.changed(self.e_muted)

    def ask_later(self, delay=0.3):
        """Ask for the volume and the microphone – in a thread, never in Home Assistant's way."""
        def ask():
            time.sleep(delay)
            r = self.bus.wait_for_response(Message("mycroft.volume.get"), timeout=3)
            if r and r.data.get("percent") is not None:
                self.volume = round(float(r.data["percent"]) * 100)
                self.changed(self.e_volume)
            r = self.bus.wait_for_response(Message("mycroft.mic.get_status"), timeout=3)
            if r and "muted" in r.data:
                self._mute(bool(r.data["muted"]))
        threading.Thread(target=ask, daemon=True).start()

    # ---- what Home Assistant sees
    def entities(self):
        self.e_state = TextSensor("state", "state", lambda: self.name("state." + self.state), icon="mdi:account-voice")
        self.e_heard = TextSensor("heard", "heard", lambda: self.heard, icon="mdi:ear-hearing")
        self.e_said = TextSensor("said", "said", lambda: self.said, icon="mdi:message-text-outline")
        self.e_muted = Switch("microphone_off", "microphone_off", lambda: self.muted,
                              lambda on: self.emit("mycroft.mic.mute" if on else "mycroft.mic.unmute"),
                              icon="mdi:microphone-off")
        self.e_volume = Number("volume", "volume", lambda: self.volume, self._volume, unit="%",
                               icon="mdi:volume-high")
        self.e_sleep = Switch("sleeping", "sleeping", lambda: self.sleeping,
                              lambda on: self.emit("recognizer_loop:sleep" if on else "recognizer_loop:wake_up"),
                              icon="mdi:sleep")
        made = [
            self.e_state, self.e_heard, self.e_said, self.e_muted, self.e_volume, self.e_sleep,
            Button("listen", "listen", lambda: self.emit("mycroft.mic.listen"), icon="mdi:microphone"),
            Button("stop", "stop", lambda: self.emit("mycroft.stop"), icon="mdi:stop"),
            Text("say", "say", lambda text: self.emit("speak", {"utterance": text}), icon="mdi:bullhorn"),
            Text("ask", "ask", lambda text: self.emit("recognizer_loop:utterance", {"utterances": [text]}),
                 icon="mdi:comment-question-outline"),
        ]
        if self.system_buttons:
            # done by ovos-PHAL-plugin-system, where it is installed
            made += [
                Button("restart_ovos", "restart_ovos", lambda: self.emit("system.ovos.service.restart"),
                       device_class="restart", category=CONFIG, icon="mdi:refresh"),
                Button("restart", "restart", lambda: self.emit("system.reboot"), device_class="restart",
                       category=CONFIG),
                Button("shutdown", "shutdown", lambda: self.emit("system.shutdown"), category=CONFIG,
                       icon="mdi:power"),
            ]
        self._made = made
        return made

    def _volume(self, value):
        self.volume = round(value)
        self.emit("mycroft.volume.set", {"percent": value / 100, "play_sound": False})
        self.changed(self.e_volume)
