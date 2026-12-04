"""Tests for the OS-specific branches of the hardware detection in
pyguidos.utils (Linux, macOS and Windows memory readers, CPU counting).

The operating system is faked with small stand-ins for ``sys``, ``os``,
``subprocess`` and ``ctypes.windll``, so every branch runs on any platform.
"""
import ctypes
import io
from types import SimpleNamespace

import pytest

from pyguidos import utils

GIB = 1024 ** 3

MEMINFO = """MemTotal:       16384000 kB
MemFree:         1000000 kB
MemAvailable:    8192000 kB
SwapTotal:       4096000 kB
SwapFree:        2048000 kB
"""

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               1000.
Pages active:                             5000.
Pages inactive:                           2000.
Pages speculative:                         500.
"""


def fake_platform(monkeypatch, platform, **os_attrs):
    """Make utils believe it runs on ``platform`` (only inside utils)."""
    monkeypatch.setattr(utils, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(utils, "os", SimpleNamespace(**os_attrs))


# =============================================================================
# _read_memory
# =============================================================================

def test_read_memory_linux(monkeypatch):
    real_open = open

    def fake_open(path, *args, **kwargs):
        if str(path) == "/proc/meminfo":
            return io.StringIO(MEMINFO)
        return real_open(path, *args, **kwargs)

    fake_platform(monkeypatch, "linux", name="posix")
    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(utils, "_limit_by_cgroup",
                        lambda total, avail, swap: (total, avail, swap))
    total, avail, swap = utils._read_memory()
    assert total == 16384000 * 1024
    assert avail == 8192000 * 1024
    assert swap == 2048000 * 1024


def test_read_memory_linux_applies_cgroup_limits(monkeypatch):
    real_open = open

    def fake_open(path, *args, **kwargs):
        if str(path) == "/proc/meminfo":
            return io.StringIO(MEMINFO)
        return real_open(path, *args, **kwargs)

    fake_platform(monkeypatch, "linux", name="posix")
    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(utils, "_limit_by_cgroup",
                        lambda total, avail, swap: (1000, 500, 0))
    assert utils._read_memory() == (1000, 500, 0)


def test_read_memory_macos(monkeypatch):
    def fake_check_output(cmd, **kwargs):
        if cmd[0] == "sysctl":
            return "17179869184\n"
        if cmd[0] == "vm_stat":
            return VM_STAT
        raise AssertionError(cmd)

    fake_platform(monkeypatch, "darwin", name="posix")
    monkeypatch.setattr(utils, "subprocess",
                        SimpleNamespace(check_output=fake_check_output,
                                        DEVNULL=None))
    total, avail, swap = utils._read_memory()
    assert total == 17179869184
    assert avail == (1000 + 2000 + 500) * 16384     # free + inactive + speculative
    assert swap is None


def test_read_memory_macos_without_vm_stat_pages(monkeypatch):
    def fake_check_output(cmd, **kwargs):
        if cmd[0] == "sysctl":
            return "8589934592\n"
        return "Mach Virtual Memory Statistics: (page size of 4096 bytes)\n"

    fake_platform(monkeypatch, "darwin", name="posix",
                  sysconf=lambda name: 4096)
    monkeypatch.setattr(utils, "subprocess",
                        SimpleNamespace(check_output=fake_check_output,
                                        DEVNULL=None))
    total, avail, swap = utils._read_memory()
    assert total == 8589934592
    assert avail is None


class _FakeKernel32:
    def __init__(self, ok=True):
        self.ok = ok

    def GlobalMemoryStatusEx(self, ref):
        if not self.ok:
            return 0
        status = ref._obj
        status.ullTotalPhys = 32 * GIB
        status.ullAvailPhys = 8 * GIB
        status.ullAvailPageFile = 20 * GIB       # RAM + page-file still free
        return 1


def test_read_memory_windows(monkeypatch):
    fake_platform(monkeypatch, "win32", name="nt")
    monkeypatch.setattr(ctypes, "windll",
                        SimpleNamespace(kernel32=_FakeKernel32()),
                        raising=False)
    total, avail, swap = utils._read_memory()
    assert total == 32 * GIB
    assert avail == 8 * GIB
    assert swap == 12 * GIB                      # page-file part of the commit left


def test_read_memory_windows_call_fails(monkeypatch):
    fake_platform(monkeypatch, "win32", name="nt")
    monkeypatch.setattr(ctypes, "windll",
                        SimpleNamespace(kernel32=_FakeKernel32(ok=False)),
                        raising=False)
    assert utils._read_memory() == (None, None, None)


def test_read_memory_unknown_platform(monkeypatch):
    fake_platform(monkeypatch, "sunos5", name="posix")
    assert utils._read_memory() == (None, None, None)


def test_read_memory_errors_are_swallowed(monkeypatch):
    def broken_open(path, *args, **kwargs):
        raise OSError("no /proc here")

    fake_platform(monkeypatch, "linux", name="posix")
    monkeypatch.setattr("builtins.open", broken_open)
    assert utils._read_memory() == (None, None, None)


# =============================================================================
# CPU counting
# =============================================================================

def test_system_cpus_never_below_one(monkeypatch):
    monkeypatch.setattr(utils, "os", SimpleNamespace(cpu_count=lambda: None))
    assert utils.system_cpus() == 1
    monkeypatch.setattr(utils, "os", SimpleNamespace(cpu_count=lambda: 12))
    assert utils.system_cpus() == 12


def test_available_cpus_uses_nproc_on_linux(monkeypatch):
    fake_platform(monkeypatch, "linux", cpu_count=lambda: 192)
    monkeypatch.setattr(utils, "subprocess", SimpleNamespace(
        check_output=lambda *a, **k: "150\n", DEVNULL=None))
    assert utils.available_cpus() == 150


def test_available_cpus_falls_back_to_affinity(monkeypatch):
    def no_nproc(*args, **kwargs):
        raise FileNotFoundError("nproc")

    fake_platform(monkeypatch, "linux", cpu_count=lambda: 192,
                  sched_getaffinity=lambda pid: set(range(5)))
    monkeypatch.setattr(utils, "subprocess", SimpleNamespace(
        check_output=no_nproc, DEVNULL=None))
    assert utils.available_cpus() == 5


def test_available_cpus_ignores_a_zero_nproc(monkeypatch):
    fake_platform(monkeypatch, "linux", cpu_count=lambda: 192,
                  sched_getaffinity=lambda pid: set(range(7)))
    monkeypatch.setattr(utils, "subprocess", SimpleNamespace(
        check_output=lambda *a, **k: "0\n", DEVNULL=None))
    assert utils.available_cpus() == 7


def test_available_cpus_falls_back_to_cpu_count(monkeypatch):
    def no_nproc(*args, **kwargs):
        raise FileNotFoundError("nproc")

    fake_platform(monkeypatch, "linux", cpu_count=lambda: 3)   # no affinity API
    monkeypatch.setattr(utils, "subprocess", SimpleNamespace(
        check_output=no_nproc, DEVNULL=None))
    assert utils.available_cpus() == 3


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_available_cpus_on_other_systems(monkeypatch, platform):
    fake_platform(monkeypatch, platform, cpu_count=lambda: 8)
    assert utils.available_cpus() == 8


# =============================================================================
# format helpers and the report of get_hardware_info
# =============================================================================

def test_hardware_info_rounds_to_gib(monkeypatch):
    monkeypatch.setattr(utils, "_read_memory",
                        lambda: (16 * GIB, 8 * GIB, 4 * GIB))
    info = utils.get_hardware_info()
    assert info["total_ram_gb"] == 16.0
    assert info["available_ram_gb"] == 8.0
    assert info["available_swap_gb"] == 4.0
