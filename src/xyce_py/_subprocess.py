from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import CancelledError
from contextvars import ContextVar
import os
import signal
import subprocess
import sys
from threading import Lock
from typing import Any


class SweepProcesses:
    """Only interrupt processes belonging to the current sweep iteration."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: set[Callable[[], None]] = set()
        self._interrupted = False

    def register(self, stop: Callable[[], None]) -> None:
        with self._lock:
            if self._interrupted:
                raise CancelledError
            self._active.add(stop)

    def discard(self, stop: Callable[[], None]) -> None:
        with self._lock:
            self._active.discard(stop)

    def interrupt(self) -> None:
        with self._lock:
            self._interrupted = True
            for stop in self._active:
                stop()


active_sweep: ContextVar[SweepProcesses | None] = ContextVar("active_sweep", default=None)


def normalize_timeout_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def terminate_process_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop the POSIX process group created for one solver invocation."""
    if sys.platform != "win32":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            # macOS reports EPERM when only the unreaped launcher remains.
            if sys.platform != "darwin" or process.poll() is None:
                raise


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]

    class _ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimitInformation),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD), ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    class _WindowsProcessJob:
        def __init__(self) -> None:
            self.api = ctypes.WinDLL("kernel32", use_last_error=True)
            signatures = {
                "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
                "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
                "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
                "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
                "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
                "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
                "OpenThread": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
                "CreateToolhelp32Snapshot": ([wintypes.DWORD, wintypes.DWORD], wintypes.HANDLE),
                "Thread32First": ([wintypes.HANDLE, ctypes.POINTER(_ThreadEntry)], wintypes.BOOL),
                "Thread32Next": ([wintypes.HANDLE, ctypes.POINTER(_ThreadEntry)], wintypes.BOOL),
                "ResumeThread": ([wintypes.HANDLE], wintypes.DWORD),
            }
            for name, (arguments, result) in signatures.items():
                function = getattr(self.api, name)
                function.argtypes = arguments
                function.restype = result
            self.handle = self.api.CreateJobObjectW(None, None)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                limits = _ExtendedLimitInformation()
                limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if not self.api.SetInformationJobObject(
                    self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits),
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException:
                self.close()
                raise

        def assign_and_resume(self, pid: int) -> None:
            process_handle = self.api.OpenProcess(0x0101, False, pid)
            if not process_handle:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not self.api.AssignProcessToJobObject(self.handle, process_handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                self.api.CloseHandle(process_handle)
            snapshot = self.api.CreateToolhelp32Snapshot(0x00000004, 0)  # TH32CS_SNAPTHREAD
            if snapshot == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                entry = _ThreadEntry()
                entry.dwSize = ctypes.sizeof(entry)
                available = self.api.Thread32First(snapshot, ctypes.byref(entry))
                while available:
                    if entry.th32OwnerProcessID == pid:
                        thread_handle = self.api.OpenThread(0x0002, False, entry.th32ThreadID)
                        if not thread_handle:
                            raise ctypes.WinError(ctypes.get_last_error())
                        try:
                            if self.api.ResumeThread(thread_handle) == 0xFFFFFFFF:
                                raise ctypes.WinError(ctypes.get_last_error())
                        finally:
                            self.api.CloseHandle(thread_handle)
                        return
                    available = self.api.Thread32Next(snapshot, ctypes.byref(entry))
                raise OSError(f"No initial thread found for suspended process {pid}.")
            finally:
                self.api.CloseHandle(snapshot)

        def terminate(self) -> None:
            if not self.api.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())

        def close(self) -> None:
            if self.handle:
                self.api.CloseHandle(self.handle)
                self.handle = None

    def create_windows_job() -> Any:
        """Create Windows lifetime ownership before the solver is launched."""
        return _WindowsProcessJob()
else:
    def create_windows_job() -> Any:
        return None
