"""
Run-time and memory estimators for pyGuidos tools.

Each tool has its own estimator with its own calibration constants. The
public entry point is :func:`check_resources`, which compares the estimate
with the hardware of the machine (see ``utils.get_hardware_info``) and warns
the user when a run is expected to be long or to exceed the memory. It never
blocks or asks for confirmation.

To add a tool: write ``_estimate_<tool>(pixels, cpus, **params)`` returning
``(peak_ram_bytes, seconds)``, give it a time spread in ``_TIME_SPREAD`` and
register it in ``_ESTIMATORS``.
"""
import warnings

import numpy as np

from . import utils

# Warn when the upper time estimate exceeds this value (seconds)
LONG_RUN_SECONDS = 600
# Fraction of the free RAM considered usable (the rest is left to the system)
RAM_USABLE_FRACTION = 0.9

GIB = 1024 ** 3


# ---------------------------------------------------------------------------
# MSPA
# Calibrated on 2026-12-02 with codes/benchmarks/bench_mspa.py and
# bench_mspa_extra.py (Windows, 20 CPUs; synthetic blob rasters of 1-144 Mpx,
# edge_width 1-20, and real rasters up to 360 Mpx).
# ---------------------------------------------------------------------------
# Memory: peak commit = baseline + bytes_per_pixel * pixels. It jumps from
# edge_width 1 to 2 and is flat from 2 to 20. The fixed interpreter and Numba
# overhead is about 1.3 GiB of commit on Windows.
_MSPA_BASELINE_BYTES = int(1.3 * GIB)
_MSPA_BYTES_PER_PIXEL_EW1 = 24.1
_MSPA_BYTES_PER_PIXEL_EW2PLUS = 33.1
_MSPA_SAFETY_FACTOR = 1.10
# Time of a typical REAL raster (forest maps of AT, BE, CZ, DE, IT, DK, NO),
# edge_width=1, Numba compilation excluded: a serial part plus a part shared
# among the threads. Measured on real rasters at 20 threads: 0.28-0.33 s/Mpx.
# The thread split comes from synthetic blobs (16 Mpx: 1 thread 8.6 s, 4
# threads 6.5 s, 20 threads 5.9 s), scaled to the real-raster speed.
_MSPA_SERIAL_S_PER_MPX = 0.29
_MSPA_PARALLEL_S_PER_MPX = 0.142
# Time factor versus edge_width=1. Real rasters: median 1.13, 1.17, 1.22 for
# edge_width 2, 3, 5 (range 1.0-1.6); synthetic blobs reach 2.1 (see spread).
_MSPA_EW_POINTS = (1, 2, 3, 5, 10, 20)
_MSPA_EW_FACTORS = (1.0, 1.13, 1.17, 1.2, 1.2, 1.2)


def _estimate_mspa(pixels, cpus, edge_width=1, **_):
    """MSPA: only the distance transforms use several threads."""
    bpp = (_MSPA_BYTES_PER_PIXEL_EW1 if edge_width <= 1
           else _MSPA_BYTES_PER_PIXEL_EW2PLUS)
    if pixels > 2 ** 31:
        bpp += 1.5  # 64-bit queues (not measured)
    peak = int((_MSPA_BASELINE_BYTES + bpp * pixels) * _MSPA_SAFETY_FACTOR)
    ew_factor = float(np.interp(edge_width, _MSPA_EW_POINTS, _MSPA_EW_FACTORS))
    per_mpx = (_MSPA_SERIAL_S_PER_MPX
               + _MSPA_PARALLEL_S_PER_MPX / max(1, cpus))
    seconds = (pixels / 1e6) * per_mpx * ew_factor
    return peak, seconds


# ---------------------------------------------------------------------------
# frag (FAD, FAC, FED)
# Calibrated on 2026-12-03 with codes/benchmarks/bench_frag.py (Windows,
# 20 CPUs; real country rasters of 0.5-414 Mpx). Time of the whole pg.frag()
# call (read, compute, write, statistics files).
# Measured: the time does not depend on the method (FAD/FAC/FED), the
# connectivity or the window size (3-301); it is linear in the pixels.
# ---------------------------------------------------------------------------
_FRAG_BASELINE_BYTES = int(1.4 * GIB)       # interpreter, Numba, matplotlib
_FRAG_BYTES_PER_PIXEL = 2.3                 # measured 2.25-2.3 on 70-414 Mpx
_FRAG_SAFETY_FACTOR = 1.10
_FRAG_FIXED_SECONDS = 0.3                   # file opening, report, histogram
# Compute time: serial part + part shared among the threads. Measured on the
# 69 Mpx raster: 1 thread 1.46-1.75 s, 4 threads 0.95-1.0 s, 10 threads
# 0.86-0.91 s, 20 threads 0.80 s (including the fixed part).
_FRAG_SERIAL_S_PER_MPX = 0.00585
_FRAG_PARALLEL_S_PER_MPX = 0.01295


def _estimate_window_tool(pixels, cpus, baseline, bpp, fixed_s, serial_s,
                          parallel_s):
    """Moving-window tools: the kernels use all threads, the I/O does not."""
    peak = int((baseline + bpp * pixels) * _FRAG_SAFETY_FACTOR)
    per_mpx = serial_s + parallel_s / max(1, cpus)
    return peak, fixed_s + (pixels / 1e6) * per_mpx


def _estimate_frag(pixels, cpus, **_):
    """frag (FAD, FAC, FED)."""
    return _estimate_window_tool(
        pixels, cpus, _FRAG_BASELINE_BYTES, _FRAG_BYTES_PER_PIXEL,
        _FRAG_FIXED_SECONDS, _FRAG_SERIAL_S_PER_MPX, _FRAG_PARALLEL_S_PER_MPX)


# frag_gray: calibrated on 2026-12-03 with codes/benchmarks/bench_gray_lm.py
# (tiled TCD sample, 4-147 Mpx). Same memory as frag; slower and with weaker
# thread scaling. Measured on 65.6 Mpx: 1 thread 1.56 s, 4 threads 1.36 s,
# 10 threads 1.12 s, 20 threads 0.75-1.04 s; 147 Mpx: 1.87 s (20 threads).
_FRAG_GRAY_SERIAL_S_PER_MPX = 0.0100
_FRAG_GRAY_PARALLEL_S_PER_MPX = 0.0095


def _estimate_frag_gray(pixels, cpus, **_):
    """frag_gray (grayscale FAD, FAC, FED)."""
    return _estimate_window_tool(
        pixels, cpus, _FRAG_BASELINE_BYTES, _FRAG_BYTES_PER_PIXEL,
        _FRAG_FIXED_SECONDS, _FRAG_GRAY_SERIAL_S_PER_MPX,
        _FRAG_GRAY_PARALLEL_S_PER_MPX)


# landmos: calibrated on 2026-12-03 with codes/benchmarks/bench_gray_lm.py
# (tiled Corsica Landscape Mosaic sample, 7-146 Mpx). Does not depend on the
# window size (3-301). Larger fixed time (ternary heatmap, 103-class output)
# and about 3.0 bytes/pixel over about 1.45 GiB. Measured on 65 Mpx: 1 thread
# 1.94 s, 4 threads 1.45 s, 10 threads 1.38 s, 20 threads 1.04-1.36 s.
_LM_BASELINE_BYTES = int(1.45 * GIB)
_LM_BYTES_PER_PIXEL = 3.0
_LM_FIXED_SECONDS = 0.5
_LM_SERIAL_S_PER_MPX = 0.0120
_LM_PARALLEL_S_PER_MPX = 0.0102


def _estimate_landmos(pixels, cpus, **_):
    """landmos (Landscape Mosaic)."""
    return _estimate_window_tool(
        pixels, cpus, _LM_BASELINE_BYTES, _LM_BYTES_PER_PIXEL,
        _LM_FIXED_SECONDS, _LM_SERIAL_S_PER_MPX, _LM_PARALLEL_S_PER_MPX)


# spa: calibrated on 2026-12-03 with codes/benchmarks/bench_spa.py (real
# country rasters of 0.5-414 Mpx, edge_width 1-20, 2-6 classes). The time does
# not depend on the classes and hardly on the edge width (1.0-1.15x). Memory
# varies with the raster (22-32 bytes/pixel measured: DE 22, EE 26, PT 26, IT
# 31, MT 32); 30 covers all of them with the 10% margin. Measured on 69 Mpx:
# 1 thread 12.4 s, 4 threads 7.6 s, 20 threads 6.6 s.
_SPA_BASELINE_BYTES = int(1.31 * GIB)
_SPA_BYTES_PER_PIXEL = 30.0
_SPA_FIXED_SECONDS = 0.05
_SPA_SERIAL_S_PER_MPX = 0.0935
_SPA_PARALLEL_S_PER_MPX = 0.0874


def _estimate_spa(pixels, cpus, **_):
    """spa (Simplified Pattern Analysis)."""
    return _estimate_window_tool(
        pixels, cpus, _SPA_BASELINE_BYTES, _SPA_BYTES_PER_PIXEL,
        _SPA_FIXED_SECONDS, _SPA_SERIAL_S_PER_MPX, _SPA_PARALLEL_S_PER_MPX)


# acc and rss: calibrated on 2026-12-03 with codes/benchmarks/bench_acc_rss.py
# (real country rasters of 0.5-414 Mpx). Both label the connected foreground
# patches, mostly serial. The time depends on the raster (number of patches)
# but not on the number of acc thresholds. Measured on 69 Mpx: acc 1.5 s with
# 1 thread, 1.1 s with 20; rss 0.7 s with 1 thread, 0.4 s with 20.
# Memory: acc 10.0-10.3 and rss 6.05-6.4 bytes/pixel over 1.31 GiB.
_ACC_BYTES_PER_PIXEL = 10.5
_ACC_FIXED_SECONDS = 0.04
_ACC_SERIAL_S_PER_MPX = 0.0152
_ACC_PARALLEL_S_PER_MPX = 0.0053
_RSS_BYTES_PER_PIXEL = 6.3
_RSS_FIXED_SECONDS = 0.03
_RSS_SERIAL_S_PER_MPX = 0.0056
_RSS_PARALLEL_S_PER_MPX = 0.0037


def _estimate_acc(pixels, cpus, **_):
    """acc (Foreground Patch Size Accounting)."""
    return _estimate_window_tool(
        pixels, cpus, _SPA_BASELINE_BYTES, _ACC_BYTES_PER_PIXEL,
        _ACC_FIXED_SECONDS, _ACC_SERIAL_S_PER_MPX, _ACC_PARALLEL_S_PER_MPX)


def _estimate_rss(pixels, cpus, **_):
    """rss (Restoration Status Summary)."""
    return _estimate_window_tool(
        pixels, cpus, _SPA_BASELINE_BYTES, _RSS_BYTES_PER_PIXEL,
        _RSS_FIXED_SECONDS, _RSS_SERIAL_S_PER_MPX, _RSS_PARALLEL_S_PER_MPX)


# frag_change: calibrated on 2026-12-03 with codes/benchmarks/
# bench_frag_change.py (pairs of FAD maps from real country rasters, 0.5-414
# Mpx). It reads the maps in strips, so the memory per pixel is small. Measured
# on 69 Mpx: 0.94 s with 1 thread, 0.74 s with 4, 0.79 s with 20 (weak scaling).
_FC_BASELINE_BYTES = int(1.41 * GIB)
_FC_BYTES_PER_PIXEL = 2.5
_FC_FIXED_SECONDS = 0.29
_FC_SERIAL_S_PER_MPX = 0.0057
_FC_PARALLEL_S_PER_MPX = 0.0037


def _estimate_frag_change(pixels, cpus, **_):
    """frag_change (Fragmentation Change between two maps)."""
    return _estimate_window_tool(
        pixels, cpus, _FC_BASELINE_BYTES, _FC_BYTES_PER_PIXEL,
        _FC_FIXED_SECONDS, _FC_SERIAL_S_PER_MPX, _FC_PARALLEL_S_PER_MPX)


# Tool name -> estimator. Tools not listed here are not checked.
_ESTIMATORS = {
    "frag_change": _estimate_frag_change,
    "acc": _estimate_acc,
    "rss": _estimate_rss,
    "spa": _estimate_spa,
    "mspa": _estimate_mspa,
    "frag": _estimate_frag,
    "frag_gray": _estimate_frag_gray,
    "landmos": _estimate_landmos,
}

# Tool name -> (low, high) multipliers of the estimated time. The run time
# depends on the pattern and on the machine. The constants come from a 20-core
# Windows PC; the same benchmarks on a 150-CPU Linux server (AMD EPYC) gave,
# measured/estimated: mspa 0.35-1.4 (the server is faster), spa, acc, rss
# 0.7-1.5, frag, frag_gray, landmos, frag_change 0.7-1.9 (mostly small
# rasters, where a larger fixed time dominates). Synthetic dense (85%
# foreground) MSPA patterns, not yet seen in real maps, took up to 2.5x
# (edge_width 5).
_TIME_SPREAD = {
    "mspa": (0.35, 2.5),
    "frag": (0.6, 1.8),
    "frag_gray": (0.6, 1.8),
    "landmos": (0.6, 1.8),
    "spa": (0.6, 1.6),
    "frag_change": (0.6, 1.8),
    "acc": (0.6, 1.8),
    "rss": (0.6, 1.8),
}
_DEFAULT_SPREAD = (0.5, 1.8)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def format_duration(seconds):
    """Human-readable duration, e.g. '~45 s', '~12 min', '~3.5 h'."""
    if seconds < 90:
        return f"~{seconds:.0f} s"
    if seconds < 5400:
        return f"~{seconds / 60:.0f} min"
    if seconds < 172800:
        return f"~{seconds / 3600:.1f} h"
    return f"~{seconds / 86400:.1f} days"


def estimate(tool, pixels, cpus=None, **params):
    """
    Estimates the run of a tool.

    Returns
    -------
    tuple
        ``(peak_ram_bytes, seconds)``: central estimate for a typical
        pattern. ``None`` if the tool has no estimator.
    """
    func = _ESTIMATORS.get(tool)
    if func is None:
        return None
    cpus = cpus if cpus is not None else utils.available_cpus()
    return func(int(pixels), cpus, **params)


def check_resources(tool, pixels, threshold_seconds=LONG_RUN_SECONDS, **params):
    """
    Warns (UserWarning) when a run is expected to be long or to exceed the
    machine resources. Never blocks the run.

    Parameters
    ----------
    tool : str
        Tool name, a key of the estimator registry (e.g. 'mspa').
    pixels : int
        Number of pixels of the input raster.
    threshold_seconds : float, optional
        Warn when the upper time estimate exceeds it. Default 600 (10 min).
    **params
        Tool-specific parameters used by its estimator (e.g. edge_width).

    Returns
    -------
    dict or None
        Hardware figures plus 'memory' ('fits' | 'paging' | 'exceeds' |
        'unknown'), 'need_gb', 'est_seconds' and the time range
        'est_seconds_low' / 'est_seconds_high'; None if the tool has no
        estimator.
    """
    hw = utils.get_hardware_info()
    est = estimate(tool, pixels, cpus=hw["available_cpus"], **params)
    if est is None:
        return None
    peak_bytes, seconds = est
    lo_f, hi_f = _TIME_SPREAD.get(tool, _DEFAULT_SPREAD)
    low, high = seconds * lo_f, seconds * hi_f
    need_gb = peak_bytes / GIB
    ram, swap = hw["available_ram_gb"], hw["available_swap_gb"]

    memory = "unknown"
    if ram is not None:
        usable = ram * RAM_USABLE_FRACTION
        if need_gb <= usable:
            memory = "fits"
        elif swap is None or need_gb <= usable + swap:
            memory = "paging"
        else:
            memory = "exceeds"

    lines = []
    if memory == "exceeds":
        lines.append(
            f"estimated peak memory ({need_gb:.1f} GiB) exceeds the available "
            f"RAM ({ram:.1f} GiB) plus swap/page-file ({swap:.1f} GiB): the "
            "run will most likely stop with a MemoryError. Free memory or "
            "increase the swap/page-file size.")
    elif memory == "paging":
        lines.append(
            f"estimated peak memory ({need_gb:.1f} GiB) exceeds the available "
            f"RAM ({ram:.1f} GiB): the system will use swap/page-file and the "
            "run can be several times slower than estimated.")
    if high > threshold_seconds:
        lines.append(
            f"estimated computing time {format_duration(seconds)}, likely "
            f"between {format_duration(low)} and {format_duration(high)} "
            f"depending on the pattern (input pixels: {int(pixels):,}, "
            f"available CPUs: {hw['available_cpus']}).")
    if lines:
        warnings.warn(f"{tool}: " + "\n  ".join(lines),
                      category=UserWarning, stacklevel=3)

    return {**hw, "memory": memory, "need_gb": round(need_gb, 2),
            "est_seconds": seconds, "est_seconds_low": low,
            "est_seconds_high": high}
