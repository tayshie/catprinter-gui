"""
MXW01 "Cat Printer" BLE protocol implementation.

Reverse-engineered protocol (ported from MaikelChan/CatPrinterBLE, MIT):
  Service AE30
    AE01  commands (write)
    AE02  notifications (notify)
    AE03  image data (write without response)

Command frame: 22 21 <cmd> 00 <len LE16> <data...> <crc8(data)> FF
"""

from __future__ import annotations

import asyncio
from enum import IntEnum

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "0000ae30-0000-1000-8000-00805f9b34fb"
PRINT_CHAR_UUID = "0000ae01-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR_UUID = "0000ae02-0000-1000-8000-00805f9b34fb"
DATA_CHAR_UUID = "0000ae03-0000-1000-8000-00805f9b34fb"

DEVICE_NAME = "MXW01"
LINE_PIXELS = 384

CRC8_TABLE = bytes([
    0x00, 0x07, 0x0e, 0x09, 0x1c, 0x1b, 0x12, 0x15,
    0x38, 0x3f, 0x36, 0x31, 0x24, 0x23, 0x2a, 0x2d,
    0x70, 0x77, 0x7e, 0x79, 0x6c, 0x6b, 0x62, 0x65,
    0x48, 0x4f, 0x46, 0x41, 0x54, 0x53, 0x5a, 0x5d,
    0xe0, 0xe7, 0xee, 0xe9, 0xfc, 0xfb, 0xf2, 0xf5,
    0xd8, 0xdf, 0xd6, 0xd1, 0xc4, 0xc3, 0xca, 0xcd,
    0x90, 0x97, 0x9e, 0x99, 0x8c, 0x8b, 0x82, 0x85,
    0xa8, 0xaf, 0xa6, 0xa1, 0xb4, 0xb3, 0xba, 0xbd,
    0xc7, 0xc0, 0xc9, 0xce, 0xdb, 0xdc, 0xd5, 0xd2,
    0xff, 0xf8, 0xf1, 0xf6, 0xe3, 0xe4, 0xed, 0xea,
    0xb7, 0xb0, 0xb9, 0xbe, 0xab, 0xac, 0xa5, 0xa2,
    0x8f, 0x88, 0x81, 0x86, 0x93, 0x94, 0x9d, 0x9a,
    0x27, 0x20, 0x29, 0x2e, 0x3b, 0x3c, 0x35, 0x32,
    0x1f, 0x18, 0x11, 0x16, 0x03, 0x04, 0x0d, 0x0a,
    0x57, 0x50, 0x59, 0x5e, 0x4b, 0x4c, 0x45, 0x42,
    0x6f, 0x68, 0x61, 0x66, 0x73, 0x74, 0x7d, 0x7a,
    0x89, 0x8e, 0x87, 0x80, 0x95, 0x92, 0x9b, 0x9c,
    0xb1, 0xb6, 0xbf, 0xb8, 0xad, 0xaa, 0xa3, 0xa4,
    0xf9, 0xfe, 0xf7, 0xf0, 0xe5, 0xe2, 0xeb, 0xec,
    0xc1, 0xc6, 0xcf, 0xc8, 0xdd, 0xda, 0xd3, 0xd4,
    0x69, 0x6e, 0x67, 0x60, 0x75, 0x72, 0x7b, 0x7c,
    0x51, 0x56, 0x5f, 0x58, 0x4d, 0x4a, 0x43, 0x44,
    0x19, 0x1e, 0x17, 0x10, 0x05, 0x02, 0x0b, 0x0c,
    0x21, 0x26, 0x2f, 0x28, 0x3d, 0x3a, 0x33, 0x34,
    0x4e, 0x49, 0x40, 0x47, 0x52, 0x55, 0x5c, 0x5b,
    0x76, 0x71, 0x78, 0x7f, 0x6a, 0x6d, 0x64, 0x63,
    0x3e, 0x39, 0x30, 0x37, 0x22, 0x25, 0x2c, 0x2b,
    0x06, 0x01, 0x08, 0x0f, 0x1a, 0x1d, 0x14, 0x13,
    0xae, 0xa9, 0xa0, 0xa7, 0xb2, 0xb5, 0xbc, 0xbb,
    0x96, 0x91, 0x98, 0x9f, 0x8a, 0x8d, 0x84, 0x83,
    0xde, 0xd9, 0xd0, 0xd7, 0xc2, 0xc5, 0xcc, 0xcb,
    0xe6, 0xe1, 0xe8, 0xef, 0xfa, 0xfd, 0xf4, 0xf3,
])


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = CRC8_TABLE[crc ^ b]
    return crc


class Command(IntEnum):
    GET_STATUS = 0xA1
    PRINT_INTENSITY = 0xA2
    EJECT_PAPER = 0xA3
    RETRACT_PAPER = 0xA4
    QUERY_COUNT = 0xA7
    PRINT = 0xA9
    PRINT_COMPLETE = 0xAA
    BATTERY_LEVEL = 0xAB
    CANCEL_PRINT = 0xAC
    PRINT_DATA_FLUSH = 0xAD
    GET_PRINT_TYPE = 0xB0
    GET_VERSION = 0xB1


PRINT_MODE_MONO = 0x0
PRINT_MODE_GRAY = 0x2


class MXW01Printer:
    """High-level client for the MXW01 cat printer over BLE."""

    def __init__(self, log=None):
        self.client: BleakClient | None = None
        self._responses: dict[int, asyncio.Future] = {}
        self._log = log or (lambda msg: None)
        self._io_lock = asyncio.Lock()
        self.address: str | None = None

    # ------------------------------------------------------------------ BLE
    async def scan(self, timeout: float = 10.0):
        self._log(f"Scanning for {DEVICE_NAME} ({timeout:.0f}s)...")
        device = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=timeout)
        if device is None:
            raise RuntimeError(f"{DEVICE_NAME} not found - is the printer powered on?")
        self._log(f"Found {device.name} at {device.address}")
        return device

    async def connect(self, timeout: float = 15.0):
        if self.client and self.client.is_connected:
            return
        device = await self.scan()
        self._log("Connecting to GATT server...")
        self.client = BleakClient(device, timeout=timeout)
        await self.client.connect()
        await self.client.start_notify(NOTIFY_CHAR_UUID, self._on_notify)
        self.address = device.address
        self._log("Connected and subscribed to notifications.")

    async def disconnect(self):
        if self.client and self.client.is_connected:
            try:
                await self.client.stop_notify(NOTIFY_CHAR_UUID)
            except Exception:
                pass
            await self.client.disconnect()
        self.client = None
        self.address = None
        self._responses.clear()

    @property
    def is_connected(self) -> bool:
        return bool(self.client and self.client.is_connected)

    # --------------------------------------------------------- notifications
    def _on_notify(self, _sender, data: bytearray):
        data = bytes(data)
        if len(data) < 8 or data[0] != 0x22 or data[1] != 0x21:
            return
        cmd = data[2]
        length = data[4] | (data[5] << 8)
        payload = data[6:6 + length]

        self._log_notification(cmd, payload)

        fut = self._responses.pop(cmd, None)
        if fut is not None and not fut.done():
            fut.set_result(payload)

    def _log_notification(self, cmd: int, payload: bytes):
        try:
            name = Command(cmd).name
        except ValueError:
            name = f"0x{cmd:02X}"
        hexdump = payload.hex(" ").upper()
        self._log(f"<- {name}: {hexdump}")

    # ---------------------------------------------------------------- frames
    @staticmethod
    def _make_command(cmd: int, data: bytes = b"") -> bytes:
        frame = bytearray([0x22, 0x21, cmd, 0x00, len(data) & 0xFF, (len(data) >> 8) & 0xFF])
        frame += data
        frame.append(crc8(data))
        frame.append(0xFF)
        return bytes(frame)

    async def _send(self, cmd: int, data: bytes = b"", wait: bool = True, timeout: float = 10.0):
        if not self.is_connected:
            raise RuntimeError("Printer is not connected")
        frame = self._make_command(cmd, data)
        async with self._io_lock:
            fut = None
            if wait:
                fut = asyncio.get_running_loop().create_future()
                self._responses[cmd] = fut
            await self.client.write_gatt_char(PRINT_CHAR_UUID, frame, response=False)
            if wait:
                try:
                    return await asyncio.wait_for(fut, timeout=timeout)
                finally:
                    self._responses.pop(cmd, None)

    # -------------------------------------------------------------- commands
    async def get_version(self):
        return await self._send(Command.GET_VERSION, b"\x00")

    async def get_status(self) -> dict:
        payload = await self._send(Command.GET_STATUS, b"\x00")
        status_ok = len(payload) > 6 and payload[6] == 0
        states = {0x0: "Standby", 0x1: "Printing", 0x2: "Feeding paper", 0x3: "Ejecting paper"}
        errors = {0x1: "No paper", 0x9: "No paper", 0x4: "Overheated", 0x8: "Low battery"}
        detail = states.get(payload[0], f"state 0x{payload[0]:02X}") if status_ok else errors.get(
            payload[7] if len(payload) > 7 else 0, "Unknown error")
        return {
            "ok": status_ok,
            "detail": detail,
            "battery": payload[3] if len(payload) > 3 else None,
            "temperature": payload[4] if len(payload) > 4 else None,
        }

    async def get_battery(self) -> int:
        payload = await self._send(Command.BATTERY_LEVEL, b"\x00")
        return payload[0]

    async def eject_paper(self, lines: int):
        await self._send(Command.EJECT_PAPER, lines.to_bytes(2, "little"), wait=False)

    async def retract_paper(self, lines: int):
        await self._send(Command.RETRACT_PAPER, lines.to_bytes(2, "little"), wait=False)

    async def cancel_print(self):
        await self._send(Command.CANCEL_PRINT, b"\x00", wait=False)

    # ---------------------------------------------------------------- print
    async def print_bitmap(self, packed: bytes, bytes_per_line: int,
                           mode: int = PRINT_MODE_MONO, intensity: int = 100,
                           progress=None, timeout: float = 120.0):
        """Send a packed bitmap and wait for the printer to finish."""
        if not self.is_connected:
            raise RuntimeError("Printer is not connected")
        intensity = max(0, min(100, intensity))
        line_count = len(packed) // bytes_per_line

        await self._send(Command.PRINT_INTENSITY, bytes([intensity]), wait=False)

        cmd_data = line_count.to_bytes(2, "little") + bytes([0x30, mode])
        await self._send(Command.PRINT, cmd_data)

        loop = asyncio.get_running_loop()
        done = loop.create_future()
        self._responses[Command.PRINT_COMPLETE] = done

        mtu = getattr(self.client, "mtu_size", 23) or 23
        chunk_size = max(20, mtu - 3)
        sent = 0
        try:
            for offset in range(0, len(packed), chunk_size):
                await self.client.write_gatt_char(DATA_CHAR_UUID, packed[offset:offset + chunk_size],
                                                  response=False)
                sent += len(packed[offset:offset + chunk_size])
                if progress:
                    progress(sent, len(packed))
                await asyncio.sleep(0.002)

            await self._send(Command.PRINT_DATA_FLUSH, b"\x00", wait=False)
            await asyncio.wait_for(done, timeout=timeout)
        finally:
            self._responses.pop(Command.PRINT_COMPLETE, None)
        return line_count
