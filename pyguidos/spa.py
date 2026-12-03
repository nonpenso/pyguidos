import sys
import time
from pathlib import Path
import warnings

import rasterio
from rasterio.errors import NotGeoreferencedWarning

from . import engine
from . import utils
from . import checks
from . import estimators
from . import TEMPL_DIR

# Ignore if input raster has no georeference
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)


def spa(in_tiff,
         edge_width,
         classes=6,
         outdir=None,
         statists=True,
         stat_files=True,
         verb=False):
    """
    Performs the Simplified Pattern Analysis (SPA) on a binary raster, a
    streamlined version of the MSPA approach. SPA classifies foreground pixels
    into structural categories based on their spatial context, offering
    four different classification levels (2, 3, 5, or 6 classes).

    Parameters
    ----------
    in_tiff : str or Path
        Path to the input GeoTIFF. Must be uint8 with values:
        0 = NoData, 1 = Background, 2 = Foreground.
    edge_width : int
        Width of the edge zone in pixels. Must be >= 1.
    classes : int, optional
        Number of morphological classes in the output. Default 6.
        2 = Contiguous (17) and Margin (1)
        3 = Core (17), Margin (1), Core Opening (100)
        5 = Core (17), Edge (3), Perforation (5), Margin (1), Core Opening (100)
        6 = Core (17), Edge (3), Perforation (5), Margin (1), Islet (9)
            Core Opening (100)
    outdir : str or Path, optional
        Directory for output files. Must already exist (it is not created).
        Defaults to the input file's directory.
    statists : bool, optional
        If True (default), computes and returns statistics.
    stat_files : bool, optional
        If True (default), writes statistics to a .txt report file.
    verb : bool, optional
        If True, prints progress messages. Default False.

    Returns
    -------
    dict
        Nested dictionary with three keys:
        - 'output paths' (dict or None): paths to generated output files
          ('path tif', 'path txt'), or None if stat_files=False.
        - 'input stats' (dict): pixel counts for foreground, background
          and missing pixels.
        - 'output stats' (dict): per-class pixel counts for the SPA classes.

    Output Files
    ------------
    - <in_name>_spa_<edge_width>_<classes>.tif : SPA result
    - <in_name>_spa_<edge_width>_<classes>.txt : statistics report
    """
    start_time = time.time()

    # Log
    utils.log_msg(verb, "[   START   ]  Verifying input raster...")

    # Validate parameters
    checks.validate_spa_params(edge_width, classes)

    # Initialize Paths and Metadata
    in_tiff = Path(in_tiff).resolve()
    outdir = Path(outdir).resolve(strict=True) if outdir else in_tiff.parent
    in_name = in_tiff.stem
    out_name = in_name + f'_spa_{edge_width}_{classes}'
    info = utils.get_raster_info(in_tiff)
    if info["epsg"] == "No georeferencing":
        warnings.warn(
            f"{in_name} has no spatial georeferencing CSR. "
            "Processing will continue using pixel-based units.",
            category=UserWarning, stacklevel=2)

    # Pre-check: warn (never block) if the run is long or exceeds the hardware
    estimators.check_resources("spa", int(info["rows"]) * int(info["cols"]))

    # Read input Geotif
    with rasterio.open(in_tiff) as src:
        input_data = src.read(1)

    # Get the pixel counting
    input_pxl_freq = utils.get_pxl_freq(input_data)

    # Input Geotiff validations
    checks.validate_fmap_input(list(input_pxl_freq.keys()), info["bands"], info['dtype'], allow_34=False)

    # Log
    utils.log_msg(verb, "[    OK     ]  Input raster verified.")

    try:
        # Log
        utils.log_msg(verb, "[   START   ]  Computing SPA...")

        # Compute SPA
        spa_array = engine.compute_spa(input_data, edge_width, classes)

        # Save Final Geotiff with Palette and Tags
        weblink = 'https://forest.jrc.ec.europa.eu/en/activities/lpa'
        tag_descr = f"GTB_SPA, <{edge_width},{classes}>, {weblink}"
        cmap_path = TEMPL_DIR / "spa_colormap.txt"
        out_tiff = outdir / f"{out_name}.tif"
        utils.save_output_geotiff(out_tiff, spa_array, info['profile'], cmap_path, tag_descr)

        # Log
        utils.log_msg(verb, "[    OK     ]  SPA computed.")

        # Statistics and Reporting
        stats_dict = None
        if statists:
            # Log
            utils.log_msg(verb, "[   START   ]  Generating statistics and saving GeoTIFF...")

            minfo = utils.get_raster_info(out_tiff)
            spa_pxl_freq = utils.get_pxl_freq(spa_array)
            stats_dict = _get_spa_stats(spa_freq = spa_pxl_freq,
                                        tiff_info = minfo,
                                        outfile = stat_files,
                                        out_name=out_name,
                                        out_dir = outdir,
                                        source_tiff = in_tiff)

        # Computational time
        time_str = utils.running_time(start_time, time.time())
        if statists:
            txt_file = txt_file = outdir / f'{out_name}.txt'
            utils.update_time_line(txt_file, time_str)
            utils.log_msg(verb, "[    OK     ]  Statistics complete and files saved.")

        # Log
        utils.log_msg(verb, f"\n>>> SPA task finished in {time_str}")

        return stats_dict

    except Exception as e:
        print(f"Error during run: {e}")
        raise # Still show the error


def spa_stats(spa_tiff, stat_files = True, outdir = None, source_tiff=None):
    """
    Computes statistics for an existing SPA result GeoTIFF. Can be called
    independently on a previously generated MSPA output, or is invoked
    automatically by spa() when statists=True.

    Parameters
    ----------
    spa_tiff : str or Path
        Path to the SPA result GeoTIFF. Must contain a valid GTB_SPA
        metadata tag in the TIFFTAG_IMAGEDESCRIPTION field.
    stat_files : bool, optional
        If True (default), writes statistics to a .txt report file.
    outdir : str or Path, optional
        Directory for output files. Must already exist (it is not created).
        Defaults to the input file's directory.
    source_tiff : str or Path, optional
        Path to the original input GeoTIFF used to generate the SPA result.
        Used only to report the source filename in the statistics report.
        Default None.

    Returns
    -------
    dict
        Nested dictionary with three keys:
        - 'output paths' (dict or None): paths to generated output files
          ('path tif', 'path txt'), or None if stat_files=False.
        - 'input stats' (dict): pixel counts for foreground, background
          and missing pixels.
        - 'output stats' (dict): per-class pixel counts for the SPA classes.

        Note: 'output paths' is None when stat_files=False. All other keys
        are always populated regardless of stat_files.

    Output Files
    ------------
    - <spa_tiff_stem>.txt : statistics report
    """

    start_time_stat = time.time()

    # Read metadata
    spa_tiff = Path(spa_tiff)
    minfo = utils.get_raster_info(spa_tiff)

    # Not a GuidosToolbox output: no tag, or a tag whose tool id is not GTB_*.
    tool_params = utils.get_tool_parameters(minfo["tag"])
    if tool_params is None:
        sys.exit("ERROR: The input Geotiff is not a GuidosToolbox output "
                 "(no valid GTB metadata found).")

    # A GTB output, but produced by a different tool.
    tool_id = tool_params.get("tool_id")
    if tool_id != "GTB_SPA":
        sys.exit(f"ERROR: The input Geotiff is a '{tool_id}' output, "
                 "spa_stats requires a 'GTB_SPA' result file.")

    # Define input and output file names
    out_name = Path(spa_tiff).stem
    # Stop early (before any computation) if outdir does not exist
    outdir = Path(outdir).resolve(strict=True) if outdir else spa_tiff.parent
    source_tiff = Path(source_tiff) if source_tiff else None

    # SPA pixel counting
    with rasterio.open(spa_tiff) as src:
        spa_data = src.read(1)
    spa_pxl_freq = utils.get_pxl_freq(spa_data)

    # Get statistics
    stats_dict = _get_spa_stats(spa_freq = spa_pxl_freq,
                                tiff_info = minfo,
                                outfile = stat_files,
                                out_name = out_name,
                                out_dir = outdir,
                                source_tiff = source_tiff)

    # Computational time
    time_str = utils.running_time(start_time_stat, time.time())
    if stat_files:
        txt_file = outdir / f'{out_name}.txt'
        utils.update_time_line(txt_file, time_str)
        # Report the real GeoTIFF location (it may differ from outdir)
        stats_dict["output paths"]["path tif"] = str(spa_tiff)

    return stats_dict


def _get_spa_stats(spa_freq,
                   tiff_info,
                   outfile=True,
                   out_name=None,
                   out_dir=None,
                   source_tiff=None):
    """
    Get the SPA statistics.
    """

    # Get SPA parameters
    tool_params = utils.get_tool_parameters(tiff_info["tag"])
    edge_width = tool_params["edge_width"]
    classes = tool_params["classes"]

    # Define input and output file names
    source_tiff = Path(source_tiff) if source_tiff else None

    # Counting pixel per SPA class
    core = spa_freq[17]
    isle = spa_freq[9]
    edge = spa_freq[3]
    perf = spa_freq[5]
    marg = spa_freq[1]


    bgrnd = spa_freq[0]
    cor_opn = spa_freq[100]

    ndata = spa_freq[129]
    fgrnd = core + isle + edge + perf + marg
    
    core_r = core/fgrnd*100 if fgrnd >0 else 0
    isle_r = isle/fgrnd*100 if fgrnd >0 else 0
    edge_r = edge/fgrnd*100 if fgrnd >0 else 0
    perf_r = perf/fgrnd*100 if fgrnd >0 else 0
    marg_r = marg/fgrnd*100 if fgrnd >0 else 0

    if classes == '2':
        out_freq = {"1 Contiguous (17)" : int(core),
                    "2 Margin (1)" : int(marg),
                    "3 Background (0)" : int(bgrnd),
                    "4 Missing (129)" : int(ndata)}
    elif classes == '3':
        out_freq = {"1 Core (17)" : int(core),
                    "2 Margin (1)" : int(marg),
                    "3 Core-opening (100)": int(cor_opn),
                    "4 Background (0)" : int(bgrnd),
                    "5 Missing (129)" : int(ndata)}
    elif classes == '5':
        out_freq = {"1 Core (17)" : int(core),
                    "2 Edge (3)" : int(edge),
                    "3 Perforation (5)" : int(perf),
                    "4 Margin (1)" : int(marg),
                    "5 Core-opening (100)": int(cor_opn),
                    "6 Background (0)" : int(bgrnd),
                    "7 Missing (129)" : int(ndata)}
    elif classes == '6':
        out_freq = {"1 Core (17)" : int(core),
                    "2 Edge (3)" : int(edge),
                    "3 Perforation (5)" : int(perf),
                    "4 Islet (9)" : int(isle),
                    "5 Margin (1)" : int(marg),
                    "6 Core-opening (100)": int(cor_opn),
                    "7 Background (0)" : int(bgrnd),
                    "8 Missing (129)" : int(ndata)}

    if outfile:
        ### TXT Template Reporting ###

        if classes == '2':
            r1 = f"Contiguous    17         {core:>11}     {core_r:8.3f}"
            r2 = f"Margin        1          {marg:>11}     {marg_r:8.3f}"
            table_body = "\n".join([r1,r2])
        elif classes == '3':
            r1 = f"Core          17         {core:>11}     {core_r:8.3f}"
            r2 = f"Margin        1          {marg:>11}     {marg_r:8.3f}"
            table_body = "\n".join([r1,r2])
        elif classes == '5':
            r1 = f"Core          17         {core:>11}     {core_r:8.3f}"
            r2 = f"Edge          3          {edge:>11}     {edge_r:8.3f}"
            r3 = f"Perforation   5          {perf:>11}     {perf_r:8.3f}"
            r4 = f"Margin        1          {marg:>11}     {marg_r:8.3f}"
            table_body = "\n".join([r1,r2,r3,r4])
        elif classes == '6':
            r1 = f"Core          17         {core:>11}     {core_r:8.3f}"
            r2 = f"Edge          3          {edge:>11}     {edge_r:8.3f}"
            r3 = f"Perforation   5          {perf:>11}     {perf_r:8.3f}"
            r4 = f"Islet         9          {isle:>11}     {isle_r:8.3f}"
            r5 = f"Margin        1          {marg:>11}     {marg_r:8.3f}"
            table_body = "\n".join([r1,r2,r3,r4,r5])

        content = {
            "input_file": source_tiff.name if source_tiff else "n/a",
            "epsg_code": tiff_info["epsg"],
            "unit_type": tiff_info["unit"],
            "resolx": tiff_info["resX"],
            "resoly": tiff_info["resY"],
            "rows_val": tiff_info["rows"],
            "cols_val": tiff_info["cols"],
            "tot_pxl": tiff_info["rows"] * tiff_info["cols"],
            "foreg_pxl": fgrnd,
            "backg_pxl": bgrnd,
            "miss_pxl": ndata,

            "edge_w":edge_width,
            "clas_n":classes,

            "output_file": f"{out_name}.tif",
            "table_rows": table_body,

            "cor_opn_val":cor_opn,
            "bgr_val":bgrnd,
            "ndata_val":ndata,
        }

        txt_file = out_dir / f'{out_name}.txt'
        utils.generate_text_report(TEMPL_DIR / 'spa_templ.txt', txt_file, content)

    # Statistic dictionaries
    path_stats_dict = None
    if outfile:
        path_stats_dict = {
            "path tif" : str(out_dir / f"{out_name}.tif"),
            "path txt" : str(txt_file)
            }
    input_stats_dict = {
        "foreground pxl" : int(fgrnd),
        "background pxl" : int(bgrnd),
        "missing pxl" : int(ndata)
        }
    output_stats_dict = {
        "class freq" : {k:int(v) for k,v in out_freq.items()}
        }
    stats_dict = {
        "output paths" : path_stats_dict,
        "input stats" : input_stats_dict,
        "output stats" : output_stats_dict
                  }

    return stats_dict
