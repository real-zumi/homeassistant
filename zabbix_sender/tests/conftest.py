import asyncio, json, struct
import pytest

pytest_plugins = "pytest_homeassistant_custom_component"

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, socket_enabled):
    yield

class FakeZabbix:
    def __init__(self):
        self.requests = []
        self.known_keys = None  # None = accept all
    async def handle(self, reader, writer):
        try:
            hdr = await reader.readexactly(13)
        except asyncio.IncompleteReadError:
            writer.close(); return
        assert hdr[:5] == b"ZBXD\x01"
        ln, _ = struct.unpack("<II", hdr[5:])
        body = json.loads(await reader.readexactly(ln))
        self.requests.append(body)
        data = body["data"]
        ok = len(data) if self.known_keys is None else sum(d["key"] in self.known_keys for d in data)
        resp = json.dumps({"response": "success", "info": f"processed: {ok}; failed: {len(data)-ok}; total: {len(data)}; seconds spent: 0.000100"}).encode()
        writer.write(b"ZBXD\x01" + struct.pack("<II", len(resp), 0) + resp)
        await writer.drain(); writer.close()

@pytest.fixture
async def fake_zabbix():
    fz = FakeZabbix()
    server = await asyncio.start_server(fz.handle, "127.0.0.1", 0)
    fz.port = server.sockets[0].getsockname()[1]
    yield fz
    server.close()
    await server.wait_closed()
