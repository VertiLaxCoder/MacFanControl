"""
SMC (System Management Controller) interface for Apple hardware on Windows.

Tries two transports:

1. DeviceIoControl on \\\\.\\AppleSMC, for systems exposing an AppleSMC device.
2. Lubbo-style raw SMC I/O ports (0x300/0x304) via InpOutx64.dll/InpOut32.dll.

SMC parameter struct mirrors Apple's IOKit definition (AppleSMCFamily.kext).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys
import time
import threading
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Win32 constants & helpers
# ---------------------------------------------------------------------------

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = wt.HANDLE(-1).value

# Apple IOKit-style IOCTL (not used by CrystalBit's Windows driver).
IOCTL_APPLESMC_KEYDATA = 0x77E80004

# CrystalBit / Macs Fan Control AppleSMC.sys IOCTLs observed from the installed
# signed driver. METHOD_BUFFERED, FILE_DEVICE_UNKNOWN family.
IOCTL_CRYSTAL_READ_KEY = 0x00220000
IOCTL_CRYSTAL_WRITE_KEY = 0x00220004
IOCTL_CRYSTAL_GET_KEY_BY_INDEX = 0x00220008
IOCTL_CRYSTAL_GET_KEY_INFO = 0x0022000C
IOCTL_CRYSTAL_IS_OPEN = 0x00220020

DEVICE_PATH = r"\\.\AppleSMC"
APPLESMC_SERVICE = "AppleSMC"

SC_MANAGER_CONNECT = 0x0001
SERVICE_START = 0x0010
ERROR_SERVICE_ALREADY_RUNNING = 1056
SMC_OPEN_LOCK = threading.Lock()

# Lubbo/Linux applesmc raw I/O-port protocol.
APPLESMC_DATA_PORT = 0x300
APPLESMC_CMD_PORT = 0x304
APPLESMC_STATUS_MASK = 0x0F
APPLESMC_READ_CMD = 0x10
APPLESMC_WRITE_CMD = 0x11
APPLESMC_MAX_DATA_LENGTH = 32
APPLESMC_MIN_WAIT = 0x40
APPLESMC_MAX_WAIT = 0x8000

FAN_MIN_SANE_RPM = 1200.0
FAN_MAX_SANE_RPM = 7500.0

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

CreateFileW = kernel32.CreateFileW
CreateFileW.argtypes = [
    wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p,
    wt.DWORD, wt.DWORD, wt.HANDLE,
]
CreateFileW.restype = wt.HANDLE

CloseHandle = kernel32.CloseHandle
CloseHandle.argtypes = [wt.HANDLE]
CloseHandle.restype = wt.BOOL

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

OpenSCManagerW = advapi32.OpenSCManagerW
OpenSCManagerW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]
OpenSCManagerW.restype = wt.HANDLE

OpenServiceW = advapi32.OpenServiceW
OpenServiceW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.DWORD]
OpenServiceW.restype = wt.HANDLE

StartServiceW = advapi32.StartServiceW
StartServiceW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p]
StartServiceW.restype = wt.BOOL

DeviceIoControl = kernel32.DeviceIoControl
DeviceIoControl.argtypes = [
    wt.HANDLE, wt.DWORD,
    ctypes.c_void_p, wt.DWORD,
    ctypes.c_void_p, wt.DWORD,
    ctypes.POINTER(wt.DWORD), ctypes.c_void_p,
]
DeviceIoControl.restype = wt.BOOL

# ---------------------------------------------------------------------------
# SMCParamStruct (matches Apple's layout, total 80 bytes)
# ---------------------------------------------------------------------------

class _SMCVersion(ctypes.Structure):
    # 6 bytes, alignment 2 (matches Apple's natural alignment).
    _fields_ = [
        ("major",    ctypes.c_uint8),
        ("minor",    ctypes.c_uint8),
        ("build",    ctypes.c_uint8),
        ("reserved", ctypes.c_uint8),
        ("release",  ctypes.c_uint16),
    ]


class _SMCPLimitData(ctypes.Structure):
    # 16 bytes, alignment 4.
    _fields_ = [
        ("version",   ctypes.c_uint16),
        ("length",    ctypes.c_uint16),
        ("cpuPLimit", ctypes.c_uint32),
        ("gpuPLimit", ctypes.c_uint32),
        ("memPLimit", ctypes.c_uint32),
    ]


class _SMCKeyInfoData(ctypes.Structure):
    # 12 bytes (uint32 + uint32 + uint8 + 3-byte trailing pad).
    _fields_ = [
        ("dataSize",       ctypes.c_uint32),
        ("dataType",       ctypes.c_uint32),
        ("dataAttributes", ctypes.c_uint8),
    ]


class SMCParamStruct(ctypes.Structure):
    """Matches Apple's SMCParamStruct (IOKit) at 80 bytes with natural alignment."""
    _fields_ = [
        ("key",       ctypes.c_uint32),       # offset  0
        ("vers",      _SMCVersion),           # offset  4 (size 6)
        ("_pad0",     ctypes.c_uint8 * 2),    # offset 10, align pLimit to 4
        ("pLimit",    _SMCPLimitData),        # offset 12 (size 16)
        ("keyInfo",   _SMCKeyInfoData),       # offset 28 (size 12)
        ("result",    ctypes.c_uint8),        # offset 40
        ("status",    ctypes.c_uint8),        # offset 41
        ("data8",     ctypes.c_uint8),        # offset 42
        ("_pad1",     ctypes.c_uint8),        # offset 43, align data32 to 4
        ("data32",    ctypes.c_uint32),       # offset 44
        ("bytes",     ctypes.c_uint8 * 32),   # offset 48
    ]                                          # total  80 bytes


# SMC commands (passed in data8)
SMC_CMD_READ_BYTES   = 5
SMC_CMD_WRITE_BYTES  = 6
SMC_CMD_READ_KEYINFO = 9


def _fourcc(s: str) -> int:
    """'F0Ac' -> 0x46304163 (big-endian FourCC)."""
    if len(s) != 4:
        raise ValueError(f"SMC key must be 4 chars, got {s!r}")
    return struct.unpack(">I", s.encode("ascii"))[0]


def _fourcc_to_str(v: int) -> str:
    return struct.pack(">I", v).decode("ascii", errors="replace")


# ---------------------------------------------------------------------------
# Type decoders
# ---------------------------------------------------------------------------

def decode(data: bytes, dtype: str) -> float | int | str:
    """Decode raw SMC bytes given a 4-char SMC type tag."""
    if dtype == "ui8 " or dtype == "ui8\x00":
        return data[0]
    if dtype == "ui16":
        return struct.unpack(">H", data[:2])[0]
    if dtype == "ui32":
        return struct.unpack(">I", data[:4])[0]
    if dtype == "si8 ":
        return struct.unpack(">b", data[:1])[0]
    if dtype == "si16":
        return struct.unpack(">h", data[:2])[0]
    if dtype == "flag":
        return bool(data[0])
    if dtype == "fpe2":  # unsigned 14.2 fixed-point (fan RPM)
        raw = struct.unpack(">H", data[:2])[0]
        return raw / 4.0
    if dtype == "sp78":  # signed 8.8 fixed-point (temperature °C)
        raw = struct.unpack(">h", data[:2])[0]
        return raw / 256.0
    if dtype.startswith("flt"):
        return struct.unpack("<f", data[:4])[0]
    if dtype.startswith("ch8"):
        return data.split(b"\x00", 1)[0].decode("ascii", errors="replace")
    return data.hex()


def encode_fpe2(rpm: float) -> bytes:
    """Encode an RPM value into fpe2 (big-endian 14.2 fixed-point)."""
    raw = max(0, min(int(round(rpm * 4)), 0xFFFF))
    return struct.pack(">H", raw)


# ---------------------------------------------------------------------------
# SMC client
# ---------------------------------------------------------------------------

@dataclass
class KeyInfo:
    size: int
    type: str
    attrs: int


class SMCError(RuntimeError):
    pass


def _log(message: str) -> None:
    try:
        log_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MacFanControl"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "app.log").open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S "))
            f.write(message)
            f.write("\n")
    except Exception:
        pass


def _try_start_driver_service(name: str) -> str | None:
    """Best-effort start for an installed kernel driver service."""
    scm = OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return f"OpenSCManager failed (Win32 error {ctypes.get_last_error()})"
    try:
        svc = OpenServiceW(scm, name, SERVICE_START)
        if not svc:
            return f"OpenService({name}) failed (Win32 error {ctypes.get_last_error()})"
        try:
            if StartServiceW(svc, 0, None):
                return None
            err = ctypes.get_last_error()
            if err == ERROR_SERVICE_ALREADY_RUNNING:
                return None
            return f"StartService({name}) failed (Win32 error {err})"
        finally:
            CloseHandle(svc)
    finally:
        CloseHandle(scm)


def _base_dir() -> Path:
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def _known_key_info(key: str) -> KeyInfo:
    """Best-effort key metadata for the raw-port backend.

    Raw SMC ports do not expose the IOKit-style key-info command used by
    AppleSMC.sys, so this mirrors the public Linux/Lubbo key table.
    """
    if key == "FNum":
        return KeyInfo(size=1, type="ui8 ", attrs=0)
    if len(key) == 4 and key.startswith("F") and key[1].isdigit():
        if key[2:] in {"Ac", "Mn", "Mx", "Sf", "Tg"}:
            return KeyInfo(size=2, type="fpe2", attrs=0)
        if key[2:] == "Md":
            return KeyInfo(size=1, type="ui8 ", attrs=0)
        if key[2:] == "ID":
            return KeyInfo(size=16, type="ch8*", attrs=0)
    if key.startswith("T"):
        return KeyInfo(size=2, type="sp78", attrs=0)
    # Most SMC tools assume 2-byte reads for unknown numeric keys.
    return KeyInfo(size=2, type="ui16", attrs=0)


def _crystal_key_info(key: str) -> KeyInfo:
    if key == "FNum":
        return KeyInfo(size=1, type="ui8 ", attrs=0)
    if len(key) == 4 and key.startswith("F") and key[1].isdigit():
        # CrystalBit's driver exposes most fan RPM keys as little-endian float32.
        if key[2:] in {"Ac", "Mn", "Mx", "Tg"}:
            return KeyInfo(size=4, type="flt ", attrs=0)
        if key[2:] == "Sf":
            return KeyInfo(size=2, type="fpe2", attrs=0)
        if key[2:] == "Md":
            return KeyInfo(size=1, type="ui8 ", attrs=0)
    if key.startswith("T"):
        return KeyInfo(size=2, type="sp78", attrs=0)
    return _known_key_info(key)


def _is_fan_fpe2_key(key: str) -> bool:
    return (
        len(key) == 4
        and key.startswith("F")
        and key[1].isdigit()
        and key[2:] in {"Ac", "Mn", "Mx", "Sf", "Tg"}
    )


def _sane_fan_min(value: float | int | None) -> float:
    try:
        rpm = float(value or 0.0)
    except (TypeError, ValueError):
        rpm = 0.0
    if rpm < 500.0 or rpm > FAN_MAX_SANE_RPM:
        return FAN_MIN_SANE_RPM
    return rpm


class _InpOutPortTransport:
    """Raw Apple SMC port transport using Highrez InpOut.

    This is the same public approach used by older Boot Camp fan-control tools
    such as Lubbo's MacBook Pro Fan Control: load InpOut, talk to ports
    0x300/0x304, and issue standard SMC read/write commands.
    """

    def __init__(self) -> None:
        self._dll = None

    def open(self) -> None:
        dll_name = "inpoutx64.dll" if sys.maxsize > 2**32 else "inpout32.dll"
        candidates = [
            _base_dir() / "drivers" / dll_name,
            _base_dir() / dll_name,
            Path.cwd() / "drivers" / dll_name,
            Path.cwd() / dll_name,
        ]

        errors: list[str] = []
        for candidate in candidates:
            if not candidate.exists():
                continue
            try:
                dll = ctypes.WinDLL(str(candidate), use_last_error=True)
                dll.Inp32.argtypes = [ctypes.c_short]
                dll.Inp32.restype = ctypes.c_short
                dll.Out32.argtypes = [ctypes.c_short, ctypes.c_short]
                dll.Out32.restype = None
                dll.IsInpOutDriverOpen.argtypes = []
                dll.IsInpOutDriverOpen.restype = wt.BOOL
                if not dll.IsInpOutDriverOpen():
                    raise SMCError(
                        f"{candidate.name} loaded, but the InpOut driver is not open. "
                        "Run as Administrator; Secure Boot may block this legacy driver."
                    )
                self._dll = dll
                return
            except OSError as e:
                errors.append(f"{candidate}: {e}")
            except SMCError as e:
                errors.append(str(e))

        searched = ", ".join(str(p) for p in candidates)
        detail = "; ".join(errors) if errors else "DLL not found"
        raise SMCError(f"Raw-port backend unavailable ({detail}). Searched: {searched}")

    def close(self) -> None:
        self._dll = None

    def _inp(self, port: int) -> int:
        if not self._dll:
            raise SMCError("InpOut transport is not open")
        return int(self._dll.Inp32(port)) & 0xFF

    def _out(self, port: int, value: int) -> None:
        if not self._dll:
            raise SMCError("InpOut transport is not open")
        self._dll.Out32(port, value & 0xFF)

    def _wait_status(self, value: int) -> None:
        value &= APPLESMC_STATUS_MASK
        delay = APPLESMC_MIN_WAIT
        while delay < APPLESMC_MAX_WAIT:
            # Linux applesmc uses microsecond delays here. Millisecond sleeps
            # make every failed key take seconds and freeze startup probing.
            time.sleep(delay / 1_000_000.0)
            if (self._inp(APPLESMC_CMD_PORT) & APPLESMC_STATUS_MASK) == value:
                return
            delay <<= 1
        status = self._inp(APPLESMC_CMD_PORT) & APPLESMC_STATUS_MASK
        raise SMCError(f"SMC status wait failed: wanted 0x{value:02X}, got 0x{status:02X}")

    def _send_command(self, command: int) -> None:
        delay = APPLESMC_MIN_WAIT
        while delay < APPLESMC_MAX_WAIT:
            self._out(APPLESMC_CMD_PORT, command)
            time.sleep(delay / 1_000_000.0)
            if (self._inp(APPLESMC_CMD_PORT) & APPLESMC_STATUS_MASK) == 0x0C:
                return
            delay <<= 1
        status = self._inp(APPLESMC_CMD_PORT) & APPLESMC_STATUS_MASK
        raise SMCError(f"SMC command 0x{command:02X} failed; status=0x{status:02X}")

    def read_key(self, key: str, size: int) -> bytes:
        if size > APPLESMC_MAX_DATA_LENGTH:
            raise SMCError(f"cannot read more than {APPLESMC_MAX_DATA_LENGTH} bytes")
        self._send_command(APPLESMC_READ_CMD)
        for ch in key.encode("ascii"):
            self._out(APPLESMC_DATA_PORT, ch)
            self._wait_status(0x04)
        self._out(APPLESMC_DATA_PORT, size)

        data = bytearray()
        for _ in range(size):
            self._wait_status(0x05)
            data.append(self._inp(APPLESMC_DATA_PORT))
        return bytes(data)

    def write_key(self, key: str, data: bytes) -> None:
        if len(data) > APPLESMC_MAX_DATA_LENGTH:
            raise SMCError(f"cannot write more than {APPLESMC_MAX_DATA_LENGTH} bytes")
        self._send_command(APPLESMC_WRITE_CMD)
        for ch in key.encode("ascii"):
            self._out(APPLESMC_DATA_PORT, ch)
            self._wait_status(0x04)
        self._out(APPLESMC_DATA_PORT, len(data))
        for b in data:
            self._wait_status(0x04)
            self._out(APPLESMC_DATA_PORT, b)


class SMC:
    """Lightweight SMC client with AppleSMC-device and raw-port backends."""

    def __init__(self) -> None:
        self._handle: int | None = None
        self._port: _InpOutPortTransport | None = None
        self._backend = "closed"
        self._crystal_driver = False
        self._open_errors: list[str] = []
        self._original_min: dict[int, float] = {}
        self._forced: dict[int, bool] = {}
        self._target_rpm: dict[int, float] = {}

    # -- lifecycle ------------------------------------------------------

    def open(self) -> None:
        with SMC_OPEN_LOCK:
            self._open()

    def _open(self) -> None:
        self._open_errors.clear()
        _log("SMC open started")
        start_error = _try_start_driver_service(APPLESMC_SERVICE)
        if start_error:
            self._open_errors.append(start_error)
            _log(start_error)

        h = CreateFileW(
            DEVICE_PATH,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if h != INVALID_HANDLE_VALUE and h != 0:
            self._handle = h
            self._backend = "AppleSMC device"
            _log(f"Opened {DEVICE_PATH}; validating with FNum read")
            try:
                self._crystal_driver = True
                self.read("FNum")
            except SMCError as e:
                self._crystal_driver = False
                self.close()
                self._open_errors.append(f"{DEVICE_PATH} opened, but validation read failed: {e}")
                _log(self._open_errors[-1])
            else:
                _log("AppleSMC Crystal driver validation read succeeded")
                return

        err = ctypes.get_last_error()
        if not any(DEVICE_PATH in item for item in self._open_errors):
            self._open_errors.append(f"{DEVICE_PATH}: Win32 error {err}")
            _log(self._open_errors[-1])

        # Fallback: public Lubbo-style raw SMC ports via InpOut.
        try:
            self._port = _InpOutPortTransport()
            self._port.open()
            # Opening InpOut only proves the helper driver loaded. On newer
            # Macs/T2 systems the legacy SMC I/O ports may still be unusable,
            # so require a real SMC read before declaring this backend live.
            try:
                self._port.read_key("FNum", 1)
            except SMCError as e:
                self._port.close()
                self._port = None
                raise SMCError(f"raw-port backend opened, but SMC read failed: {e}")
            self._backend = "raw SMC ports via InpOut"
            _log("Raw-port backend validation read succeeded")
            return
        except SMCError as e:
            self._open_errors.append(str(e))
            _log(str(e))
            err = ctypes.get_last_error()
            raise SMCError(
                "Cannot open Apple SMC. Tried: "
                + " | ".join(self._open_errors)
            )

    def close(self) -> None:
        if self._handle:
            CloseHandle(self._handle)
            self._handle = None
        self._crystal_driver = False
        if self._port:
            self._port.close()
            self._port = None
        self._backend = "closed"

    def __enter__(self) -> "SMC":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def backend(self) -> str:
        return self._backend

    # -- low-level call -------------------------------------------------

    def _call(self, p: SMCParamStruct) -> SMCParamStruct:
        if not self._handle:
            raise SMCError("SMC handle is not open")
        out = SMCParamStruct()
        returned = wt.DWORD(0)
        ok = DeviceIoControl(
            self._handle,
            IOCTL_APPLESMC_KEYDATA,
            ctypes.byref(p), ctypes.sizeof(p),
            ctypes.byref(out), ctypes.sizeof(out),
            ctypes.byref(returned),
            None,
        )
        if not ok:
            err = ctypes.get_last_error()
            _log(
                f"DeviceIoControl failed: ioctl=0x{IOCTL_APPLESMC_KEYDATA:08X}, "
                f"key={_fourcc_to_str(p.key)!r}, data8={p.data8}, "
                f"returned={returned.value}, win32={err}"
            )
            raise SMCError(f"DeviceIoControl failed (Win32 error {err})")
        if out.result != 0:
            _log(
                f"SMC result error: key={_fourcc_to_str(p.key)!r}, "
                f"data8={p.data8}, result=0x{out.result:02X}, "
                f"status=0x{out.status:02X}, returned={returned.value}"
            )
            raise SMCError(
                f"SMC returned error 0x{out.result:02X} for key "
                f"{_fourcc_to_str(p.key)!r}"
            )
        return out

    def _device_io(self, ioctl: int, in_bytes: bytes, out_size: int) -> bytes:
        if not self._handle:
            raise SMCError("SMC handle is not open")

        in_buf = ctypes.create_string_buffer(in_bytes, max(len(in_bytes), 1))
        out_buf = ctypes.create_string_buffer(out_size)
        returned = wt.DWORD(0)
        ok = DeviceIoControl(
            self._handle,
            ioctl,
            ctypes.byref(in_buf), len(in_bytes),
            ctypes.byref(out_buf), out_size,
            ctypes.byref(returned),
            None,
        )
        if not ok:
            err = ctypes.get_last_error()
            _log(
                f"DeviceIoControl failed: ioctl=0x{ioctl:08X}, "
                f"in={in_bytes.hex(' ')}, out_size={out_size}, "
                f"returned={returned.value}, win32={err}"
            )
            raise SMCError(f"DeviceIoControl failed (Win32 error {err})")
        return bytes(out_buf.raw[: returned.value])

    def _crystal_read_raw(self, key: str, size: int) -> bytes:
        # Driver expects key bytes followed by requested length. It returns the
        # raw SMC payload; output buffer must be at least 32 bytes.
        request = key.encode("ascii") + bytes([size & 0xFF])
        data = self._device_io(IOCTL_CRYSTAL_READ_KEY, request, APPLESMC_MAX_DATA_LENGTH)
        if len(data) < size:
            raise SMCError(f"short read for {key}: {len(data)} < {size}")
        value = data[:size]
        return value

    def _crystal_write_raw(self, key: str, data: bytes) -> None:
        # Writes to the Crystal driver expect the SMC-native payload order.
        # Do NOT mirror the read normalization here. Reversing writes produced
        # unsafe low fan minimums (e.g. 1200 RPM 12 c0 became c0 12).
        payload = data
        request = key.encode("ascii") + bytes([len(payload) & 0xFF]) + payload
        _log(f"Crystal write: key={key}, data={data.hex(' ')}, payload={payload.hex(' ')}")
        self._device_io(IOCTL_CRYSTAL_WRITE_KEY, request, 1)

    def _try_write_raw(self, key: str, data: bytes) -> str | None:
        try:
            self.write_raw(key, data)
            return None
        except SMCError as e:
            msg = f"write {key} failed: {e}"
            _log(msg)
            return msg

    # -- public API -----------------------------------------------------

    def key_info(self, key: str) -> KeyInfo:
        if self._crystal_driver:
            return _crystal_key_info(key)

        if self._port:
            return _known_key_info(key)

        p = SMCParamStruct()
        p.key = _fourcc(key)
        p.data8 = SMC_CMD_READ_KEYINFO
        out = self._call(p)
        return KeyInfo(
            size=out.keyInfo.dataSize,
            type=_fourcc_to_str(out.keyInfo.dataType),
            attrs=out.keyInfo.dataAttributes,
        )

    def read_raw(self, key: str) -> tuple[bytes, KeyInfo]:
        info = self.key_info(key)
        if self._crystal_driver:
            return self._crystal_read_raw(key, info.size), info

        if self._port:
            return self._port.read_key(key, info.size), info

        p = SMCParamStruct()
        p.key = _fourcc(key)
        p.keyInfo.dataSize = info.size
        p.keyInfo.dataType = struct.unpack(">I", info.type.encode("ascii"))[0]
        p.keyInfo.dataAttributes = info.attrs
        p.data8 = SMC_CMD_READ_BYTES
        out = self._call(p)
        data = bytes(out.bytes[: info.size])
        return data, info

    def read(self, key: str):
        data, info = self.read_raw(key)
        return decode(data, info.type)

    def write_raw(self, key: str, data: bytes) -> None:
        info = self.key_info(key)
        if len(data) > info.size:
            raise SMCError(f"data too large for key {key}: {len(data)} > {info.size}")
        if self._crystal_driver:
            self._crystal_write_raw(key, data)
            return

        if self._port:
            self._port.write_key(key, data)
            return

        p = SMCParamStruct()
        p.key = _fourcc(key)
        p.keyInfo.dataSize = info.size
        p.keyInfo.dataType = struct.unpack(">I", info.type.encode("ascii"))[0]
        p.keyInfo.dataAttributes = info.attrs
        p.data8 = SMC_CMD_WRITE_BYTES
        for i, b in enumerate(data):
            p.bytes[i] = b
        self._call(p)

    # -- convenience: fans ---------------------------------------------

    def fan_count(self) -> int:
        count = 0
        try:
            count = int(self.read("FNum"))
        except SMCError:
            count = 0
        if 0 < count <= 8:
            return count

        # Some Boot Camp/raw-port setups return 0 for FNum even though fan keys
        # are readable. Probe the fan key families directly, like older tools do.
        probed = 0
        for idx in range(8):
            try:
                actual = float(self.read(f"F{idx}Ac"))
                minimum = float(self.read(f"F{idx}Mn"))
                maximum = float(self.read(f"F{idx}Mx"))
            except SMCError:
                continue
            looks_real = (
                500 <= minimum <= 5000
                and 1000 <= maximum <= 10000
                and maximum > minimum
                and 0 <= actual <= maximum + 500
            )
            if looks_real:
                probed = idx + 1
                self._original_min.setdefault(idx, minimum)
            elif idx == 0:
                # Keep scanning: some machines may expose only a later index.
                continue
            else:
                break
        return probed

    def fan_probe_report(self, max_fans: int = 4) -> list[dict[str, str]]:
        """Read common fan keys and return display-friendly diagnostics."""
        keys = ["FNum"]
        for idx in range(max_fans):
            keys.extend(
                [
                    f"F{idx}Ac",
                    f"F{idx}Mn",
                    f"F{idx}Mx",
                    f"F{idx}Sf",
                    f"F{idx}Tg",
                ]
            )

        rows: list[dict[str, str]] = []
        for key in keys:
            try:
                raw, info = self.read_raw(key)
                value = decode(raw, info.type)
                rows.append(
                    {
                        "key": key,
                        "type": info.type,
                        "raw": raw.hex(" "),
                        "value": f"{value}",
                    }
                )
            except Exception as e:
                rows.append(
                    {
                        "key": key,
                        "type": "-",
                        "raw": "-",
                        "value": f"ERR: {e}",
                    }
                )
        return rows

    def fan_info(self, idx: int) -> dict:
        def safe(key, default=None):
            try:
                return self.read(key)
            except SMCError:
                return default
        info = {
            "index":   idx,
            "actual":  safe(f"F{idx}Ac", 0.0),
            "min":     safe(f"F{idx}Mn", 0.0),
            "max":     safe(f"F{idx}Mx", 6500.0),
            "target":  safe(f"F{idx}Tg", 0.0),
            "safe":    safe(f"F{idx}Sf", 0.0),
            "mode":    safe(f"F{idx}Md", 0),
        }
        if self._crystal_driver or self._port:
            # Windows fan tools control speed by temporarily raising F<n>Mn.
            # Keep the original min as the UI lower bound and treat the current
            # SMC min as the manual target.
            current_min = float(info["min"] or 0.0)
            sane_min = _sane_fan_min(current_min)
            if idx not in self._original_min:
                self._original_min[idx] = sane_min
            info["target"] = self._target_rpm.get(idx, current_min)
            info["min"] = self._original_min.get(idx, sane_min)
            info["mode"] = 1 if self._forced.get(idx, False) else 0
        return info

    def set_fan_mode(self, idx: int, forced: bool) -> None:
        """0 = auto (SMC controls), 1 = forced (we control)."""
        if self._crystal_driver:
            self._forced[idx] = forced
            errors: list[str] = []
            if forced:
                err = self._try_write_raw(f"F{idx}Md", b"\x01")
                if err:
                    errors.append(err)
            else:
                self._target_rpm.pop(idx, None)
                err = self._try_write_raw(f"F{idx}Md", b"\x00")
                if err:
                    errors.append(err)
            if errors:
                raise SMCError("; ".join(errors))
            return

        if self._port:
            self._forced[idx] = forced
            if not forced and idx in self._original_min:
                self.write_raw(f"F{idx}Mn", encode_fpe2(self._original_min[idx]))
            return
        self.write_raw(f"F{idx}Md", bytes([1 if forced else 0]))

    def set_fan_target(self, idx: int, rpm: float) -> None:
        if self._crystal_driver:
            if idx not in self._original_min:
                self._original_min[idx] = _sane_fan_min(self.read(f"F{idx}Mn"))
            # UI normal mode stops at 6500; emergency override can request up
            # to this backend hard cap.
            max_rpm = FAN_MAX_SANE_RPM
            rpm = max(_sane_fan_min(self._original_min.get(idx)), min(float(rpm), max_rpm))
            self._forced[idx] = True
            data = struct.pack("<f", rpm)
            self._target_rpm[idx] = rpm
            errors = [
                e
                for e in (
                    self._try_write_raw(f"F{idx}Md", b"\x01"),
                    self._try_write_raw(f"F{idx}Tg", data),
                )
                if e
            ]
            if errors:
                raise SMCError("; ".join(errors))
            return

        if self._port:
            if idx not in self._original_min:
                self._original_min[idx] = _sane_fan_min(self.read(f"F{idx}Mn"))
            rpm = max(_sane_fan_min(self._original_min.get(idx)), float(rpm))
            self._forced[idx] = True
            self.write_raw(f"F{idx}Mn", encode_fpe2(rpm))
            return
        self.write_raw(f"F{idx}Tg", encode_fpe2(rpm))

    # -- convenience: temperatures -------------------------------------

    # Common SMC temperature keys on MacBook Pro models. Not all keys exist
    # on every machine — we filter out missing ones at runtime.
    KNOWN_TEMP_KEYS: tuple[tuple[str, str], ...] = (
        ("TC0P", "CPU Proximity"),
        ("TC0H", "CPU Heatsink"),
        ("TC0D", "CPU Die"),
        ("TC0E", "CPU Core/PECI 0"),
        ("TC0F", "CPU Core/PECI 1"),
        ("TCXC", "CPU PECI Control"),
        ("TG0P", "GPU Proximity"),
        ("TG0D", "GPU Die"),
        ("TG0H", "GPU Heatsink"),
        ("TM0P", "Memory Proximity"),
        ("Ts0S", "Skin"),
        ("Ts0P", "Palm Rest"),
        ("TA0P", "Ambient"),
        ("TB0T", "Battery"),
        ("TB1T", "Battery 1"),
        ("TB2T", "Battery 2"),
        ("TN0P", "Platform Controller"),
        ("Th0H", "Heatpipe"),
        ("TW0P", "Wireless"),
    )

    def discover_temps(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for key, label in self.KNOWN_TEMP_KEYS:
            try:
                v = self.read(key)
                if isinstance(v, (int, float)) and 0 < v < 115:
                    found.append((key, label))
            except SMCError:
                continue
        return found
