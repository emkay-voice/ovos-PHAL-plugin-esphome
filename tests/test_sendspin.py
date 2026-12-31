"""A Sendspin player's pairing token, read by Home Assistant's own client."""
import asyncio
import socket
import threading

from aioesphomeapi import APIClient
from aioesphomeapi.model import SendspinFeature, SendspinPairingTokenStatus

from ovos_phal_plugin_esphome import Device
from ovos_phal_plugin_esphome.device import build
from ovos_phal_plugin_esphome.sendspin import SendspinPlayer
from ovos_phal_plugin_esphome.server import new_key

CLIENT_ID = "ZWOKuw7JVK2W0TNMH6aaaaaaaaaaaaaaaaaaaaaaaaa"
TOKEN = "SP:0TNMH6notarealtoken"


def fake_player(path):
    """sendspin-cli's control socket: one command per connection, ``ok`` and the answer."""
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen()

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                command = conn.recv(100).decode().strip()
                if command == "status-kv":
                    conn.sendall(f"ok\nversion=1\nname=kitchen\nclient_id={CLIENT_ID}\nconnected=0\n".encode())
                elif command == "pair-token":
                    conn.sendall(f"ok\n{TOKEN}\n".encode())
                else:
                    conn.sendall(b"error unknown: no such command\n")
    threading.Thread(target=serve, daemon=True).start()
    return server


def ask(device, port, key):
    async def main():
        await device.start(port=port, host="127.0.0.1", announce=False)
        client = APIClient("127.0.0.1", port, None, noise_psk=key)
        try:
            await client.connect(login=True)
            capabilities = await client.device_capabilities()
            token = None
            if capabilities.sendspin.feature_flags & SendspinFeature.PAIRING_TOKEN:
                token = await client.sendspin_pairing_token()
            await client.disconnect()
            return capabilities, token
        finally:
            await device.stop()
    return asyncio.run(main())


def test_player(tmp_path):
    server = fake_player(tmp_path / "control.sock")
    try:
        player = SendspinPlayer(str(tmp_path / "control.sock"))
        assert player.client_id() == CLIENT_ID and player.token() == TOKEN
    finally:
        server.close()
    missing = SendspinPlayer(str(tmp_path / "missing.sock"))
    assert missing.client_id() == "" and missing.token() is None


def test_home_assistant_gets_the_token(tmp_path):
    server = fake_player(tmp_path / "control.sock")
    key = new_key()
    try:
        device = build({"encryption_key": key, "system": False,
                        "sendspin_control_socket": str(tmp_path / "control.sock")})
        capabilities, token = ask(device, 16070, key)
    finally:
        server.close()
    assert capabilities.sendspin.client_id == CLIENT_ID
    assert token.status is SendspinPairingTokenStatus.OK and token.token == TOKEN


def test_not_ready_without_the_player(tmp_path):
    key = new_key()
    device = Device("s", "S", [], encryption_key=key, sendspin=SendspinPlayer(str(tmp_path / "missing.sock")))
    capabilities, token = ask(device, 16071, key)
    assert capabilities.sendspin.feature_flags and capabilities.sendspin.client_id == ""
    assert token.status is SendspinPairingTokenStatus.NOT_READY


def test_only_encrypted(tmp_path):
    server = fake_player(tmp_path / "control.sock")
    try:
        device = Device("s", "S", [], sendspin=SendspinPlayer(str(tmp_path / "control.sock")))
        _, token = ask(device, 16072, None)
    finally:
        server.close()
    assert token.status is SendspinPairingTokenStatus.ENCRYPTION_REQUIRED and not token.token


def test_no_player_no_sendspin():
    capabilities, token = ask(Device("s", "S", []), 16073, None)
    assert not capabilities.sendspin.feature_flags and token is None
