"""Windows process scheduling and Direct3D adapter selection."""

import ctypes as ct
from ctypes import wintypes as win
from dataclasses import dataclass
from uuid import UUID

from PySide6.QtCore import qWarning


GPU_SETTING = "renderGpu"
_NOT_FOUND = ct.c_int32(0x887A0002).value


@dataclass(frozen=True)
class Adapter:
    index: int
    name: str
    key: str


class _AdapterDescription(ct.Structure):
    # DXGI_ADAPTER_DESC1, including the two halves of the adapter LUID.
    _fields_ = [
        ("name", win.WCHAR * 128),
        ("vendor", win.UINT), ("device", win.UINT), ("subsystem", win.UINT), ("revision", win.UINT),
        ("video_memory", ct.c_size_t), ("system_memory", ct.c_size_t), ("shared_memory", ct.c_size_t),
        ("luid_low", win.DWORD), ("luid_high", win.LONG), ("flags", win.UINT),
    ]


def _com_method(obj, slot, result, *args):
    vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    return ct.WINFUNCTYPE(result, ct.c_void_p, *args)(vtable[slot])


def _release(obj):
    _com_method(obj, 2, win.ULONG)(obj)


def _enumerate_adapters():
    create = ct.WinDLL("dxgi", winmode=0x800).CreateDXGIFactory1
    create.argtypes = (ct.c_void_p, ct.POINTER(ct.c_void_p))
    create.restype = win.LONG
    iid = UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le
    factory = ct.c_void_p()
    if create(iid, ct.byref(factory)) < 0:
        raise OSError("CreateDXGIFactory1 failed")
    try:
        # Match Qt's EnumAdapters1 order, including skipped software indices.
        enumerate_one = _com_method(factory, 12, win.LONG, win.UINT, ct.POINTER(ct.c_void_p))
        seen = {}
        index = 0
        while True:
            adapter = ct.c_void_p()
            result = enumerate_one(factory, index, ct.byref(adapter))
            if result == _NOT_FOUND:
                break
            if result < 0:
                raise OSError("IDXGIFactory1::EnumAdapters1 failed")
            try:
                desc = _AdapterDescription()
                get_desc = _com_method(adapter, 10, win.LONG, ct.POINTER(_AdapterDescription))
                if get_desc(adapter, ct.byref(desc)) >= 0 and not desc.flags & 3:  # Remote or software.
                    model = f"{desc.vendor:x}:{desc.device:x}:{desc.subsystem:x}:{desc.revision:x}:{desc.name}"
                    occurrence = seen.get(model, 0)
                    seen[model] = occurrence + 1
                    yield Adapter(index, desc.name, f"{model}:{occurrence}")
            finally:
                _release(adapter)
            index += 1
    finally:
        _release(factory)


def render_adapters():
    try:
        return tuple(_enumerate_adapters())
    except OSError as error:
        qWarning(f"无法列出桌宠渲染 GPU：{error}")
        return ()


def raise_process_priority():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes = ()
    kernel.GetCurrentProcess.restype = win.HANDLE
    kernel.SetPriorityClass.argtypes = (win.HANDLE, win.DWORD)
    kernel.SetPriorityClass.restype = win.BOOL
    if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x8000):  # ABOVE_NORMAL_PRIORITY_CLASS
        qWarning(f"无法提高桌宠进程优先级：{ct.WinError(ct.get_last_error())}")


def set_layered_input_passthrough(hwnd, enabled):
    """Change hit testing on a layered window without hiding its owned windows."""
    user = ct.WinDLL("user32", use_last_error=True)
    user.GetWindowLongW.argtypes = (win.HWND, ct.c_int)
    user.GetWindowLongW.restype = win.LONG
    user.SetWindowLongW.argtypes = (win.HWND, ct.c_int, win.LONG)
    user.SetWindowLongW.restype = win.LONG
    exstyle = -20
    layered, transparent = 0x80000, 0x20
    style = user.GetWindowLongW(hwnd, exstyle)
    if not style & layered:
        return False
    updated = style | transparent if enabled else style & ~transparent
    if updated == style:
        return True
    ct.set_last_error(0)
    return bool(user.SetWindowLongW(hwnd, exstyle, updated) or not ct.get_last_error())
