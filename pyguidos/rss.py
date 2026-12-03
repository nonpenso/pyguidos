import time
from pathlib import Path
import warnings

import rasterio
from rasterio.errors import NotGeoreferencedWarning
import numpy as np

from . import utils
from . import engine
from . import checks
from . import estimators
from . import TEMPL_DIR

# Ignore if input raster has no georeference
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)

def rss(
    in_tiff,
    outdir=None,
    stat_files=True,
    verb=False
    ):
    """
    Performs Restoration Status Summary (RSS) analysis on a binary or
    multi-class raster. Computes patch-based habitat network indices
    including Degree of Coherence (COH) and Restoration Potential (RPOT),
    providing a summary of habitat network status based on patch size
    distribution.

    Parameters
    ----------
    in_tiff : str or Path
        Path to the input GeoTIFF. Must be uint8 with values:
        0 = NoData, 1 = Background, 2 = Foreground.
        Optional: 3 = Background class 2, 4 = Background class 3.
    outdir : str or Path, optional
        Directory for output files. Must already exist (it is not created).
        Defaults to the input file's directory.
    stat_files : bool, optional
        If True (default), writes statistics to a .txt report file.
    verb : bool, optional
        If True, prints progress messages. Default False.

    Returns
    -------
    dict
        Nested dictionary with three keys:
        - 'output paths' (dict or None): paths to generated output file
          ('path txt'), or None if stat_files=False.
        - 'input stats' (dict): pixel counts for foreground, background,
          and missing pixels.
        - 'output stats' (dict): dictionary with the patch size statistics
          and connectivity indices (ECA, COH, CNOA, RPOT, RAC).

    Output Files
    ------------
    - <in_name>_rss.txt : statistics report
    """
    start_time = time.time()
    
    # Log
    utils.log_msg(verb, "[   START   ]  Verifying input raster...")

    # Initialize Paths and Metadata
    in_tiff = Path(in_tiff).resolve()
    outdir = Path(outdir).resolve(strict=True) if outdir else in_tiff.parent
    in_name = in_tiff.stem
    out_name = f"{in_name}_rss"
    info = utils.get_raster_info(in_tiff)
    if info["epsg"] == "No georeferencing":
        warnings.warn(
            f"{in_name} has no spatial georeferencing CSR. "
            "Processing will continue using pixel-based units.",
            category=UserWarning, stacklevel=2)

    # Pre-check: warn (never block) if the run is long or exceeds the hardware
    estimators.check_resources("rss", int(info["rows"]) * int(info["cols"]))

    # Read the input Geotiff
    with rasterio.open(in_tiff) as src:
        input_data = src.read(1)

    # Get the pixel counting
    input_pxl_freq = utils.get_pxl_freq(input_data)

    # Input Geotiff validations
    checks.validate_fmap_input(list(input_pxl_freq.keys()), info["bands"], info['dtype'], allow_34=True)

    # Downcast to uint8 after validation
    if input_data.dtype != np.uint8:
        input_data = input_data.astype(np.uint8)

    # Log
    utils.log_msg(verb, "[    OK     ]  Input raster verified.")

    try: 
        # Log
        utils.log_msg(verb, "[   START   ]  Computing RSS...")
        
        # Get patch size frequencies
        labeled_array, lab_pxl_freq = engine.labelling_array(input_data, 2)
        
        # Log
        utils.log_msg(verb, "[    OK     ]  RSS computed.")
        utils.log_msg(verb, "[   START   ]  Generating statistics")  

        # Counting pixel per input class
        fgrnd = input_pxl_freq.get(2, 0)
        bgrnd = input_pxl_freq.get(1, 0)
        bgr3 = input_pxl_freq.get(3, 0)
        bgr4 = input_pxl_freq.get(4, 0)
        ndata = input_pxl_freq.get(0, 0)
    
        # Counting output pixels per patch
        patch_sizes = [count for pid, count in lab_pxl_freq.items() if pid > 0]
    
        # Computing indicies
        tot_pch = len(patch_sizes)
        avg_size = np.mean(patch_sizes)
        median_size = np.median(patch_sizes)
        largest_size = np.max(patch_sizes)
    
        sizes_array = np.array(patch_sizes, dtype=np.float64)
        total_area = fgrnd + bgrnd
        RAC = (fgrnd / total_area * 100) if total_area > 0 else 0.0
        ECA = float(np.sqrt(np.sum(sizes_array**2)))
        COH = (ECA / fgrnd) * 100 if fgrnd > 0 else 0.0
        denom = fgrnd**2 - ECA**2
        if np.isclose(denom, 0):
            CNOA = -9999
        else:
            CNOA = 1.0 + ((2.0 * fgrnd * ECA**2)/denom)
        RPOT = 100 - COH

        if stat_files:

            ### TXT Template Reporting ###
            content = {
                "input_file": in_tiff.name,
                "epsg_code": info["epsg"],
                "unit_type": info["unit"],
                "resolx": info["resX"],
                "resoly": info["resY"],
                "rows_val": info["rows"],
                "cols_val": info["cols"],
                "tot_pxl": info["rows"] * info["cols"],
                "foreg_pxl": fgrnd,
                "backg_pxl": bgrnd,
                "miss_pxl": ndata,
                "spec3_pxl": bgr3,
                "spec4_pxl": bgr4,
    
                "output_file": f'{out_name}.txt',
    
                "tot_pch": tot_pch,
                "avg_pch": f"{avg_size:.1f}",
                "med_pch": median_size,
                "lar_pch": largest_size,
    
                "CNOA_val": int(round(CNOA)),
                "ECA_val": int(round(ECA)),
                "RAC_val": f"{RAC:.3f}",
                "COH_val": f"{COH:.3f}",
                "RPOT_val":  f"{RPOT:.3f}",
    
                "comp_time": f"{utils.running_time(start_time, time.time())}"
            }
    
            txt_file = outdir / f'{out_name}.txt'
            utils.generate_text_report(TEMPL_DIR / 'rss_templ.txt', txt_file, content)
    
        # Statistic dictionaries
        path_stats_dict = None
        if stat_files:
            path_stats_dict = {
                "path txt" : str(txt_file)
                }
        input_stats_dict = {
            "foreground pxl" : int(fgrnd),
            "background pxl" : int(bgrnd),
            "missing pxl" : int(ndata),
            "backgr3 pxl" : int(bgr3),
            "backgr4 pxl" : int(bgr4)
            }
        output_stats_dict = {
            "total patches": int(tot_pch),
            "average patch size": float(avg_size),
            "median patch size": float(median_size),
            "largest patch size": int(largest_size),
            "CNOA": int(round(CNOA)),
            "ECA": int(round(ECA)),
            "RAC": float(RAC),
            "COH": float(COH),
            "REST_POT": float(RPOT)
            }
        stats_dict = {
            "output paths" : path_stats_dict,
            "input stats" : input_stats_dict,
            "output stats" : output_stats_dict
                      }
    
        # Computational time and log
        time_str = utils.running_time(start_time, time.time())
        utils.log_msg(verb, "[    OK     ]  Statistics complete and files saved.") 
        utils.log_msg(verb, f"\n>>> RSS task finished in {time_str}") 
    
        return stats_dict

    except Exception as e:
        print(f"Error during run: {e}")
        raise # Still show the error
