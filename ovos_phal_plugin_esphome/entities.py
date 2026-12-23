"""The things a device shows in Home Assistant: entities, as ESPHome describes them.

Each entity is a small object with callbacks – what it is (``describe``), how it
is (``state``) and what Home Assistant asks of it (``command``). Nothing here knows
OpenVoiceOS; ovos.py and system.py make entities from the bus and the machine, and
anyone can add their own (``--extras``, docs in the README).

    Button("listen", "Listen", press=lambda: ...)
    Switch("muted", "Microphone off", get=lambda: muted, set=lambda on: ...)
    Number("volume", "Volume", get=..., set=..., low=0, high=100, unit="%")
    Sensor("temperature", "Temperature", get=..., unit="°C", device_class="temperature")
    TextSensor("heard", "Last heard", get=...)
    BinarySensor("speaking", "Speaking", get=...)
    Text("say", "Say", set=lambda text: ...)
    Select("screen", "Screen shows", options=lambda: [...], get=..., set=...)
    Light("screen", "Screen", get=lambda: (on, brightness), set=lambda on, brightness: ...)
    Update("firmware", "Emkay", get=lambda: {...}, install=..., check=...)

A name is shown as it is, or looked up in the device's language when it is one of
the keys in locale/<lang>/names.json. A ``get`` that raises or returns None is
shown as unknown in Home Assistant.
"""
from __future__ import annotations

import logging
import zlib
from typing import Callable, Optional

from aioesphomeapi import api_pb2 as pb

LOG = logging.getLogger(__name__)

#: ESPHome's entity categories
CONFIG, DIAGNOSTIC = 1, 2


def key_of(object_id: str) -> int:
    """A key that stays the same across restarts: Home Assistant keeps the entity."""
    return zlib.crc32(object_id.encode()) & 0x7FFFFFFF or 1


class Entity:
    kind = ""

    def __init__(self, object_id: str, name: str, *, icon: str = "", category: int = 0,
                 device_class: str = "", disabled: bool = False):
        self.object_id = object_id
        self.name = name
        self.key = key_of(object_id)
        self.icon = icon
        self.category = category
        self.device_class = device_class
        self.disabled = disabled

    def _common(self, names: Callable[[str], str]) -> dict:
        out = {"object_id": self.object_id, "key": self.key, "name": names(self.name),
               "entity_category": self.category, "disabled_by_default": self.disabled}
        if self.icon:
            out["icon"] = self.icon
        return out

    def describe(self, names: Callable[[str], str]):
        raise NotImplementedError

    def state(self):
        return None

    def command(self, msg) -> None:
        """What Home Assistant asked of it."""

    @staticmethod
    def _read(get):
        try:
            return get() if get else None
        except Exception as e:  # noqa: BLE001 - shown as unknown
            LOG.debug("reading failed: %s", e)
            return None


class Button(Entity):
    kind = "button"

    def __init__(self, object_id, name, press: Callable[[], None], **kw):
        super().__init__(object_id, name, **kw)
        self.press = press

    def describe(self, names):
        return pb.ListEntitiesButtonResponse(**self._common(names), device_class=self.device_class)

    def command(self, msg):
        if isinstance(msg, pb.ButtonCommandRequest):
            self.press()


class Switch(Entity):
    kind = "switch"

    def __init__(self, object_id, name, get, set, **kw):  # noqa: A002 - as ESPHome calls it
        super().__init__(object_id, name, **kw)
        self.get, self.set = get, set

    def describe(self, names):
        return pb.ListEntitiesSwitchResponse(**self._common(names), device_class=self.device_class)

    def state(self):
        return pb.SwitchStateResponse(key=self.key, state=bool(self._read(self.get)))

    def command(self, msg):
        if isinstance(msg, pb.SwitchCommandRequest):
            self.set(bool(msg.state))


class Number(Entity):
    kind = "number"

    def __init__(self, object_id, name, get, set, low=0.0, high=100.0, step=1.0, unit="", slider=True, **kw):  # noqa: A002
        super().__init__(object_id, name, **kw)
        self.get, self.set = get, set
        self.low, self.high, self.step, self.unit, self.slider = low, high, step, unit, slider

    def describe(self, names):
        return pb.ListEntitiesNumberResponse(**self._common(names), min_value=self.low, max_value=self.high,
                                             step=self.step, unit_of_measurement=self.unit,
                                             mode=2 if self.slider else 1, device_class=self.device_class)

    def state(self):
        v = self._read(self.get)
        return pb.NumberStateResponse(key=self.key, state=float(v or 0), missing_state=v is None)

    def command(self, msg):
        if isinstance(msg, pb.NumberCommandRequest):
            self.set(max(self.low, min(self.high, msg.state)))


class Sensor(Entity):
    kind = "sensor"

    def __init__(self, object_id, name, get, unit="", decimals=0, state_class=1, **kw):
        kw.setdefault("category", DIAGNOSTIC)
        super().__init__(object_id, name, **kw)
        self.get, self.unit, self.decimals, self.state_class = get, unit, decimals, state_class

    def describe(self, names):
        return pb.ListEntitiesSensorResponse(**self._common(names), unit_of_measurement=self.unit,
                                             accuracy_decimals=self.decimals, device_class=self.device_class,
                                             state_class=self.state_class)

    def state(self):
        v = self._read(self.get)
        return pb.SensorStateResponse(key=self.key, state=float(v or 0), missing_state=v is None)


class TextSensor(Entity):
    kind = "text_sensor"

    def __init__(self, object_id, name, get, **kw):
        super().__init__(object_id, name, **kw)
        self.get = get

    def describe(self, names):
        return pb.ListEntitiesTextSensorResponse(**self._common(names), device_class=self.device_class)

    def state(self):
        v = self._read(self.get)
        # Home Assistant keeps at most 255 characters of a state
        return pb.TextSensorStateResponse(key=self.key, state=str(v or "")[:255], missing_state=v is None)


class BinarySensor(Entity):
    kind = "binary_sensor"

    def __init__(self, object_id, name, get, **kw):
        super().__init__(object_id, name, **kw)
        self.get = get

    def describe(self, names):
        return pb.ListEntitiesBinarySensorResponse(**self._common(names), device_class=self.device_class)

    def state(self):
        v = self._read(self.get)
        return pb.BinarySensorStateResponse(key=self.key, state=bool(v), missing_state=v is None)


class Text(Entity):
    """A text to type in Home Assistant – what is sent is done, then the box is empty again."""
    kind = "text"

    def __init__(self, object_id, name, set, get=None, max_length=255, **kw):  # noqa: A002
        super().__init__(object_id, name, **kw)
        self.set, self.get, self.max_length = set, get, max_length

    def describe(self, names):
        return pb.ListEntitiesTextResponse(**self._common(names), min_length=0, max_length=self.max_length, mode=0)

    def state(self):
        v = self._read(self.get) if self.get else ""
        return pb.TextStateResponse(key=self.key, state=str(v or ""))

    def command(self, msg):
        if isinstance(msg, pb.TextCommandRequest) and msg.state.strip():
            self.set(msg.state.strip())


class Select(Entity):
    kind = "select"

    def __init__(self, object_id, name, options, get, set, **kw):  # noqa: A002
        super().__init__(object_id, name, **kw)
        self.options, self.get, self.set = options, get, set

    def _options(self):
        return list(self.options() if callable(self.options) else self.options)

    def describe(self, names):
        return pb.ListEntitiesSelectResponse(**self._common(names), options=self._options())

    def state(self):
        v = self._read(self.get)
        return pb.SelectStateResponse(key=self.key, state=str(v or ""), missing_state=v not in self._options())

    def command(self, msg):
        if isinstance(msg, pb.SelectCommandRequest) and msg.state in self._options():
            self.set(msg.state)


class Light(Entity):
    """A light with brightness (0.0-1.0) – a screen's backlight, a LED ring."""
    kind = "light"

    def __init__(self, object_id, name, get, set, **kw):  # noqa: A002
        super().__init__(object_id, name, **kw)
        self.get, self.set = get, set

    def describe(self, names):
        return pb.ListEntitiesLightResponse(**self._common(names), supported_color_modes=[pb.COLOR_MODE_BRIGHTNESS])

    def state(self):
        v = self._read(self.get) or (False, 0.0)
        return pb.LightStateResponse(key=self.key, state=bool(v[0]), brightness=float(v[1]),
                                     color_mode=pb.COLOR_MODE_BRIGHTNESS)

    def command(self, msg):
        if isinstance(msg, pb.LightCommandRequest):
            on = msg.state if msg.has_state else True
            self.set(bool(on), msg.brightness if msg.has_brightness else None)


class Update(Entity):
    """An update: ``get`` gives {"current", "latest", "title", "summary", "url",
    "busy", "progress"}; Install and the check go to ``install`` and ``check``."""
    kind = "update"

    def __init__(self, object_id, name, get, install: Optional[Callable] = None,
                 check: Optional[Callable] = None, **kw):
        kw.setdefault("category", CONFIG)
        kw.setdefault("device_class", "firmware")
        super().__init__(object_id, name, **kw)
        self.get, self.install, self.check = get, install, check

    def describe(self, names):
        return pb.ListEntitiesUpdateResponse(**self._common(names), device_class=self.device_class)

    def state(self):
        v = self._read(self.get) or {}
        progress = v.get("progress")
        return pb.UpdateStateResponse(
            key=self.key, missing_state=not v, current_version=str(v.get("current", "")),
            latest_version=str(v.get("latest") or v.get("current", "")), title=str(v.get("title", "")),
            release_summary=str(v.get("summary", "")), release_url=str(v.get("url", "")),
            in_progress=bool(v.get("busy")), has_progress=progress is not None,
            progress=float(progress or 0))

    def command(self, msg):
        if isinstance(msg, pb.UpdateCommandRequest):
            if msg.command == pb.UPDATE_COMMAND_UPDATE and self.install:
                self.install()
            elif msg.command == pb.UPDATE_COMMAND_CHECK and self.check:
                self.check()
