import os
import re
import subprocess
import sys
import ctypes
import collections
from pathlib import Path
import warnings

import numpy as np
import rasterio
from rasterio.enums import ColorInterp
from rasterio.errors import NotGeoreferencedWarning
from numba import njit, prange, get_num_threads

# Ignore if input raster has no georeference
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)


# ---------------------------------------------------------------------------
# Hardware detection (CPUs and RAM)
# ---------------------------------------------------------------------------
def system_cpus():
    """Number of logical CPUs reported by the operating system."""
    return max(1, os.cpu_count() or 1)


def available_cpus():
    """
    Number of CPUs usable in this session.

    On Linux it honours the same limit as the ``nproc`` command (scheduler
    allocation, affinity, OMP_NUM_THREADS). On macOS/Windows it equals the
    OS logical CPU count.
    """
    if sys.platform.startswith("linux"):
        try:
            value = int(subprocess.check_output(
                ["nproc"], text=True, stderr=subprocess.DEVNULL).strip())
            if value > 0:
                return value
        except Exception:
            pass
        try:
            return max(1, len(os.sched_getaffinity(0)))
        except (AttributeError, OSError):
            pass
    return system_cpus()


def _read_cgroup_int(path):
    """Integer in a cgroup file; None if missing, unreadable or 'max'."""
    try:
        with open(path, encoding="ascii") as fh:
            text = fh.read().strip()
        return None if text == "max" else int(text)
    except (OSError, ValueError):
        return None


def _read_cgroup_stat(path, key):
    """Value of one key of a cgroup memory.stat file (0 if absent)."""
    try:
        with open(path, encoding="ascii") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) == 2 and parts[0] == key:
                    return int(parts[1])
    except (OSError, ValueError):
        pass
    return 0


def _limit_by_cgroup(total, avail, swap, root="/sys/fs/cgroup"):
    """
    Applies the memory limits of the Linux cgroup (Docker, Kubernetes, SLURM,
    systemd) the process runs in to the host figures of /proc/meminfo.
    Returns the (total, available, swap) tuple, unchanged if no limit is set.
    """
    try:
        # cgroup v2: memory.max / memory.current / memory.swap.max
        limit = _read_cgroup_int(f"{root}/memory.max")
        if limit is not None:
            used = _read_cgroup_int(f"{root}/memory.current")
            cache = _read_cgroup_stat(f"{root}/memory.stat", "inactive_file")
            swap_max = _read_cgroup_int(f"{root}/memory.swap.max")
            swap_used = _read_cgroup_int(f"{root}/memory.swap.current") or 0
        else:   # cgroup v1
            limit = _read_cgroup_int(f"{root}/memory/memory.limit_in_bytes")
            used = _read_cgroup_int(f"{root}/memory/memory.usage_in_bytes")
            cache = _read_cgroup_stat(f"{root}/memory/memory.stat",
                                      "total_inactive_file")
            swap_max, swap_used = None, 0
        if limit is None or used is None or limit >= 2 ** 60:
            return total, avail, swap
        free = max(0, limit - max(0, used - cache))  # cache is reclaimable
        total = min(total, limit) if total else limit
        avail = min(avail, free) if avail is not None else free
        if swap_max is not None and swap is not None:
            swap = min(swap, max(0, swap_max - swap_used))
    except Exception:
        pass
    return total, avail, swap


def _read_memory():
    """Return (total_ram, available_ram, available_swap) in bytes (None if unknown)."""
    try:
        if sys.platform.startswith("linux"):
            values = {}
            with open("/proc/meminfo", encoding="ascii") as fh:
                for line in fh:
                    m = re.match(r"^(MemTotal|MemAvailable|SwapFree):\s+(\d+)\s+kB", line)
                    if m:
                        values[m.group(1)] = int(m.group(2)) * 1024
            return _limit_by_cgroup(values.get("MemTotal"),
                                    values.get("MemAvailable"),
                                    values.get("SwapFree"))

        if sys.platform == "darwin":
            total = int(subprocess.check_output(
                ["sysctl", "-n", "hw.memsize"], text=True).strip())
            vm_stat = subprocess.check_output(["vm_stat"], text=True)
            pm = re.search(r"page size of (\d+) bytes", vm_stat)
            page = int(pm.group(1)) if pm else os.sysconf("SC_PAGE_SIZE")
            pages = 0
            for key in ("Pages free", "Pages inactive", "Pages speculative"):
                m = re.search(rf"^{key}:\s+(\d+)\.$", vm_stat, re.MULTILINE)
                if m:
                    pages += int(m.group(1))
            return total, (pages * page if pages else None), None

        if os.name == "nt":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                # AvailPageFile is the commit limit left (RAM + page-file)
                swap = max(0, int(status.ullAvailPageFile)
                           - int(status.ullAvailPhys))
                return (int(status.ullTotalPhys), int(status.ullAvailPhys),
                        swap)
    except Exception:
        pass
    return None, None, None


def get_hardware_info():
    """
    Checks the CPUs and RAM of the machine running pyGuidos.

    Returns
    -------
    dict
        'cpus' (logical CPUs of the system), 'available_cpus' (usable in
        this session), 'total_ram_gb' and 'available_ram_gb' and
        'available_swap_gb' (swap/page-file still free), in GiB (None if
        undetectable).
    """
    total, avail, swap = _read_memory()
    if avail is None and total is not None:
        avail = int(total * 0.8)  # no "available" figure: never assume 100%
    gib = 1024 ** 3
    return {
        "cpus": system_cpus(),
        "available_cpus": available_cpus(),
        "total_ram_gb": round(total / gib, 2) if total else None,
        "available_ram_gb": round(avail / gib, 2) if avail else None,
        "available_swap_gb": round(swap / gib, 2) if swap is not None else None,
    }


def get_raster_info(intiff_path):
    """
    Extracts all required metadata from a GeoTIFF file.

    Parameters
    ----------
    intiff_path : str or Path
        Path to the input GeoTIFF.

    Returns
    -------
    dict
        Dictionary containing:
        - 'profile' (dict): full rasterio profile.
        - 'rows' (int): number of rows.
        - 'cols' (int): number of columns.
        - 'bands' (int): number of bands.
        - 'resX' (float): pixel width.
        - 'resY' (float): pixel height.
        - 'dtype' (str): data type string (e.g. 'uint8').
        - 'is_tiles' (bool): True if it is a tiled Geotiff.
        - 'crs' (str): CRS as Well Known Text.
        - 'epsg' (int or str): EPSG code, 'No georeferencing' if no CRS
                               or 'Unknown' if not resolvable.
        - 'unit' (str): 'metres', 'degrees', or 'pixels' if no CRS.
        - 'bounds' (BoundingBox): raster bounding box.
        - 'cmap' (dict or None): colormap if present, otherwise None.
        - 'tag' (str): TIFFTAG_IMAGEDESCRIPTION value, or '--' if absent.
    """
    with rasterio.open(intiff_path) as src:
        prof = src.profile.copy()

        # Get resolution
        resX, resY = src.res

        # Get projection
        if src.crs is not None:
            unit = "metres" if src.crs.is_projected else "degrees"
            epsg = src.crs.to_epsg(confidence_threshold=20)
            if epsg is None:
                epsg = "Unknown"
        else:
            unit = "pixels"
            epsg = "No georeferencing"

        # Get colormap
        try:
            cmap = src.colormap(1)
        except ValueError:
            # Input raster has no colormap
            cmap = None

        # Check if tiled
        is_tiled = src.profile.get('tiled', False)

        # Tags
        tags = src.tags()
        tag_descr = tags.get('TIFFTAG_IMAGEDESCRIPTION') or "--"

        return {
            "profile": prof,
            "rows": src.height,
            "cols": src.width,
            "bands": src.count,
            "resX": resX,
            "resY": resY,
            "dtype": prof['dtype'],
            "is_tiled": is_tiled,
            "crs": src.crs,
            "epsg": epsg,
            "unit": unit,
            "bounds": src.bounds,
            "cmap": cmap,
            "tag": tag_descr
        }


def save_output_geotiff(output_path, data, profile, colormap_input, tag_descr):
    """
    Standardised writer for all pyGuidos output GeoTIFFs.
    Handles palette color interpretation, GTB metadata tags,
    and colormap application. Accepts both 2D and 3D arrays.

    Parameters
    ----------
    output_path : str or Path
        Path where the output GeoTIFF will be written.
    data : np.ndarray
        Output data array, either 2D (rows, cols) or 3D (bands, rows, cols).
        2D arrays are automatically expanded to 3D before writing.
    profile : dict
        Rasterio profile dictionary used as the base for the output file.
    colormap_input : dict or str or Path
        Colormap source. Either:
        - dict: pre-loaded colormap in rasterio format {value: (r,g,b,a)},
          as returned by MSPA binary.
        - str or Path: path to a colormap .txt file with space-separated
          columns: value r g b, as used by Spatcon-based tools.
    tag_descr : str
        String written to TIFFTAG_IMAGEDESCRIPTION. Encodes the tool ID
        and parameters for later parsing by get_tool_parameters().
    """
    # Update profile for Palette support
    out_profile = profile.copy()
    out_profile.update(
            photometric='palette',
            dtype='uint8',
            nodata=None,
            compress='lzw',
            predictor=2,
            tiled=True,
            blockxsize=256,
            blockysize=256
    )

    # Estimate size in GB (assuming 1 byte per pixel for uint8)
    estimated_gb = (data.nbytes) / (1024**3)
    if estimated_gb > 3.8:
        out_profile.update(bigtiff='YES')
    else:
        out_profile.update(bigtiff='NO')

    # Define standard Guidos tags
    tags = {
        "TIFFTAG_IMAGEDESCRIPTION": tag_descr,
        "TIFFTAG_SOFTWARE": "pyGuidos"
    }

    # Resolve Colormap
    color_map = {}

    # Check if it's a dictionary (MSPA style)
    if isinstance(colormap_input, dict):
        color_map = colormap_input
    # Check if it's a Path or String (Spatcon style)
    elif isinstance(colormap_input, (str, Path)):
        _, color_map = get_colormap(Path(colormap_input))

    # Ensure data is 3D (bands, rows, cols) for rasterio writing
    if data.ndim == 2:
        data = data[np.newaxis, :]

    # Write the file
    with rasterio.open(output_path, 'w', **out_profile) as dst:
        dst.write(data)
        dst.colorinterp = [ColorInterp.palette]
        dst.write_colormap(1, color_map)
        dst.update_tags(**tags)

def get_colormap(cmap_path):
    """
    Get from TXT templates the colormpas for plotting in Matplotlib
    and to save in GeoTiffs.

    Parameters
    ----------
    cmap_path : Path
        The path to a colormap .txt file with space-separated
        columns: value r g b.

    Returns
    -------
    dict, dict
        Two dictionaries with the sequence of R, G, B values to use for
        Matplotlib or to save into GeoTiff.

    """
    plot_color_map = {}
    tiff_color_map = {}
    with open(cmap_path, 'r') as f:
        for line in f:
            parts = line.split()

            if len(parts) >= 4:
                val = int(parts[0])

                # For GeoTiff colormap
                r, g, b = int(parts[1]), int(parts[2]), int(parts[3])
                tiff_color_map[val] = (r, g, b, 255)

                # Normalize 0-255 to 0.0-1.0 for Matplotlib
                rp, gp, bp = int(parts[1])/255, int(parts[2])/255, int(parts[3])/255
                plot_color_map[val] = (rp, gp, bp)

    return plot_color_map, tiff_color_map


def get_pxl_freq(array):
    """
    Counts pixel value frequencies for both 2D and 3D arrays.
    Optimized for large rasters using Numba.

    Parameters
    ----------
    array : np.ndarray
        Input array, either 2D (rows, cols) or 3D (bands, rows, cols).
    """
    # 1. Handle 3D arrays (take first band)
    data = array[0] if array.ndim == 3 else array

    # 2. Histogram size: uint8 is guaranteed to be 0-255; integer label
    #    arrays (int32/int64) need the maximum value.
    flat = data.ravel()
    if data.dtype == np.uint8:
        size = 256
    else:
        size = int(flat.max()) + 1 if flat.size > 0 else 1
        size = max(size, 1)

    # 3. Count in parallel: one partial histogram per Numba thread, summed at
    #    the end (exact). For label arrays with very many values the partial
    #    histograms would need too much memory, so use the serial count.
    nchunks = max(1, min(get_num_threads(), flat.size))
    if size * nchunks * 8 <= 256 * 1024**2:
        counts_array = _pixel_counts_chunked(flat, size, nchunks)
    else:
        counts_array = numba_pixel_counts(data, size=size)

    # 4. Convert results to Counter, skipping zero-count values
    # Note: Using a dictionary comprehension here is efficient for
    # building the Counter from the resulting array.
    counts_dict = {i: count for i, count in enumerate(counts_array) if count > 0}

    return collections.Counter(counts_dict)


@njit(parallel=True, cache=True)
def _pixel_counts_chunked(flat, size, nchunks):
    """
    Parallel exact histogram of a 1D integer array: each of `nchunks`
    contiguous chunks fills its own partial histogram, then the partial
    histograms are summed. Negative values are ignored.
    """
    n = flat.size
    local = np.zeros((nchunks, size), dtype=np.int64)
    for k in prange(nchunks):
        lo = (k * n) // nchunks
        hi = ((k + 1) * n) // nchunks
        for i in range(lo, hi):
            val = flat[i]
            if val >= 0:
                local[k, val] += 1
    counts = np.zeros(size, dtype=np.int64)
    for v in prange(size):
        s = np.int64(0)
        for k in range(nchunks):
            s += local[k, v]
        counts[v] = s
    return counts


@njit(cache=True)
def numba_pixel_counts(data, size=-1):
    flat_data = data.ravel()

    # Phase 1: Determine size if not provided
    if size == -1:
        max_val = 0
        for i in range(flat_data.size):
            if flat_data[i] > max_val:
                max_val = flat_data[i]
        size = int(max_val) + 1

    # Phase 2: Allocation and Counting
    counts_array = np.zeros(size, dtype=np.int64)
    for i in range(flat_data.size):
        val = flat_data[i]
        if val >= 0:
            # We don't need a boundary check if we calculated size or use 256 for uint8
            counts_array[val] += 1

    return counts_array


@njit("uint8[:,:](uint8[:,:], uint8[:])", parallel=True, cache=True)
def remap_array(data, mapping):
    """
    Numba-accelerated reclassification of a 2D array using a lookup table (LUT).

    This function utilizes multi-core parallelism to rapidly remap pixel values
    from an input classification to a target classification. It is designed
    for high-performance processing of large-scale geospatial rasters.

    Parameters
    ----------
    data : ndarray (uint8)
        The input 2D raster array containing the original class codes (e.g., 0-103).
    mapping : ndarray (uint8)
        The lookup table (LUT) array of size 256. The index of the array
        represents the 'old' class, and the value at that index represents
        the 'new' class.

    Returns
    -------
    ndarray (uint8)
        The reclassified 2D array with the same dimensions as the input.

    """
    nrows, ncols = data.shape
    result = np.zeros((nrows, ncols), dtype=np.uint8)

    # prange distributes the rows across all CPU cores
    for i in prange(nrows):
        for j in range(ncols):
            old_val = data[i, j]
            # The mapping variable lookup:
            result[i, j] = mapping[old_val]

    return result


def running_time(start_time, end_time):
    """
    Formats a duration into a human-readable time string.

    Parameters
    ----------
    start_time : float
        Start timestamp from time.time().
    end_time : float
        End timestamp from time.time().

    Returns
    -------
    str
        Formatted duration string, e.g. '2m 3.4s', '1h 5m 2.1s',
        or '0.95 seconds'.
    """

    elapsed = end_time - start_time
    hours, rem = divmod(elapsed, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        run_time = f"{int(hours)}h {int(minutes)}m {seconds:.1f}s"
    elif minutes > 0:
        run_time = f"{int(minutes)}m {seconds:.1f}s"
    else:
        run_time = f"{seconds:.2f} seconds"

    return run_time


def generate_text_report(template_path, output_path, data_dict):
    """
    Fills a .txt template file with computed metrics and writes
    the result to disk. Uses Python str.format() syntax for
    placeholders in the template (e.g. {input_file}, {rows_val}).

    Parameters
    ----------
    template_path : str or Path
        Path to the .txt template file containing format placeholders.
    output_path : str or Path
        Path where the filled report will be written.
    data_dict : dict
        Dictionary mapping placeholder names to their values.
        Missing keys are reported to stdout and the report is not written.
    """
    with open(template_path, 'r') as f:
        template_content = f.read()

    try:
        # Use .format_map to safely handle keys
        report = template_content.format(**data_dict)
        with open(output_path, 'w') as f:
            f.write(report)
    except KeyError as e:
        print(f"Error: Missing key {e} in data dictionary for template.")


def update_time_line(file_path, time_str):
    """
    Finds the line starting with 'Computational time:' in an existing
    .txt report and write the elapsed time.

    Parameters
    ----------
    file_path : str or Path
        Path to the .txt report file to update.
    time_str : str
        Formatted time string as returned by running_time().

    Returns
    -------
    bool
        True if the line was found and updated, False otherwise.
    """
    file_path = Path(file_path)

    try:
        with open(file_path, 'r') as f:
            lines = f.readlines()

        # Pattern: Starts with 'Computational time:', then matches everything to the end of the line
        pattern = r"^(Computational time:\s*).*"

        new_lines = []
        found = False

        for line in lines:
            # re.sub will replace the whole line if the pattern matches
            if re.match(pattern, line):
                new_lines.append(f"Computational time: {time_str}\n")
                found = True
            else:
                new_lines.append(line)

        if found:
            with open(file_path, 'w', encoding='utf-8') as f:
                f.writelines(new_lines)
            return True

        return False
    except Exception:
        return False


def get_tool_parameters(tag_description):
    """
    Parses a GTB TIFFTAG_IMAGEDESCRIPTION string into a dictionary
    of tool ID and parameters. Used to identify the tool and settings
    that generated a GeoTIFF when running standalone stats functions.

    Parameters
    ----------
    tag_description : str
        Tag string in the format 'GTB_TOOLID, <param1,param2,...>, link'.

    Returns
    -------
    dict or None
        Dictionary with 'tool_id' and tool-specific parameter keys, or None
        if the tag is empty or is not a GuidosToolbox tag (i.e. its tool id
        does not start with 'GTB_'). A None result therefore reliably means
        "not a GTB output".
    """
    if not tag_description:
        return None

    # Extract tool_id (first comma-separated field, or the whole tag)
    tool_id = tag_description.split(",")[0].strip()

    # Only GuidosToolbox tags are valid; anything else is not a GTB output.
    if not tool_id.startswith("GTB_"):
        return None

    # Extract parameters
    params_match = re.search(r'<([^>]+)>', tag_description)
    params = [p.strip() for p in params_match.group(1).split(",")] if params_match else []

    # Extract link
    link_match = re.search(r'https?://\S+', tag_description)
    link = link_match.group(0) if link_match else None

    result = {"tool_id": tool_id, "web_link": link}

    if tool_id == "GTB_FOS":
        # Format: "GTB_FOS, <Binary,-1,8,FAD_5,100.000,31>"
        result["tiftype"] = params[0]
        result["for_thres"] = params[1]
        result["connect"] = params[2]
        result["method"] = params[3]
        result["pxlsize"] = params[4]
        result["wsize"] = params[5]

    elif tool_id == "GTB_SPA":
        # Format: "GTB_SPA, <5,6>"
        result["edge_width"] = params[0]
        result["classes"] = params[1]

    elif tool_id == "GTB_MSPA":
        # Format: "GTB_MSPA, <8,1,1,1>"
        result["connectivity"] = params[0]
        result["edge_width"] = params[1]
        result["transition"] = params[2]
        result["int_ext"] = params[3]

    elif tool_id == "GTB_LM":
        # Format: "GTB_LM, <33, bgr>"
        result["wsize"] = params[0]
        result["cmap"] = params[1]

    elif tool_id == "GTB_ACC":
        # Format: "GTB_ACC, <1000,100000,1000000,2000000>"
        result["thresholds"] = params

    return result


def get_gtb_nodata(tiff_path):
    """
    Resolves the correct nodata value for a given GeoTIFF using a
    three-level priority:
    1. GTB output (has GTB tag): returns the GTB convention nodata
       value for that tool.
    2. Non-GTB, nodata not set: returns 0.
    3. Non-GTB, nodata set: returns the tiff's own nodata value.

    Parameters
    ----------
    tiff_path : str or Path
        Path to the input GeoTIFF.

    Returns
    -------
    int
        The resolved nodata value to use for masking operations.
    """
    GTB_NODATA = {
        "GTB_MSPA": 129,
        "GTB_SPA":  129,
        "GTB_FOS":  102,
        "GTB_FOSCHANGE": 254,
        "GTB_ACC":  129,
        "GTB_LM":   0,
    }

    info = get_raster_info(tiff_path)

    # Priority 1: GTB output
    if info["tag"] and info["tag"] != "--":
        tool_params = get_tool_parameters(info["tag"])
        if tool_params and tool_params.get("tool_id") in GTB_NODATA:
            return GTB_NODATA[tool_params["tool_id"]]

    # Priority 2 & 3: non-GTB
    return info["profile"].get("nodata") or 0


def log_msg(verbose, message):
    """
    Print function log. If verbose is False, it passes silently.
    """
    if not verbose:
        return

    print(message, flush=True)


def get_tif_colormap(tiff_path):
    """
    Reads the embedded GTB colormap from a pyGuidos output GeoTIFF
    and returns a matplotlib ListedColormap and Normalize.
    """
    # Imported here so that tools without plots do not load matplotlib
    from matplotlib.colors import ListedColormap, Normalize

    with rasterio.open(tiff_path) as src:
        cmap_dict = src.colormap(1)

    colors = np.zeros((256, 4), dtype=np.float32)
    for val, rgba in cmap_dict.items():
        if 0 <= val < 256:
            colors[val] = [c / 255.0 for c in rgba]

    cmap = ListedColormap(colors)
    norm = Normalize(vmin=0, vmax=255)

    return cmap, norm


def citation():
    """Prints the recommended scientific citations for pyguidos."""
    cite_text = """
================================================================
RECOMENDED CITATIONS
================================================================

FOR PYGUIDOS:
Caudullo G., Vogt P., Soille P., 2026. PyGuidos, A Python
implementation of Guidos spatial pattern analysis.
JOSS in review

FOR METHODOLOGY:
Vogt P., Riitters K. (2017). GuidosToolbox: universal digital 
image object analysis. European Journal of Remote Sensing, 50, 
1, pp. 352-361. doi: 10.1080/22797254.2017.1330650

================================================================
    """
    print(cite_text)
    return cite_text
