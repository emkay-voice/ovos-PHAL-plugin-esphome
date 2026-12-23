"""What any Linux machine can tell Home Assistant: temperature, memory, free
space and the Wi-Fi signal – diagnostics, read when Home Assistant is told."""
from __future__ import annotations

import shutil
from pathlib import Path

from .entities import Sensor


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def temperature():
    zones = sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp"))
    raw = zones[0].read_text().strip() if zones else ""
    return int(raw) / 1000 if raw.lstrip("-").isdigit() else None


def memory():
    mem = {}
    for line in _read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if v.split():
            mem[k] = int(v.split()[0])
    total = mem.get("MemTotal")
    return 100 * (total - mem.get("MemAvailable", 0)) / total if total else None


def free_space(path: str = "/"):
    return shutil.disk_usage(path).free / (1 << 30)


def wifi_signal():
    for line in _read("/proc/net/wireless").splitlines()[2:]:
        parts = line.split()
        if len(parts) > 3:
            try:
                return float(parts[3].rstrip("."))
            except ValueError:
                pass
    return None


def uptime():
    raw = _read("/proc/uptime").split()
    return float(raw[0]) / 3600 if raw else None


def entities(data_path: str = "/"):
    return [
        Sensor("temperature", "temperature", temperature, unit="°C", device_class="temperature"),
        Sensor("memory", "memory", memory, unit="%", icon="mdi:memory"),
        Sensor("free_space", "free_space", lambda: free_space(data_path), unit="GB", decimals=1, icon="mdi:harddisk"),
        Sensor("wifi_signal", "wifi_signal", wifi_signal, unit="dBm", device_class="signal_strength"),
        Sensor("uptime", "uptime", uptime, unit="h", decimals=1, icon="mdi:timer-outline", state_class=3),
    ]
