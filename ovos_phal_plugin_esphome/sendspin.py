"""A Sendspin player on the same machine, paired by Home Assistant.

Music Assistant pairs a Sendspin player before it may play on it. When the
player sits next to a device Home Assistant already knows, Home Assistant can
read the player's pairing token from that device (ESPHome's native API:
DeviceCapabilities and SendspinPairingTokenRequest), and Music Assistant pairs
with it by itself – no code to type in.

This reads both the player's client id and its token from the control socket
of sendspin-cli (github.com/Sendspin/sendspin-cpp-cli): one line in, ``ok``
and the answer back, one command per connection.

    player = SendspinPlayer("/run/user/1000/sendspin/control.sock")
    player.client_id()     # "" while the player does not answer
    player.token()         # None while the player does not answer

The token is a secret: it is handed to Home Assistant, never logged.
"""
from __future__ import annotations

import logging
import os
import socket
from typing import Optional

LOG = logging.getLogger(__name__)
TIMEOUT = 2.0
#: aioesphomeapi's SendspinFeature.PAIRING_TOKEN
PAIRING_TOKEN = 1 << 0


class SendspinPlayer:
    """sendspin-cli on this machine, through its control socket."""

    def __init__(self, control_socket: str):
        self.path = os.path.expanduser(control_socket)

    def _ask(self, command: str) -> Optional[list[str]]:
        """The answer's lines after ``ok``, or None when the player does not answer."""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(TIMEOUT)
                s.connect(self.path)
                s.sendall(command.encode() + b"\n")
                data = b""
                while chunk := s.recv(4096):
                    data += chunk
        except OSError as e:
            LOG.debug("Sendspin player at %s: %s", self.path, e)
            return None
        lines = data.decode(errors="replace").splitlines()
        if not lines or lines[0].strip() != "ok":
            LOG.debug("Sendspin player said %r to %s", lines[0] if lines else "", command)
            return None
        return lines[1:]

    def client_id(self) -> str:
        """The public key servers know the player by; empty while it does not answer."""
        for line in self._ask("status-kv") or []:
            key, _, value = line.partition("=")
            if key == "client_id":
                return value.strip()
        return ""

    def token(self) -> Optional[str]:
        """The pairing token (``SP:…``), or None while the player does not answer."""
        lines = [line.strip() for line in self._ask("pair-token") or [] if line.strip()]
        return lines[0] if lines and lines[0].startswith("SP:") else None
