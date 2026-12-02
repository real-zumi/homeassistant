"""Minimal async implementation of the Zabbix sender (trapper) protocol.

Wire format (Zabbix >= 4.0):

    "ZBXD" | 0x01 | <data length: uint32 LE> | <reserved: uint32 LE = 0> | <JSON>

Request JSON:

    {"request": "sender data",
     "data": [{"host": "...", "key": "...", "value": "...", "clock": 1700000000}],
     "clock": 1700000000}

Response JSON:

    {"response": "success",
     "info": "processed: 2; failed: 0; total: 2; seconds spent: 0.000055"}
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import re
import struct
import time
from typing import Any

HEADER = b"ZBXD\x01"
_HEADER_LEN = len(HEADER) + 8
_INFO_RE = re.compile(
    r"processed:\s*(\d+);\s*failed:\s*(\d+);\s*total:\s*(\d+);\s*seconds spent:\s*([\d.]+)"
)
_MAX_RESPONSE = 1024 * 1024


class ZabbixSenderError(Exception):
    """Raised when talking to Zabbix fails."""


@dataclass(slots=True)
class ZabbixItem:
    """A single value for a Zabbix trapper item."""

    host: str
    key: str
    value: Any
    clock: int | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return the JSON representation used by the protocol."""
        value = self.value
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
        data: dict[str, Any] = {"host": self.host, "key": self.key, "value": value}
        if self.clock is not None:
            data["clock"] = self.clock
        return data


@dataclass(slots=True)
class ZabbixResponse:
    """Parsed answer of the Zabbix server/proxy."""

    response: str
    info: str
    processed: int = 0
    failed: int = 0
    total: int = 0
    seconds: float = 0.0

    @property
    def success(self) -> bool:
        """Return True if Zabbix accepted the request."""
        return self.response == "success"

    def __add__(self, other: ZabbixResponse) -> ZabbixResponse:
        return ZabbixResponse(
            response="success" if self.success and other.success else "failed",
            info=other.info,
            processed=self.processed + other.processed,
            failed=self.failed + other.failed,
            total=self.total + other.total,
            seconds=self.seconds + other.seconds,
        )


def build_packet(payload: dict[str, Any]) -> bytes:
    """Encode a payload into a ZBXD packet."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return HEADER + struct.pack("<II", len(body), 0) + body


def parse_response(raw: bytes) -> ZabbixResponse:
    """Decode a ZBXD answer."""
    if len(raw) < _HEADER_LEN or not raw.startswith(b"ZBXD"):
        raise ZabbixSenderError(f"Invalid response header from Zabbix: {raw[:13]!r}")
    flags = raw[4]
    if flags & 0x02:
        raise ZabbixSenderError("Compressed responses are not supported")
    (length, _reserved) = struct.unpack("<II", raw[5:13])
    body = raw[_HEADER_LEN : _HEADER_LEN + length]
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as err:
        raise ZabbixSenderError(f"Invalid JSON from Zabbix: {body[:200]!r}") from err

    info = str(data.get("info", ""))
    result = ZabbixResponse(response=str(data.get("response", "")), info=info)
    if match := _INFO_RE.search(info):
        result.processed = int(match.group(1))
        result.failed = int(match.group(2))
        result.total = int(match.group(3))
        result.seconds = float(match.group(4))
    return result


class ZabbixSender:
    """Send values to a Zabbix server or proxy via the trapper port."""

    def __init__(self, server: str, port: int = 10051, timeout: float = 10.0) -> None:
        self.server = server
        self.port = port
        self.timeout = timeout

    async def async_test_connection(self) -> None:
        """Open and close a TCP connection to check reachability."""
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.server, self.port), self.timeout
            )
        except (OSError, asyncio.TimeoutError) as err:
            raise ZabbixSenderError(
                f"Cannot connect to {self.server}:{self.port}: {err}"
            ) from err
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass

    async def async_send(
        self, items: list[ZabbixItem], batch_size: int = 250
    ) -> ZabbixResponse:
        """Send items in batches and return the summed result."""
        total = ZabbixResponse(response="success", info="nothing to send")
        for start in range(0, len(items), batch_size):
            total = total + await self._async_send_batch(
                items[start : start + batch_size]
            )
        return total

    async def _async_send_batch(self, items: list[ZabbixItem]) -> ZabbixResponse:
        now = time.time()
        payload = {
            "request": "sender data",
            "data": [item.as_dict() for item in items],
            "clock": int(now),
            "ns": int((now % 1) * 1_000_000_000),
        }
        packet = build_packet(payload)
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.server, self.port), self.timeout
            )
        except (OSError, asyncio.TimeoutError) as err:
            raise ZabbixSenderError(
                f"Cannot connect to {self.server}:{self.port}: {err}"
            ) from err

        try:
            writer.write(packet)
            await asyncio.wait_for(writer.drain(), self.timeout)
            header = await asyncio.wait_for(
                reader.readexactly(_HEADER_LEN), self.timeout
            )
            (length, _reserved) = struct.unpack("<II", header[5:13])
            if length > _MAX_RESPONSE:
                raise ZabbixSenderError(f"Response too large ({length} bytes)")
            body = await asyncio.wait_for(reader.readexactly(length), self.timeout)
        except asyncio.IncompleteReadError as err:
            raise ZabbixSenderError(
                "Zabbix closed the connection. Is this host allowed to send "
                "(Allowed hosts of the trapper items / Zabbix PSK settings)?"
            ) from err
        except (OSError, asyncio.TimeoutError) as err:
            raise ZabbixSenderError(f"Error while sending to Zabbix: {err}") from err
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

        result = parse_response(header + body)
        if not result.success:
            raise ZabbixSenderError(
                f"Zabbix answered '{result.response}': {result.info}"
            )
        return result
