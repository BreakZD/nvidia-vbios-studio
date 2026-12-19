"""Pure ctypes loader for System32\\nvapi64.dll (read-only VBIOS image & PCI identifier queries)."""

from __future__ import annotations

import ctypes
import hashlib
import os
from typing import Any

from .i18n import tr

# NvAPI QueryInterface IDs
_NVAPI_INITIALIZE = 0x0150E828
_NVAPI_UNLOAD = 0xD22BDD7E
_NVAPI_GET_ERROR_MESSAGE = 0x6C2D048C
_NVAPI_ENUM_PHYSICAL_GPUS = 0xE5AC921F
_NVAPI_SYS_GET_PHYSICAL_GPUS = 0xD3B24D2D
_NVAPI_GPU_GET_BUS_ID = 0x1BE0B8E5
_NVAPI_GPU_GET_BUS_SLOT_ID = 0x2A0A350F
_NVAPI_GPU_GET_PCI_IDENTIFIERS = 0x2DDFB66E
_NVAPI_GPU_GET_VBIOS_IMAGE = 0xFC13EE11

NVAPI_OK = 0
NVAPI_NO_IMPLEMENTATION = -3
NVAPI_MAX_PHYSICAL_GPUS = 64

# NV_GPU_VBIOS_IMAGE v2 / v1 constants
NV_GPU_VBIOS_IMAGE_VERSION = 0x00020010
NV_GPU_VBIOS_IMAGE_VERSION_V1 = 0x00010010
NV_GPU_VBIOS_IMAGE_MAX_SIZE = 0xFA000
_V2_FALLBACK_BUFFER_SIZES: tuple[int, ...] = (0x200000, 0x100000, 0x80000, 0x40000, 0x20000)
_V1_FALLBACK_BUFFER_SIZES: tuple[int, ...] = (0xFA000, 0x80000, 0x40000)


class NvApiError(RuntimeError):
    """Raised when nvapi64.dll cannot be loaded or an NvAPI call fails."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class _NvGpuVbiosImage(ctypes.Structure):
    """x64 layout (16 bytes): version (u32), size (u32), buffer (void*)."""

    _fields_ = [
        ("version", ctypes.c_uint32),
        ("size", ctypes.c_uint32),
        ("buffer", ctypes.c_void_p),
    ]


class _NvApiSession:
    """Thread-safe lazy singleton wrapper around System32\\nvapi64.dll."""

    def __init__(self) -> None:
        self._dll: ctypes.CDLL | None = None
        self._qi: Any = None
        self._initialized = False
        self._funcs: dict[int, Any] = {}

    @staticmethod
    def dll_path() -> str:
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        return os.path.join(system_root, "System32", "nvapi64.dll")

    def _load(self) -> None:
        if self._dll is not None:
            return
        if os.name != "nt":
            raise NvApiError(tr("nvapi.windows_only"))
        path = self.dll_path()
        if not os.path.isfile(path):
            raise NvApiError(tr("nvapi.dll_missing", path=path))
        try:
            dll = ctypes.CDLL(path)
        except OSError as exc:
            raise NvApiError(tr("nvapi.dll_load_failed", path=path, exc=exc)) from exc

        try:
            qi = dll.nvapi_QueryInterface
        except AttributeError as exc:
            raise NvApiError(tr("nvapi.query_missing")) from exc
        qi.argtypes = [ctypes.c_uint32]
        qi.restype = ctypes.c_void_p

        self._dll = dll
        self._qi = qi

    def _resolve(self, func_id: int, argtypes: list[Any], restype: Any = ctypes.c_int32) -> Any:
        if func_id in self._funcs:
            return self._funcs[func_id]
        self._load()
        addr = self._qi(func_id)
        if not addr:
            return None
        proto = ctypes.CFUNCTYPE(restype, *argtypes)
        fn = proto(addr)
        self._funcs[func_id] = fn
        return fn

    def ensure_initialized(self) -> None:
        if self._initialized:
            return
        fn = self._resolve(_NVAPI_INITIALIZE, [])
        if fn is None:
            raise NvApiError(tr("nvapi.init_missing"), NVAPI_NO_IMPLEMENTATION)
        status = int(fn())
        if status != NVAPI_OK:
            raise NvApiError(
                tr("nvapi.init_failed", status=status, msg=self.error_message(status)),
                status,
            )
        self._initialized = True

    def unload(self) -> None:
        if not self._initialized:
            return
        fn = self._resolve(_NVAPI_UNLOAD, [])
        if fn is not None:
            try:
                fn()
            except Exception:
                pass
        self._initialized = False

    def error_message(self, status: int) -> str:
        if status == NVAPI_NO_IMPLEMENTATION:
            return tr("nvapi.no_impl")
        fn = self._resolve(_NVAPI_GET_ERROR_MESSAGE, [ctypes.c_int32, ctypes.c_char_p])
        if fn is None:
            return f"NvAPI error {status}"
        buf = ctypes.create_string_buffer(64)
        try:
            rc = int(fn(status, buf))
            if rc == NVAPI_OK:
                return buf.value.decode("utf-8", errors="replace")
        except Exception:
            pass
        return f"NvAPI error {status}"

    def _get_physical_handles(self) -> list[int]:
        self.ensure_initialized()
        handles_arr = (ctypes.c_void_p * NVAPI_MAX_PHYSICAL_GPUS)()
        count = ctypes.c_uint32(0)

        enum_fn = self._resolve(
            _NVAPI_ENUM_PHYSICAL_GPUS,
            [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)],
        )
        if enum_fn is not None:
            status = int(enum_fn(handles_arr, ctypes.byref(count)))
            if status == NVAPI_OK:
                return [int(handles_arr[i]) for i in range(count.value) if handles_arr[i]]

        sys_fn = self._resolve(
            _NVAPI_SYS_GET_PHYSICAL_GPUS,
            [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)],
        )
        if sys_fn is not None:
            status = int(sys_fn(handles_arr, ctypes.byref(count)))
            if status == NVAPI_OK:
                return [int(handles_arr[i]) for i in range(count.value) if handles_arr[i]]
            raise NvApiError(
                tr("nvapi.enum_failed", status=status, msg=self.error_message(status)),
                status,
            )

        raise NvApiError(tr("nvapi.enum_missing"), NVAPI_NO_IMPLEMENTATION)

    def _get_gpu_info(self, handle: int) -> dict[str, Any]:
        h = ctypes.c_void_p(handle)
        bus_id: int | None = None
        bus_slot_id: int | None = None
        vendor_id: int | None = None
        device_id: int | None = None
        subsystem_id: int | None = None
        revision_id: int | None = None
        ext_device_id: int | None = None

        bus_fn = self._resolve(
            _NVAPI_GPU_GET_BUS_ID,
            [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)],
        )
        if bus_fn is not None:
            val = ctypes.c_uint32(0)
            if int(bus_fn(h, ctypes.byref(val))) == NVAPI_OK:
                bus_id = int(val.value)

        slot_fn = self._resolve(
            _NVAPI_GPU_GET_BUS_SLOT_ID,
            [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)],
        )
        if slot_fn is not None:
            val = ctypes.c_uint32(0)
            if int(slot_fn(h, ctypes.byref(val))) == NVAPI_OK:
                bus_slot_id = int(val.value)

        pci_fn = self._resolve(
            _NVAPI_GPU_GET_PCI_IDENTIFIERS,
            [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
            ],
        )
        if pci_fn is not None:
            dev_v = ctypes.c_uint32(0)
            sub_v = ctypes.c_uint32(0)
            rev_v = ctypes.c_uint32(0)
            ext_v = ctypes.c_uint32(0)
            if int(pci_fn(h, ctypes.byref(dev_v), ctypes.byref(sub_v), ctypes.byref(rev_v), ctypes.byref(ext_v))) == NVAPI_OK:
                vendor_id = int(dev_v.value & 0xFFFF)
                device_id = int((dev_v.value >> 16) & 0xFFFF)
                subsystem_id = int(sub_v.value)
                revision_id = int(rev_v.value)
                ext_device_id = int(ext_v.value)

        return {
            "handle": handle,
            "bus_id": bus_id,
            "bus_slot_id": bus_slot_id,
            "vendor_id": vendor_id,
            "device_id": device_id,
            "subsystem_id": subsystem_id,
            "revision_id": revision_id,
            "ext_device_id": ext_device_id,
            "pci_id": (
                f"{vendor_id:04x}:{device_id:04x}"
                if vendor_id is not None and device_id is not None
                else None
            ),
        }

    def enumerate_gpus(self) -> list[dict[str, Any]]:
        handles = self._get_physical_handles()
        return [self._get_gpu_info(h) for h in handles]

    def _read_with_params(
        self,
        handle: int,
        vbios_fn: Any,
        version: int,
        buf_size: int,
    ) -> tuple[int, bytes, int]:
        """Execute one NvAPI_GPU_GetVbiosImage call with a specific struct version & buffer size."""
        raw_buf = ctypes.create_string_buffer(buf_size)
        struct_arg = _NvGpuVbiosImage(
            version=version,
            size=buf_size,
            buffer=ctypes.cast(raw_buf, ctypes.c_void_p).value,
        )
        status = int(vbios_fn(ctypes.c_void_p(handle), ctypes.byref(struct_arg)))
        if status != NVAPI_OK:
            return status, b"", 0

        actual_size = int(struct_arg.size)
        if actual_size <= 0 or actual_size > buf_size:
            actual_size = buf_size
        return status, raw_buf.raw[:actual_size], actual_size

    def read_running_vbios(self, bus_id: int | None = None) -> tuple[bytes, dict[str, Any]]:
        gpus = self.enumerate_gpus()
        if not gpus:
            raise NvApiError(tr("nvapi.no_gpu"))

        target: dict[str, Any] | None = None
        if bus_id is None:
            target = gpus[0]
        else:
            for g in gpus:
                if g.get("bus_id") == bus_id:
                    target = g
                    break
            if target is None:
                found_ids = [g.get("bus_id") for g in gpus]
                raise NvApiError(tr("nvapi.bus_not_found", bus_id=bus_id, found=found_ids))

        vbios_fn = self._resolve(
            _NVAPI_GPU_GET_VBIOS_IMAGE,
            [ctypes.c_void_p, ctypes.POINTER(_NvGpuVbiosImage)],
        )
        if vbios_fn is None:
            raise NvApiError(tr("nvapi.get_vbios_missing"), NVAPI_NO_IMPLEMENTATION)

        probes: list[tuple[int, int]] = [
            (NV_GPU_VBIOS_IMAGE_VERSION, NV_GPU_VBIOS_IMAGE_MAX_SIZE),
            *((NV_GPU_VBIOS_IMAGE_VERSION, sz) for sz in _V2_FALLBACK_BUFFER_SIZES),
            *((NV_GPU_VBIOS_IMAGE_VERSION_V1, sz) for sz in _V1_FALLBACK_BUFFER_SIZES),
        ]

        last_status = NVAPI_NO_IMPLEMENTATION
        for version, buf_size in probes:
            status, image_bytes, actual_size = self._read_with_params(
                target["handle"], vbios_fn, version, buf_size
            )
            if status == NVAPI_OK:
                info = dict(target)
                info["vbios_length"] = len(image_bytes)
                info["vbios_sha256"] = hashlib.sha256(image_bytes).hexdigest()
                info["max_buffer_size"] = buf_size
                info["buffer_size_used"] = buf_size
                info["struct_version_used"] = version
                info["possibly_truncated"] = actual_size == buf_size
                return image_bytes, info
            last_status = status
            if status == NVAPI_NO_IMPLEMENTATION:
                break

        raise NvApiError(
            tr("nvapi.get_vbios_failed", status=last_status, msg=self.error_message(last_status)),
            last_status,
        )


_SESSION = _NvApiSession()


def get_nvapi_dll_path() -> str:
    """Return the strict System32\\nvapi64.dll path used by this bridge."""
    return _NvApiSession.dll_path()


def enumerate_gpus() -> list[dict[str, Any]]:
    """Enumerate physical NVIDIA GPUs via NvAPI (read-only)."""
    return _SESSION.enumerate_gpus()


def read_running_vbios(bus_id: int | None = None) -> tuple[bytes, dict[str, Any]]:
    """Read the currently active VBIOS image from memory via NvAPI_GPU_GetVbiosImage."""
    return _SESSION.read_running_vbios(bus_id=bus_id)


def unload_nvapi() -> None:
    """Safely unload NvAPI if initialized (normally kept loaded during app lifetime)."""
    _SESSION.unload()
