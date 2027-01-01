"""ESPHome's native API, served for one device: Home Assistant finds it by itself
(mDNS) and adds it as an ESPHome device – no integration to install.

The protocol is ESPHome's (as Linux Voice Assistant serves it): plaintext –
frames of a zero byte, the length and the message type as varints, then the
protobuf message from aioesphomeapi.api_pb2 – or, with an encryption key,
encrypted as ESPHome's own devices do it (Noise_NNpsk0, the frames of
api_frame_helper_noise.cpp; Home Assistant then asks for the key when the device
is added). The encryption follows Linux Voice Assistant's server
(github.com/OHF-Voice/linux-voice-assistant, Apache-2.0).

    device = Device("kitchen-ovos", "Kitchen", entities=[...], lang="da-dk")
    await device.start(port=6054)         # and announces itself on the network
    device.changed()                      # something changed: tell Home Assistant now

It goes the other way too, when Home Assistant allows it:

    device.watch("person.anna")           # Home Assistant tells its state, and each change
    device.on_ha_state = lambda entity_id, attribute, state: ...
    device.ha_action("light.turn_on", {"entity_id": "light.kitchen"})
    device.ha_action("weather.get_forecasts", {...}, reply=lambda ok, data, error: ...)

Actions need "Allow the device to perform Home Assistant actions" in the
device's options in Home Assistant (ESPHome); states come without it.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import os
import socket
from pathlib import Path
from typing import Callable, Iterable, Optional

from aioesphomeapi import api_pb2 as pb
from aioesphomeapi.core import MESSAGE_TYPE_TO_PROTO

LOG = logging.getLogger(__name__)
TYPE_OF = {v: k for k, v in MESSAGE_TYPE_TO_PROTO.items()}
LOCALE = Path(__file__).parent / "locale"
#: the ESPHome version it says it is (what Home Assistant checks features against)
ESPHOME_VERSION = "2025.9.0"
#: the API version it speaks: from 1.15 Home Assistant asks for DeviceCapabilities
API_VERSION = (1, 15)
PORT = 6054          # Linux Voice Assistant has 6053
EVERY = 10.0         # seconds between the states, besides changes
NOISE_PROTOCOL = b"Noise_NNpsk0_25519_ChaChaPoly_SHA256"
NOISE_PROLOGUE = b"NoiseAPIInit\x00\x00"


def decode_key(key: str) -> bytes:
    """An ESPHome encryption key: 32 bytes, base64 (as Home Assistant shows and asks for it)."""
    try:
        raw = binascii.a2b_base64(key.strip())
    except (binascii.Error, ValueError) as e:
        raise ValueError("the encryption key is not base64") from e
    if len(raw) != 32:
        raise ValueError("the encryption key is 32 bytes, base64 (openssl rand -base64 32)")
    return raw


def new_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def frame(msg) -> bytes:
    data = msg.SerializeToString()
    return b"\x00" + varint(len(data)) + varint(TYPE_OF[type(msg)]) + data


def names_for(lang: str) -> dict:
    """The entity names in a language (locale/<lang>/names.json), English under them."""
    def load(code):
        for d in (LOCALE / code, *sorted(LOCALE.glob(code.split("-")[0] + "-*"))):
            try:
                return json.loads((d / "names.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        return {}
    return {**load("en-us"), **load((lang or "en-us").lower())}


def machine_mac(salt: str = "ovos-esphome") -> str:
    """A MAC of its own, the same every time: ESPHome tells devices apart by it.
    Locally administered, from the machine's id – so it is never a real card's."""
    try:
        seed = Path("/etc/machine-id").read_text().strip()
    except OSError:
        seed = socket.gethostname()
    h = hashlib.sha256(f"{salt}:{seed}".encode()).digest()
    return ":".join(f"{b:02x}" for b in bytes([(h[0] | 0x02) & 0xFE]) + h[1:6])


def my_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))     # no packet is sent: it only picks the way out
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Connection(asyncio.Protocol):
    """One Home Assistant, connected."""

    def __init__(self, device: "Device"):
        self.device = device
        self.transport = None
        self.buffer = b""
        self.noise = None            # the encrypted session, once the handshake is done
        self.noise_step = "hello" if device.psk else None
        self.subscribed = False
        self.ha_states = False      # Home Assistant asked which of its states we want
        self.ha_actions = False     # Home Assistant takes actions from us (if the user allows them)
        self.voice = False          # Home Assistant runs our voice (an Assist satellite)

    def connection_made(self, transport):
        self.transport = transport

    def connection_lost(self, exc):
        self.device.connections.discard(self)
        if self.ha_states or self.ha_actions:
            self.device._link()

    def send(self, msgs: Iterable) -> None:
        if not self.transport or self.transport.is_closing():
            return
        msgs = [m for m in msgs if m is not None]
        if self.device.psk is None:
            self.transport.write(b"".join(frame(m) for m in msgs))
            return
        if self.noise_step != "ready":
            return
        out = []
        for m in msgs:
            data, kind = m.SerializeToString(), TYPE_OF[type(m)]
            out.append(self._noise_frame(self.noise.encrypt(
                bytes((kind >> 8 & 0xFF, kind & 0xFF, len(data) >> 8 & 0xFF, len(data) & 0xFF)) + data)))
        self.transport.write(b"".join(out))

    @staticmethod
    def _noise_frame(payload: bytes) -> bytes:
        return bytes((0x01, len(payload) >> 8 & 0xFF, len(payload) & 0xFF)) + payload

    def close(self) -> None:
        if self.transport:
            self.transport.close()

    def data_received(self, data: bytes):
        self.buffer += data
        if self.device.psk is not None:
            return self._noise_received()
        while True:
            parsed = self._next()
            if parsed is None:
                return
            kind, payload = parsed
            cls = MESSAGE_TYPE_TO_PROTO.get(kind)
            if cls is None:
                continue
            try:
                self.handle(cls.FromString(payload))
            except Exception:  # noqa: BLE001 - one bad message doesn't end the connection
                LOG.exception("handling %s", cls.__name__)

    # ---- encrypted: 0x01, a 2-byte length, the payload
    def _noise_received(self):
        while len(self.buffer) >= 3 and self.noise_step not in (None, "failed"):
            if self.buffer[0] != 0x01:
                # a client without the key: told as ESPHome tells it, so Home Assistant asks for one
                self._refused("no key")
                self._noise_fail(b"\x01Bad indicator byte")
                return
            length = self.buffer[1] << 8 | self.buffer[2]
            if len(self.buffer) < 3 + length:
                return
            payload, self.buffer = self.buffer[3:3 + length], self.buffer[3 + length:]
            if self.noise_step == "hello":
                self._noise_hello()
            elif self.noise_step == "handshake":
                self._noise_handshake(payload)
            else:
                self._noise_message(payload)

    def _noise_hello(self):
        from aioesphomeapi._frame_helper.noise_encryption import ESPHOME_NOISE_BACKEND
        from noise.connection import NoiseConnection
        d = self.device
        self.transport.write(self._noise_frame(
            b"\x01" + d.name.encode() + b"\x00" + d.mac.replace(":", "").lower().encode() + b"\x00"))
        noise = NoiseConnection.from_name(NOISE_PROTOCOL, backend=ESPHOME_NOISE_BACKEND)
        noise.set_as_responder()
        noise.set_psks(d.psk)
        noise.set_prologue(NOISE_PROLOGUE)
        noise.start_handshake()
        self.noise, self.noise_step = noise, "handshake"

    def _noise_handshake(self, payload):
        if not payload or payload[0] != 0x00:
            return self._noise_fail(b"\x01Bad handshake packet len" if not payload else b"\x01Bad handshake error byte")
        try:
            self.noise.read_message(payload[1:])
        except Exception:  # noqa: BLE001 - another key (or Home Assistant probing)
            LOG.info("a client with another encryption key")
            self._refused("another key")
            return self._noise_fail(b"\x01Handshake MAC failure")
        self.transport.write(self._noise_frame(b"\x00" + self.noise.write_message()))
        self.noise_step = "ready"

    def _noise_message(self, payload):
        try:
            msg = self.noise.decrypt(payload)
        except Exception:  # noqa: BLE001
            LOG.warning("could not decrypt a message; closing")
            self.noise_step = "failed"
            return self.close()
        if len(msg) < 4:
            return
        cls = MESSAGE_TYPE_TO_PROTO.get(msg[0] << 8 | msg[1])
        if cls is not None:
            try:
                self.handle(cls.FromString(msg[4:]))
            except Exception:  # noqa: BLE001
                LOG.exception("handling %s", cls.__name__)

    def _refused(self, why: str) -> None:
        if self.device.on_refused:
            try:
                self.device.on_refused(why)
            except Exception:  # noqa: BLE001 - the answer to the client still goes
                LOG.exception("on_refused")

    def _noise_fail(self, payload):
        self.noise_step = "failed"
        if self.transport:
            self.transport.write(self._noise_frame(payload))
        self.close()

    def _next(self):
        buf, pos = self.buffer, 0
        if not buf:
            return None
        if buf[0] != 0:
            LOG.warning("not ESPHome's plaintext protocol (encryption?); closing")
            self.buffer = b""
            self.close()
            return None
        pos = 1
        values = []
        for _ in range(2):
            n = shift = 0
            while True:
                if pos >= len(buf):
                    return None
                b = buf[pos]
                pos += 1
                n |= (b & 0x7F) << shift
                shift += 7
                if not b & 0x80:
                    break
            values.append(n)
        length, kind = values
        if len(buf) < pos + length:
            return None
        self.buffer = buf[pos + length:]
        return kind, buf[pos:pos + length]

    def handle(self, msg) -> None:
        d = self.device
        if isinstance(msg, pb.HelloRequest):
            self.send([pb.HelloResponse(api_version_major=API_VERSION[0], api_version_minor=API_VERSION[1],
                                        name=d.name)])
        elif isinstance(msg, (pb.AuthenticationRequest, getattr(pb, "ConnectRequest", type(None)))):
            self.send([pb.AuthenticationResponse()])
        elif isinstance(msg, pb.DisconnectRequest):
            self.send([pb.DisconnectResponse()])
            self.close()
        elif isinstance(msg, pb.PingRequest):
            self.send([pb.PingResponse()])
        elif isinstance(msg, pb.DeviceInfoRequest):
            self.send([d.device_info()])
        elif isinstance(msg, pb.DeviceCapabilitiesRequest):
            d.answer_later(self, d.capabilities)
        elif isinstance(msg, pb.SendspinPairingTokenRequest):
            d.answer_later(self, d.sendspin_token)
        elif isinstance(msg, pb.ListEntitiesRequest):
            self.send([e.describe(d.name_of) for e in d.entities] + [pb.ListEntitiesDoneResponse()])
        elif isinstance(msg, pb.SubscribeStatesRequest):
            self.subscribed = True
            d.connections.add(self)
            self.send(d.states())
        elif isinstance(msg, pb.SubscribeHomeAssistantStatesRequest):
            self.ha_states = True
            d.connections.add(self)
            self.send([pb.SubscribeHomeAssistantStateResponse(entity_id=e, attribute=a) for e, a in sorted(d.watched)])
            d._link()
        elif isinstance(msg, pb.SubscribeHomeassistantServicesRequest):
            self.ha_actions = True
            d.connections.add(self)
            d._link()
        elif isinstance(msg, pb.HomeAssistantStateResponse):
            d._ha_state(msg.entity_id, msg.attribute, msg.state)
        elif isinstance(msg, pb.HomeassistantActionResponse):
            d._ha_reply(msg)
        elif isinstance(msg, pb.SubscribeVoiceAssistantRequest):
            self.voice = bool(msg.subscribe) and d.voice is not None
            d.connections.add(self)
        elif d.voice is not None and isinstance(msg, pb.VoiceAssistantConfigurationRequest):
            self.send([d.voice.configuration()])
        elif d.voice is not None and isinstance(msg, pb.VoiceAssistantResponse):
            d.voice.response(msg)
        elif d.voice is not None and isinstance(msg, pb.VoiceAssistantEventResponse):
            d.voice.event(msg)
        elif d.voice is not None and isinstance(msg, pb.VoiceAssistantAnnounceRequest):
            d.voice.announce(self, msg)
        elif isinstance(msg, (pb.SubscribeLogsRequest, pb.GetTimeResponse, pb.VoiceAssistantAudio,
                              pb.VoiceAssistantSetConfiguration, pb.VoiceAssistantTimerEventResponse)):
            pass
        else:
            key = getattr(msg, "key", None)
            entity = d.by_key.get(key) if key is not None else None
            if entity is not None:
                entity.command(msg)
                self.send([entity.state()])


class Device:
    """The device Home Assistant sees: its name, what it is, and its entities."""

    def __init__(self, name: str, friendly_name: str, entities: Iterable = (), *, lang: str = "en-us",
                 model: str = "OpenVoiceOS", manufacturer: str = "OpenVoiceOS", version: str = "",
                 project: str = "OpenVoiceOS.device", mac: Optional[str] = None, suggested_area: str = "",
                 encryption_key: Optional[str] = None, sendspin=None):
        self.name = name
        self.friendly_name = friendly_name
        self.model, self.manufacturer, self.version, self.project = model, manufacturer, version, project
        self.mac = mac or machine_mac(name)
        self.suggested_area = suggested_area
        self.psk = decode_key(encryption_key) if encryption_key else None
        self.names = names_for(lang)
        self.entities = []
        self.by_key = {}
        self.connections = set()
        self.watched = set()            # (entity_id, attribute) Home Assistant tells us
        self.ha = {}                    # (entity_id, attribute) -> its last state
        self.on_ha_state: Optional[Callable[[str, str, str], None]] = None
        self.on_link: Optional[Callable[[bool, bool], None]] = None
        # a client was turned away by the encryption: "no key" or "another key" – so the
        # device can tell where its key is (Home Assistant only says it wants one)
        self.on_refused: Optional[Callable[[str], None]] = None
        self._replies = {}
        self._calls = 0
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.server = None
        self.zeroconf = None
        self.voice = None               # a voice.Voice: the device is an Assist satellite
        self.sendspin = sendspin        # a sendspin.SendspinPlayer: Home Assistant pairs it with Music Assistant
        self.set_entities(entities)

    def name_of(self, key: str) -> str:
        return self.names.get(key, key)

    def set_entities(self, entities: Iterable) -> None:
        """Other entities: Home Assistant connects again and asks for them anew."""
        self.entities = list(entities)
        self.by_key = {e.key: e for e in self.entities}
        if len(self.by_key) != len(self.entities):
            raise ValueError("two entities with the same object_id")
        for c in list(self.connections):
            self._soon(c.close)

    def device_info(self):
        return pb.DeviceInfoResponse(uses_password=False, name=self.name, friendly_name=self.friendly_name,
                                     mac_address=self.mac, manufacturer=self.manufacturer, model=self.model,
                                     project_name=self.project, project_version=self.version,
                                     esphome_version=ESPHOME_VERSION, suggested_area=self.suggested_area,
                                     api_encryption_supported=self.psk is not None,
                                     voice_assistant_feature_flags=self.voice_features)

    @property
    def voice_features(self) -> int:
        from .voice import FEATURES
        return FEATURES if self.voice is not None else 0

    def capabilities(self):
        """What the device can do (asked on every connect, from API 1.15). The Sendspin
        player's client id is empty while the player does not answer: Home Assistant then
        asks again later, by itself."""
        msg = pb.DeviceCapabilitiesResponse()
        msg.voice_assistant.feature_flags = self.voice_features
        if self.sendspin is not None:
            from .sendspin import PAIRING_TOKEN
            msg.sendspin.feature_flags = PAIRING_TOKEN
            msg.sendspin.client_id = self.sendspin.client_id()
        return msg

    def sendspin_token(self):
        """The Sendspin player's pairing token, for Home Assistant to pair it with Music
        Assistant. Only over an encrypted connection, as ESPHome's own devices do it."""
        if self.sendspin is None:
            return pb.SendspinPairingTokenResponse(status=pb.SENDSPIN_PAIRING_TOKEN_STATUS_DISABLED)
        if self.psk is None:
            return pb.SendspinPairingTokenResponse(status=pb.SENDSPIN_PAIRING_TOKEN_STATUS_ENCRYPTION_REQUIRED)
        token = self.sendspin.token()
        if token is None:
            return pb.SendspinPairingTokenResponse(status=pb.SENDSPIN_PAIRING_TOKEN_STATUS_NOT_READY)
        return pb.SendspinPairingTokenResponse(status=pb.SENDSPIN_PAIRING_TOKEN_STATUS_OK, token=token)

    def answer_later(self, connection: "Connection", answer: Callable) -> None:
        """Answer from a thread: it may ask another program (the Sendspin player)."""
        async def run():
            try:
                msg = await self.loop.run_in_executor(None, answer)
            except Exception:  # noqa: BLE001
                LOG.exception("answering Home Assistant")
                return
            connection.send([msg])
        self.loop.create_task(run())

    def states(self) -> list:
        return [s for s in (e.state() for e in self.entities) if s is not None]

    def changed(self, entity=None) -> None:
        """Tell Home Assistant now (from any thread): one entity, or all."""
        self._soon(self._push, entity)

    def _soon(self, fn: Callable, *args) -> None:
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(fn, *args)

    def _push(self, entity=None) -> None:
        msgs = [entity.state()] if entity is not None else self.states()
        for c in list(self.connections):
            c.send(msgs)

    # ---- Home Assistant's side
    @property
    def linked(self) -> bool:
        return any(c.ha_states for c in self.connections)

    @property
    def can_act(self) -> bool:
        return any(c.ha_actions for c in self.connections)

    def watch(self, entity_id: str, attribute: str = "") -> None:
        """Have Home Assistant tell an entity's state (or one attribute), now and on each change."""
        key = (entity_id, attribute)
        if key in self.watched:
            return
        self.watched.add(key)
        msg = pb.SubscribeHomeAssistantStateResponse(entity_id=entity_id, attribute=attribute)
        self._soon(lambda: [c.send([msg]) for c in list(self.connections) if c.ha_states])

    def ha_state(self, entity_id: str, attribute: str = ""):
        return self.ha.get((entity_id, attribute))

    def ha_action(self, action: str, data: Optional[dict] = None, reply: Optional[Callable] = None,
                  event: bool = False) -> bool:
        """An action (or an event) in Home Assistant. False when no Home Assistant takes
        actions from this device. ``reply(ok, data, error)`` gets Home Assistant's answer."""
        conn = next((c for c in self.connections if c.ha_actions), None)
        if conn is None:
            return False
        self._calls += 1
        call = self._calls
        # text as it is; numbers, lists and the like as a template, which Home Assistant
        # renders back into what they were (its templates give native types)
        data = data or {}
        plain = [pb.HomeassistantServiceMap(key=str(k), value=v) for k, v in data.items() if isinstance(v, str)]
        typed = [pb.HomeassistantServiceMap(key=str(k), value=json.dumps(v)) for k, v in data.items()
                 if not isinstance(v, str)]
        msg = pb.HomeassistantActionRequest(service=action, data=plain, data_template=typed, is_event=event,
                                            call_id=call if reply else 0, wants_response=bool(reply))
        if reply:
            self._replies[call] = reply
        self._soon(conn.send, [msg])
        return True

    def _ha_state(self, entity_id, attribute, state):
        self.ha[(entity_id, attribute)] = state
        if self.on_ha_state:
            try:
                self.on_ha_state(entity_id, attribute, state)
            except Exception:  # noqa: BLE001
                LOG.exception("on_ha_state")

    def _ha_reply(self, msg):
        reply = self._replies.pop(msg.call_id, None)
        if reply is None:
            return
        data = None
        raw = getattr(msg, "response_data", b"")
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        try:
            reply(bool(msg.success), data, msg.error_message or "")
        except Exception:  # noqa: BLE001
            LOG.exception("action reply")

    def _link(self):
        if self.on_link:
            self.on_link(self.linked, self.can_act)

    async def start(self, port: int = PORT, host: str = "0.0.0.0", announce: bool = True) -> None:
        self.loop = asyncio.get_running_loop()
        self.server = await self.loop.create_server(lambda: Connection(self), host=host, port=port)
        if announce:
            await self._announce(port)
        LOG.info("%s in Home Assistant: ESPHome on port %s", self.name, port)

    async def _announce(self, port: int) -> None:
        from zeroconf import ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf
        self.zeroconf = AsyncZeroconf()
        props = {"version": ESPHOME_VERSION, "mac": self.mac.replace(":", ""), "board": "host",
                 "platform": "HOST", "network": "ethernet", "friendly_name": self.friendly_name,
                 "project_name": self.project, "project_version": self.version}
        if self.psk is not None:
            # as ESPHome says it: Home Assistant asks for the key when the device is added
            props["api_encryption"] = NOISE_PROTOCOL.decode()
        await self.zeroconf.async_register_service(ServiceInfo(
            "_esphomelib._tcp.local.", f"{self.name}._esphomelib._tcp.local.",
            addresses=[socket.inet_aton(my_ip())], port=port, server=f"{self.name}.local.", properties=props))

    async def run(self, every: float = EVERY) -> None:
        """Push the states every so often, for ever (sensors change by themselves)."""
        while True:
            await asyncio.sleep(every)
            self._push()

    async def stop(self) -> None:
        for c in list(self.connections):
            c.close()
        if self.server:
            self.server.close()
        if self.zeroconf:
            await self.zeroconf.async_close()
