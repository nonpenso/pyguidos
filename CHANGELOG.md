# Changelog

All notable changes to pyGuidos are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
pyGuidos uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [2.7.1] - 2026-12-16

### Overview
Patch release. The documentation (`docs/index.rst`) used a wrong variable name (`OUT_DIR` instead of `out_dir`) in the `extract_by_polygon()` example, now corrected, and the JOSS paper was updated after the editor's final checks. No change to the analysis code.

### Fixed
- `docs/index.rst`: in the `extract_by_polygon()` example, `OUT_DIR` is now `out_dir`.

### Changed
- `paper/`: paper updated after the editor's final checks.
- `check_resources()` warning: the pixel count and available CPUs are now labelled.

---

## [2.7.0] - 2026-12-09

### Overview
Version 2.7.0 turns pyGuidos into a pure-Python package: the compiled miallib C extension is replaced by a Numba-based MSPA engine (`pyguidos/engine_mspa.py`) that gives pixel-identical results to the current GuidosToolbox C implementation on the reference maps. A single universal wheel replaces the per-platform wheels. All analysis tools now check the expected memory and computing time before the run and issue a warning, never blocking. The package is distributed under the GPLv3 only.

### Added
- `pyguidos/engine_mspa.py`: the MSPA computation engine.
- `pyguidos/estimators.py`: peak memory and computing time estimators, calibrated on benchmarks. `mspa()`, `spa()`, `frag()`, `frag_gray()`, `frag_change()`, `landmos()`, `acc()` and `rss()` now issue a `UserWarning` before the run if it is expected to last more than about 10 minutes, to exceed the free RAM or to exceed RAM plus swap. The warning never blocks the run.
- `utils.get_hardware_info()`, `utils.available_cpus()`, `utils.system_cpus()`: detect CPUs, RAM and free swap/page-file. On Linux the memory limits of the container or cgroup (Docker, Kubernetes, SLURM; cgroup v1 and v2) are respected, so the warnings reflect what the process can really use.
- Tests for the MSPA engine (pure-Python reference ports compared with the Numba kernels, morphological building blocks, all parameter combinations of `mspa()`), the estimators and the OS-specific hardware detection. Test coverage rose from 83% to 95% (measured with `NUMBA_DISABLE_JIT=1`).

### Changed
- `mspa()` now uses a pure-Python MSPA engine (NumPy, SciPy, Numba; a port of the miallib algorithm) instead of the bundled C extension.
- pyGuidos is now a pure-Python package: a single universal wheel replaces the per-platform wheels, and no C compiler is needed. `setup.py` was removed (build configuration is in `pyproject.toml`).
- `mspa()` threads are now controlled by `NUMBA_NUM_THREADS` (`OMP_NUM_THREADS` no longer applies).
- Memory figures in the README and the documentation replaced by measured values (peak memory per raster pixel): `mspa` about 24-33 x, `spa` about 22-32 x, `acc` about 10 x, `rss` about 6 x, `landmos` about 3 x, `frag`, `frag_gray` and `frag_change` about 2.3-2.5 x the raster size, plus 1.3-1.45 GiB of fixed overhead. The measurements were made on Windows (20 cores) and Linux (150 cores).
- The first `mspa()` call after installation includes the one-off Numba compilation of the engine (about 10 s).

### Removed
- Vendored miallib C sources, OpenMP wrappers and the `pyguidos._mspa` package.
- Build-time dependency on NumPy and a C compiler; runtime dependency `intel-openmp`.

---

## [2.6.5] - 2026-11-25

### Overview
Version 2.6.5 is a consistency and robustness release following a full code and documentation review: bug fixes in statistics and reports, stricter and more predictable input/output handling, clearer report templates and aligned documentation.

### Changed
- **Output directories are never created:** `outdir` (all tools and `*_stats()` functions) and `output_dir` (`extract_by_polygon()`) must already exist; a missing folder stops the run with `FileNotFoundError` before any computation.
- **`landmos()` / `landmos_stats()`:** `'output stats'['pxl numb 19cl']` now lists all 20 classes with labelled keys (`'0-NoData'`, `'1-A'`, ... `'19-DD'`); `'pxl numb 103cl'` keeps integer keys.
- **Report templates:** concise captions explaining each table and index; Landscape Mosaic 19-class table gains a PIXEL NUMBER column; all percentages and indices use 3 decimals.
- **Notebooks:** default output folder moved from the package location to `~/pyguidos_output`, configuration stored in `~/.pyguidos_notebook_config` (writable on Linux, Windows and macOS).
- **Much faster moving-window tools, identical results:** FAD/FAC/FED (`frag()`), their grayscale versions (`frag_gray()`) and the Landscape Mosaic (`landmos()`) now share one engine that keeps running window sums over blocks of whole image rows (in parallel, no tiling) instead of re-reading the whole window for every pixel. The cost no longer grows with the window size. Kernels on Norway (360 Mpx): FAD w27 2.6 s -> 0.1 s, FED8 w27 12.6 s -> 0.3 s, FAD w101 30.5 s -> 0.1 s, FAC8 w101 118 s -> 0.3 s; full `frag()` FAD w101 34.6 s -> 3.5 s. Output verified pixel-identical to the previous kernels.
- **Multi-core MSPA (`mspa()`) on Linux and Windows, identical results:** the OpenMP loops already present in the vendored miallib sources are now enabled at build time (miallib itself is unchanged). Linux: all loops (`-fopenmp`). Windows: classic `/openmp` (redistributable `vcomp140.dll`, bundled in the wheels by `delvewheel`) for the distance transform, erosions/dilations and `ced`, through small wrappers in `pyguidos/_mspa/omp/`. macOS stays single-threaded. Norway (360 Mpx) on Windows: 181 s -> 108 s; output verified identical on 68 parameter/map combinations. `OMP_NUM_THREADS` limits the threads; `PYGUIDOS_NO_OPENMP=1` forces a serial build. The cibuildwheel test now runs MSPA and a Numba kernel in the same process (`tests/ci_smoke.py`).
- **CPU threads documented:** new "CPU cores and threads" section (README and docs) on `NUMBA_NUM_THREADS` and `OMP_NUM_THREADS`.
- **Faster pixel counting and Fragmentation change, identical results:** `utils.get_pxl_freq()` (used by all statistics) counts in parallel with exact per-thread histograms (Norway uint8 map: 0.78 s -> 0.03 s; patch labels: 0.52 s -> 0.11 s). `frag_change()` processes strips of 1024 full rows instead of single 256x256 tiles, with multi-threaded GDAL (de)compression (`NUM_THREADS=ALL_CPUS`) and a parallel change kernel whose transition counts are summed from per-thread matrices (Norway: full `frag_change()` 5.6 s -> 2.6 s).
- **Faster SPA (`spa()`), identical results:** the five Euclidean distance transforms are replaced by an exact, parallel squared-distance test (whole image lines, no tiling) and the morphological reconstruction by a connected-component selection. About 7-8x faster (Norway, 360 Mpx: 259 s -> 34 s) with lower memory use; output verified pixel-identical to the previous version.
- **Faster `import pyguidos` (lazy loading):** analysis modules and their heavy dependencies (numba, rasterio, scipy, scikit-image, matplotlib, geopandas) are imported only when a function is first used; `import pyguidos` drops from ~2.6 s to ~0.2 s. Usage is unchanged (`pg.frag(...)`, `from pyguidos import frag`, `from pyguidos import *`). Tools that draw no plots no longer load matplotlib.
- **Numba threading:** the threading layer is now set before Numba is imported, via a priority list (`tbb`/`omp`/`workqueue` per OS); a user-defined `NUMBA_THREADING_LAYER` is respected. The cache folder is passed via `NUMBA_CACHE_DIR` (a user-defined value is respected); the unused `RELEASE_GIL` setting and the `pyguidos.config` attribute were removed.
- **Validation:** NumPy integers (e.g. `np.int64`) are accepted for window size, edge width, thresholds and `for_threshold`; booleans and floats are rejected. `acc()` thresholds must be unique.
- Vendored `miallib` configuration header updated to v2.0.0, matching the vendored sources.

### Fixed
- `landmos()` / `landmos_stats()` no longer crash with `stat_files=False`.
- `get_gtb_nodata()` now knows SPA (129) and Fragmentation change (254) outputs, so `extract_by_polygon()` fills masked areas correctly.
- `frag_gray()`: out-of-range integer values (< 0 or > 100) are set to NoData before the `uint8` cast, instead of wrapping into valid classes.
- Standalone `*_stats()` functions report the real input GeoTIFF path in `'path tif'`.
- `acc()` threshold validation accepts NumPy arrays (previously always rejected).
- `extract_by_polygon()`: features with NULL geometry are skipped; duplicate names get a numeric suffix instead of overwriting; unsafe filename characters are replaced.
- Reports: Fragmentation change "B" missing count; SPA percentages exclude Core-Opening; Fragmentation change REL DIFF is now in %; Landscape Mosaic lists both real output files (no doubled suffix in `landmos_stats()`); RSS refers to its `.txt` report; typos (PARAMETERS, Critical, pixels).
- `citation()` text and typos.
- Notebook 05: method comparison uses the threshold=30 FAD result; FAC histogram label.

### Documentation
- Examples use the placeholder `path/to/existing_folder/`; wrong `frag_stats()` argument and Landscape Mosaic example corrected.
- Docstrings aligned with the API (`stat_files`, required `method`, SPA outputs, RSS return type, `outdir` must exist).
- Input-format, dependency versions, author name, Bug Tracker URL, memory usage figures, function counts and version numbers aligned across README, docs, `pyproject.toml`, paper and `CITATION.cff`.
- Docs build requirements completed (`pypandoc`, `nbsphinx`).

### Repository
- Removed stale `progs/*` package-data entry.
- Removed executable flag from all tracked files.
- `docs/notebooks/` is no longer tracked (copied from `notebooks/` at docs build time).
- New tests for the fixes above.

---

## [2.6.4] - 2026-11-06

### Added
- Interactive Example Workflows: Integrated a dedicated Examples section into the Sphinx documentation website, automatically harvesting and rendering the core analysis notebooks (`nbsphinx`) directly into the documentation tree.
- Google Colab Integration: Added official "Open in Colab" badges to the top of all example notebooks and implemented automatic `pyguidos` installation blocks within the notebooks to ensure seamless cloud execution.
- Statement of Need: Added a comprehensive **Statement of Need** section to both the repository `README.md` and the online documentation website. This details the architectural evolution from legacy GUI/bash binaries to high-performance native Python (with Numba JIT acceleration), highlights policy relevance to the EU Nature Restoration Regulation (NRR) and Foreground Area Density (FAD) metric, and defines the target audience.

### Changed
- Optimized Raster Output Handling: Updated `save_output_geotiff` to explicitly enforce `tiled=True` and standard block sizes (`256x256`) on all output GeoTIFF files. This ensures optimal spatial performance and completely eliminates GDAL warning messages regarding block size and strip configurations.
- Updated the vendored `miallib` MSPA sources to the latest upstream v2.0.0, which fixes the border/corner handling (symmetric border propagation and corner filling) and uses a 64-bit squared Euclidean distance transform to avoid stray class values on very large images. The Windows portability patches (guarded `unistd.h`, pointer-sized FIFO queue for 64-bit Windows) were re-applied, and the MSPA bridge now selects the 32- or 64-bit distance transform automatically from the image size.

---

## [2.6.3] - 2026-10-09

### Added
- Prebuilt wheels (with the compiled MSPA C extension) are now published for Python 3.10-3.14 on Windows x64, Linux x86_64, Linux aarch64 and macOS arm64 (Apple Silicon).

### Changed
- Wheels are built and tested with `cibuildwheel` in a GitHub Actions workflow that is started manually.

### Notes
- No wheels for Intel Macs (x86_64) or musl-based Linux (e.g. Alpine). Those platforms install from the source distribution and need a C compiler. On Intel Macs, `numba` and `llvmlite` have no wheels either.

---

## [2.6.2] - 2026-10-08

### Fixed
- **CI/CD Pipeline & Wheel Builds:** Resolved Linux binary wheel build failures in GitLab CI (`build_wheels_linux`).
- Switched CI image environment to `docker:24.0.7` with Python venv to resolve missing Docker CLI issues inside the runner.
- Corrected `docker:dind` service configurations and host networking (`DOCKER_HOST`) for multi-arch ARM64 (`aarch64`) and x86_64 builds via `cibuildwheel`.

---

## [2.6.1] - 2026-10-08

### Overview
Version 2.6.1 processes also geotiff files without georeferencing. The `mspa.c` within `miallib` C library of Soille and Vogt has been updated to version 2.4.

### Added
- **All functions** check if the input geotiff files have no CRS info and warn with a message of georeferencing absence. 
- New function **`utils.get_raster_info()`** in case of no CRS, then `epsg="No georeferencing"` and `unit="pixels"`.

---

## [2.6.0] - 2026-09-21

### Overview
Version 2.6.0 reintroduces full **Morphological Spatial Pattern Analysis (MSPA)** via `pg.mspa()`. Unlike the previous binary-wrapper approach, MSPA is now provided as an internal compiled Python extension built from the original `miallib` C sources of Soille and Vogt, vendored inside the package. The output is **bit-identical** to the GuidosToolbox (GTB) MSPA result for the same parameters, and the extension is built cross-platform via `cibuildwheel` so installation stays a plain `pip install pyguidos`.

### Added
- **`mspa()` function**: Full MSPA segmentation of a binary pattern into the mutually exclusive morphological classes (core, islet, edge, perforation, bridge, loop, branch and their internal/external variants). Parameters: `connectivity` (4/8), `edge_width`, `transition`, `intext`. Writes a palette GeoTIFF and a `.txt` statistics report matching the GTB layout.
- **`mspa_stats()` function**: Standalone statistics computation from an existing MSPA output GeoTIFF carrying the `GTB_MSPA` metadata tag, mirroring the other `*_stats()` functions.
- **Vendored MSPA engine**: The required subset of the `miallib` C library (20 source files + headers) is bundled under `pyguidos/_mspa/miallib/`, together with a thin `bridge.c` shim exposing `segmentBinaryPatterns` to Python via the NumPy C-API. Gated by the `-DMSPA` build macro so no GDAL/PROJ/FFTW/GSL/TIFF dependencies are pulled in.
- **Transition-dependent MSPA palettes**: Two colormaps, `templates/mspa_colormap_trans1.txt` and `templates/mspa_colormap_trans0.txt`, are shipped and selected automatically from the `transition` flag. They reproduce the GTB behaviour whereby Loop/Bridge pixels crossing an Edge or Perforation are shown in their own color (`transition=True`) or in the underlying Edge/Perforation color (`transition=False`).
- **Wheel builds via cibuildwheel**: `.gitlab-ci.yml` now builds binary wheels for Linux, macOS and Windows (CPython 3.10–3.14) plus an sdist, so the C extension is compiled once per platform and shipped as wheels.
- **`test_mspa.py`**: New test module covering the wrapper, colormap, `.txt` report rendering, standalone stats, and a bit-identical regression test against the GTB reference outputs (skipped automatically when the reference data is absent).

### Changed
- **License changed to GPLv3**: Because the vendored `miallib` MSPA sources are GPLv3, the distributed pyGuidos package as a whole is now provided under the GNU General Public License v3. The original pyGuidos code (everything except the vendored `miallib` sources) remains available under the EUPL-1.2. Original authorship (Soille and Vogt) and the `miallib` provenance are credited in the `NOTICE` file.
- **Consistent `*_stats()` input validation**: `spa_stats`, `frag_stats`, `frag_gray_stats`, `landmos_stats`, `acc_stats` and `mspa_stats` now report two distinct errors: one when the input is not a GuidosToolbox output at all, and one when it is a GTB output produced by a *different* tool (naming the tool found). Previously these cases were conflated and could raise an `AttributeError` on non-GTB inputs.
- **Input/output path validation**: All analysis functions now resolve the output directory strictly and fail up front if it does not exist, instead of running the full computation and only failing at write time. Input paths are resolved non-strictly, since `rasterio` already raises a clear error immediately if a file is missing.
- **Native Python types in statistics**: The `*_stats()` result dictionaries now return native `int`/`float` values rather than NumPy scalars, for cleaner downstream use and serialization.
- **Documentation**: Added a dedicated MSPA usage page (`docs/usage/morph_mspa.rst`) and linked it from the user-guide index; the SPA page (`docs/usage/morph_spa.rst`) continues to describe the Simplified Pattern Analysis subset. `mspa()` was added to the `README.md` module list and to the memory-usage tables in `README.md` and `docs/index.rst`. The function lists were reordered to lead with morphology (MSPA, SPA). All tool usage pages were restructured to a consistent section order (Parameters with an inline example, Output Files, Output Classes, then a Statistics section split into "Result Dictionary" and "Computing Statistics Separately").

### Fixed
- **MSPA large-image post-processing**: Isolated pixels left with value `2` by the `miallib` engine on some large images (an intermittent upstream issue) are reset to background (`0`) before the result is written, so every output pixel maps to a valid MSPA class.
- **`acc_stats()` on clipped rasters**: Building the per-class statistics no longer raises `UnboundLocalError` when called with `stat_files=False`. Classes with no pixels (e.g. after `extract_by_polygon()` clipping) are reported as `0` rather than being dropped, and the full set of classes from the original image's thresholds is always preserved.
- **Standalone stats without a source raster**: `frag_gray_stats()` and `landmos_stats()` no longer crash when converting input statistics to native types; the documented `"n/a"` placeholder for unavailable input counts is passed through unchanged.

### Notes for the miallib authors
- **LLP64 pointer-truncation fix (Windows)**: The `FIFO4` queue stored pointer values as `long int`, which is 32-bit on Windows (LLP64) and truncates 64-bit pointers, causing an access violation in `label.c` and `wshed.c`. Widened the FIFO element type to a pointer-sized integer (`intptr_t`) and updated the pointer casts. No-op on Linux/macOS (LP64) where results are unchanged. Reported upstream.

---

## [2.5.2] - 2026-09-02

### Overview
Version 2.5.2 improves output file naming conventions, adds stricter input validation, introduces a new visualization utility, and overhauls the project documentation with comprehensive worked examples.

### Added
- **`utils.get_tif_colormap()` function**: New public utility that reads the embedded GTB colormap from a pyGuidos output GeoTIFF and returns a `matplotlib.colors.ListedColormap` and `Normalize` object for easy visualization in matplotlib.
- **Memory usage documentation**: New "Memory Usage and Large Rasters" section in `README.md` and `docs/index.rst` reporting per-function peak memory usage and explaining that physical RAM is not a hard limit (rasters exceeding RAM are paged to disk on Windows/macOS, and on Linux when sufficient swap is configured).
- **Comprehensive documentation examples**: `README.md` and `docs/index.rst` now include a complete worked example demonstrating FAD fragmentation on the Corsica sample data, visualization with the new colormap utility, and regional extraction with vector data.
- **Assets directory**: New top-level `assets/` folder containing the project logo files and example output images referenced in documentation.

### Changed
- **Reduced memory usage**: The core analysis functions (`frag`, `frag_gray`, `landmos`, `acc`, `rss`) now keep the input raster as `uint8` instead of up-casting it to `int16`, roughly halving the input array footprint and removing a redundant full-size copy. The input is read in its native dtype, validated, and only then cast to `uint8` (values are guaranteed to be within range). All Numba kernels now declare explicit `uint8[:,:]` signatures, and redundant full-size intermediate arrays were removed from `acc`. Peak memory for `frag`/`frag_gray`/`landmos` drops from ~4× to ~3× the raw raster size, and for `acc`/`rss` from ~6× to ~4–5×.
- **Output file naming**: Fragmentation output filenames now encode the connectivity value (e.g., `_fac8_27` instead of `_fac_27`) for methods that use connectivity (FAC, FED). FAD output names remain unchanged. This prevents overwriting results when running the same method with different connectivity values.
- **Grayscale output file naming**: Grayscale fragmentation output filenames now encode both connectivity and foreground threshold (e.g., `_frag_gray_fac8_27_t30`), preventing overwrites across different parameter combinations.
- **Statistics enrichment**: `frag_stats()` and `frag_gray_stats()` now include `pixel_conn` in their output dictionaries, and histogram chart x-axis labels display the connectivity setting for FAC and FED methods.
- **Documentation overhaul**: `README.md` header replaced with centered logo image; usage section rewritten with a single cohesive FAD example replacing the previous short snippets. `docs/index.rst` expanded with a ~160-line worked example including visualization, vector data integration, and zonal extraction.
- Citation text updated from "In press" to "In preparation" in `README.md` and `docs/index.rst`.

### Fixed
- **`validate_fchmaps_input()`** in `checks.py` now verifies that `for_thres` (foreground threshold) and `pxlsize` (pixel size) match between the two input fragmentation GeoTIFFs, preventing meaningless change analysis on incompatible maps.
- **`frag_stats()`** now validates that the input GeoTIFF is a binary fragmentation result and exits with a clear error message if a grayscale fragmentation result is passed, directing users to `frag_gray_stats()` instead.
- Minor trailing whitespace cleanup in `utils.py`, `fragmentation.py`, and `fragmentation_gray.py`.

---

## [2.5.1] - 2026-07-15

### Fixed
- Fixed integer overflow in `compute_FAD_gray`, `compute_FAC_gray`, and `compute_FED_gray` Numba kernels. Accumulators now use explicit `int64` to prevent overflow when window values are multiplied by 200 in the round-half-up formula.
- Fixed test failure in `test_threshold_reduces_foreground` where output subdirectories were not created before writing GeoTIFF files.

### Changed
- Updated `docs/usage/fragmentation.rst` and `docs/usage/fragmentation_gray.rst` with new text, formulas and individual figures.

---

## [2.5.0] - 2026-07-10

### Overview
Version 2.5.0 introduces grayscale fragmentation analysis (`frag_gray()`), extending the binary FOS approach to continuous-value rasters where pixel values represent foreground intensity from 0 to 100 (e.g., tree cover density). Three methods (FAD, FAC, FED) are available with configurable foreground thresholds and 4/8-connectivity options.

### Added
- **`frag_gray()` function**: New grayscale fragmentation analysis supporting FAD, FAC, and FED methods on continuous-value input rasters (uint8, values 0-100, >100 = NoData).
- **`frag_gray_stats()` function**: Standalone statistics computation from existing grayscale fragmentation output GeoTIFFs. Optionally reads source raster for input pixel counts.
- **`for_threshold` parameter**: Foreground threshold (1-100) allowing users to define which pixel intensities are considered foreground. Applied inside the Numba kernel for zero-copy efficiency.
- **`compute_FAD_gray()`** Numba kernel: Grayscale FAD computation with threshold integration.
- **`compute_FAC_gray()`** Numba kernel: Grayscale FAC with threshold, 4/8-connectivity.
- **`compute_FED_gray()`** Numba kernel: Grayscale FED with threshold, 4/8-connectivity.
- **`validate_fmap_gray_input()`** validation function in `checks.py`.
- **Example data**: Added `TCD2023_sardinia.tif` (Copernicus Tree Cover Density 2023, Sardinia, 100m).
- **Example notebook**: `05_grayscale_fragmentation.ipynb` demonstrating all grayscale methods with threshold comparison.
- **Documentation**: New `docs/usage/fragmentation_gray.rst` with sub-chapters per method, formulas, and figure examples.

### Changed
- Updated `docs/usage/fragmentation.rst` with method sub-chapters (FAD, FAC, FED) and individual figures per method.
- Updated `docs/usage/index.rst` to include the new grayscale fragmentation page.
- Updated `__init__.py` to export `frag_gray` and `frag_gray_stats`.
- Removed `pyproj` dependency. EPSG resolution now uses rasterio's built-in CRS method.
- Special Background 4 (SP4, value=4) is now treated as NoData/missing during fragmentation computation (FAD, FAC, FED). SP4 pixels in the moving window are excluded from the denominator and pair counting, meaning they do not fragment the foreground.

---

## [2.4.1] - 2026-07-13

### Changed
- Special Background 4 (SP4, value=4) is now treated as NoData/missing during fragmentation computation (FAD, FAC, FED). SP4 pixels in the moving window are excluded from the denominator and pair counting, meaning they do not fragment the foreground.
- Improved `docs/usage/input_format.rst` with structured "Input Map Types" chapter, detailed explanations for all pixel values (0–4), and consistent table format.

### Fixed
- Fixed incorrect parameter name `outfile=True` → `stat_files=True` in the `frag_stats()` call within Notebook 04 (Regional Analysis).

---

## [2.4.0] - 2026-07-03

### Overview
Version 2.4.0 extends the fragmentation analysis module with two significant enhancements: the Foreground Edge Density (FED) method and configurable pixel connectivity (4- or 8-connected) for both FAC and FED. These additions enable more nuanced characterisation of landscape fragmentation patterns by accounting for edge interactions and diagonal adjacency.

### Added
- **`FED` (Foreground Edge Density) method**: New fragmentation metric that scores pixel pairs based on foreground–foreground (weight 1.0), foreground–background (weight 0.5), and background–background (weight 0.0) interactions within the moving window. Available via `pg.frag(method='FED', ...)`.
- **`connectivity` parameter**: New optional parameter for `frag()` accepting values 4 (default, horizontal + vertical pairs) or 8 (adds diagonal pairs). Applies to both FAC and FED methods; ignored for FAD.
- New `compute_FED()` Numba kernel in `engine.py` with full parallel execution and pre-clamped bounds.
- **`layer` parameter** for `extract_by_polygon()`: supports multi-layer vector files (GeoPackage, FileGDB). Exits with a clear error listing available layers if a multi-layer file is detected and no layer is specified.

### Changed
- `compute_FAC()` now accepts a `connectivity` parameter (4 or 8) instead of being hardcoded to 4-connected. The 8-connected mode adds NW-SE and NE-SW diagonal edge scanning.
- `validate_frag_params()` in `checks.py` updated to accept `'FED'` as a valid method and validate the `connectivity` parameter.
- GeoTIFF metadata tag format updated to encode the connectivity value instead of the hardcoded `8`.
- `extract_by_polygon()` no longer attempts CRS reprojection. Instead, it checks that vector and raster bounding boxes overlap and exits with a clear error if they do not.
- Configured PyPI Trusted Publisher in `.gitlab-ci.yml` for automated, token-free package publishing.
- Reordered example notebooks: Fragmentation Change is now Notebook 03, Regional Analysis is Notebook 04. Updated all cross-references accordingly.

---

## [2.3.2] - 2026-06-12

### Overview
Version 2.3.2 is a documentation and project governance patch release. It explicitly defines the project's open-source infrastructure architecture, linking the official upstream European Commission platform (`code.europa.eu`) with the public community interaction ecosystem on GitHub to streamline user engagement and journal peer-review audits.

### Added
- **Developer Documentation**: Added a comprehensive, standalone `contributing.rst` guide inside the Sphinx documentation suite outlining development environment isolation, Numba-specific testing protocols, and the dual-forge contribution workflow.
- **Cross-Referencing**: Integrated deep linking between the installation guides, the main `index.rst` homepage, and the developer contribution protocols.

### Changed
- **Ecosystem Transparency**: Overhauled the core `README.md` and Sphinx `index.rst` templates to clearly differentiate the institutional role of `code.europa.eu` (powered by GitLab) from the public community portal on GitHub.
- **Issue Tracking Realignment**: Explicitly routed public bug reporting, installation troubleshooting, and community Pull Requests away from internal Commission trackers directly to the public GitHub issue matrix.

---

## [2.3.1] - 2026-06-12

### Overview
Version 2.3.1 is a patch release that fixes critical bugs in the `frag_change()` module introduced in 2.3.0, adds example data and a notebook for fragmentation change analysis, and improves overall robustness.

### Added
- **Example notebook**: New `04_fragmentation_change.ipynb` demonstrating multi-temporal fragmentation change analysis using Corsica CLC 2000 and CLC 2018 data.
- **Example data**: Added `CLC2000_corsica_FNF.tif` (Forest/Non-Forest map from Corine Land Cover 2000) to the bundled example dataset.

### Fixed
- Fixed critical indentation bug in `_get_frag_change_stats()` where the statistics dictionary was only constructed when `out_file=True`, causing the function to return `None` silently otherwise.
- Fixed `frag_change()` crash when output file already exists from a previous failed run (`TIFFReadDirectory: Cannot handle zero number of tiles`). Corrupt leftover files are now removed before writing.
- Fixed `frag_change()` crash on tiled output writing by adding explicit `blockxsize` and `blockysize` parameters to the output profile.
- Fixed `frag_change()` mutating the input profile dictionary by adding a `.copy()` before updating.

---

## [2.3.0] - 2026-06-08

### Overview
Version 2.3.0 introduces advanced temporal analysis capabilities to the `pyguidos` suite with the implementation of the "frag_change" module. This new engine allows users to perform multi-temporal fragmentation comparisons across different time periods, generating not only spatial change trajectories but also rigorous statistical reporting (including delta matrices and confusion matrices) and visual chart summaries.

### Added
- **`frag_change()` function**: Introduced a dedicated multi-temporal spatial engine to calculate fragmentation transitions between two distinct time periods using standardized input GeoTIFFs.
- New `get_colormap()` utility function for consistent colormap loading across modules.
- New `validate_fchmaps_input()` validator for temporal fragmentation change inputs.

### Changed
- Performance: Pre-clamped window bounds in compute_FAD and compute_FAC Numba kernels, eliminating per-pixel boundary checks in the inner loop.
- Refactored `save_output_geotiff()` to use the new `get_colormap()` utility, reducing code duplication.
- Removed unused `geopandas` import from `extract_by_polygon.py`.

### Fixed
- Fixed crash in `landmos()` when `statists=False` (attempted dict access on `None`).
- Fixed malformed error message string in `landmos_stats()`.
- Corrected `matplotlib` version pin from `>=3.10.9` to `>=3.10`.

---

## [2.2.0] - 2026-05-06

### Overview
Version 2.2.0 achieves a major milestone with the introduction of "SPA" (Simplified Pattern Analysis), a simplified version of MSPA module, now fully reimplemented in native Python. This release also future-proofs the library by providing full compatibility with the NumPy 2.x ecosystem and official testing for Python up to version 3.14. To improve maintainability and developer access, the internal architecture has been refactored to separate raw numerical computation from statistical reporting, providing more granular access to spatial data via dedicated stats functions.

### Added
- **SPA Native Implementation**: Introduced Simplified Pattern Analysis (SPA) with the function `spa()`, a high-performance Python-native morphological engine.
- **Python 3.14 Support**: Official support and CI/CD testing for the latest Python 3.13 and 3.14 releases.
- **NumPy 2.x Compatibility**: Updated all internal array logic and C-API interactions to support NumPy 2.0+ promotion rules and metadata structures.

### Changed
- **Architectural Refactoring**: Core logic has been decoupled into "Compute" (raw array processing) and "Export" (statistics and GeoTIFF generation) layers for better performance and modularity.
- **Unified Internal Pipeline:** Standardized how `frag()`, `rss()`, `acc()`, `landmos()` and `spa()` handle data flow, ensuring that the main function and its stats counterpart call the same underlying engine.
- **Numba Optimization**: Refined JIT-compilation signatures to maintain high-speed execution across the transition to NumPy 2.x.

### Fixed
- **Statistical Consistency**: Fixed potential discrepancies between file output and dictionary results by unifying the internal calculation calls.
- **Memory Efficiency**: Optimized the `xxx_stats()` calls to reduce memory overhead when processing extremely large GeoTIFFs where only tabular data is required.


---

## [2.1.0] - 2026-04-21

### Overview
Version 2.1.0 represents a major leap in performance and maintainability. The core spatial engines for Fragmentation and Landscape Mosaic have been rewritten as native, Numba-optimized Python functions. This change eliminates the dependency on the `spatcon` binary for these modules, enabling massive parallelization and significantly faster execution on multi-core systems. This release also marks the introduction of a comprehensive automated test suite with over 90% code coverage.

### Added
- **Native Spatial Engines**: Replaced `spatcon` binary calls with high-performance Numba JIT-compiled kernels for Fragmentation FAD and FAC, and Landscape Mosaic.
- **Advanced Parallelization**: Spatial operations now utilize all available CPU cores via Numba’s `parallel=True` execution, significantly reducing processing time for large GeoTIFFs.
- **Enhanced Rounding Logic** — Implemented "Round-Half-Up" integer arithmetic in spatial kernels to ensure 100% consistency with legacy GuidosToolbox results.

### Changed
- **Numba Caching**: JIT-compiled kernels are now cached in a persistent temporary directory to eliminate "cold-start" lag on subsequent tool runs.
- **Error Reporting**: Standardized output codes (e.g., 101 for Background, 102 for Missing) across all spatial modules for better integration with GIS software.
- **Threading Control**: Intelligent OS-level threading layer selection (TBB for Windows, OpenMP for Linux, Workqueue for macOS).

### Removed
- **`mspa()` Function**: The morphological spatial pattern analysis module has been removed. A pure-Python native implementation is currently in development.

### Fixed
- **Integer Math Precision**: Resolved a discrepancy where `83.8%` would occasionally floor to `83` instead of rounding to `84`.


---

## [2.0.0] - 2026-04-16

### Overview

Version 2 is a complete architectural redesign. Rather than wrapping
GWB bash commands (which required Linux, GDAL, and a GWB installation),
pyGuidos v2 calls the `mspa` and `spatcon` binaries directly and
implements two further functions natively in Python. The binaries for
Linux, Windows, and macOS are bundled inside the package, so
installation requires only `pip install pyguidos` on any platform.

Input and output now operate on individual GeoTIFF files rather than
directories, aligning with standard Python geospatial conventions.
All functions return typed dataclass result objects carrying both the
output array and summary statistics.

Five functions are implemented in this release. The remaining GWB
modules available in v1 (`gwb_dist`, `gwb_parc`, `gwb_rec`, `gwb_sc`,
`gwb_gsc`, `gwb_spa`) are planned for future 2.x releases.

### Added

- **`frag()`** — Forest fragmentation via FAD and FAC methods, backed
  by the `spatcon` binary. Supports binary and grayscale input maps,
  5-class and 6-class reporting schemes.
- **`landmos()`** — Landscape Mosaic analysis (19-class and 103-class),
  backed by the `spatcon` binary. Returns both output rasters and a
  ternary heatmap summary.
- **`mspa()`** — Morphological Spatial Pattern Analysis, backed by the
  `mspa` binary. Supports all four MSPA parameters (connectivity,
  edge width, transition, internal/external).
- **`acc()`** — Patch accounting with up to 5 user-defined area
  thresholds, implemented natively in Python using `scipy`
  connected-component labeling.
- **`rss()`** — Restoration Status Summary, computing nine network
  coherence indicators (ECA, COH, RAC, CNOA, REST_POT, total patches,
  average/median/largest patch size), implemented natively in Python.
- **`extract_by_polygon()`** — Clips any pyGuidos output raster to
  polygons from any vector format supported by `fiona`, with automatic
  nodata handling and CRS reprojection.
- **`frag_stats()`**, **`mspa_stats()`**, **`landmos_stats()`**,
  **`acc_stats()`** — Standalone statistics functions that compute
  summary statistics from existing output GeoTIFFs without re-running
  the analysis.
- **`gtb_colormap()`** — Reads the embedded GTB color palette from an
  output GeoTIFF and returns a `matplotlib.colors.ListedColormap` and
  `Normalize` object for publication-quality map rendering.
- **Result dataclasses** — `MSPAResult`, `FragResult`, `LandMosResult`,
  `AccResult`, `RssResult` with typed `stats` dictionaries and optional
  NumPy array fields.
- **GTB metadata tags** — All output GeoTIFFs embed processing
  parameters in `TIFFTAG_IMAGEDESCRIPTION` using a structured
  `GTB_TOOLID, <params>, URL` format for later recovery by standalone
  stats functions.
- **Cross-platform binary bundling** — `mspa` and `spatcon` binaries
  for Linux x86_64, Windows x64, macOS x86_64, and macOS ARM (Apple
  Silicon) are bundled under `pyguidos/progs/`.
- **Input validation** — Dedicated `checks` module with six validator
  functions covering window size, pixel values, band count, method
  names, MSPA parameters, and accounting thresholds.
- **Tiled GeoTIFF handling** — `write_mspa_input()` automatically
  detects and rewrites tiled GeoTIFFs as strip-based TIFFs before
  passing to the MSPA binary.
- **Automatic job cleanup** — `setup_run_dir()` silently removes
  temporary job directories older than 7 days.
- **Sphinx documentation** — Full documentation with PyData theme,
  hosted at `https://jrc-forest.pages.code.europa.eu/guidos/pyguidos/`,
  including installation guide, usage pages for all five modules, and
  this changelog.
- **Example notebooks** — Four Jupyter notebooks demonstrating all
  functions using Copernicus Land Cover data over Corsica (EPSG:3035,
  100 m resolution):
  `01_getting_started.ipynb`, `02_forest_pattern.ipynb`,
  `03_landscape_mosaic.ipynb`, `04_regional_analysis.ipynb`.
- **Unit tests** — 134 tests across `test_checks.py` (63),
  `test_utils.py` (38), `test_results.py` (33); all pure Python,
  no GeoTIFF files or binaries required.
- **pip packaging** — `pyproject.toml`, `MANIFEST.in`, `README.md`,
  `.gitignore` for standard pip distribution.

### Changed

- **Architecture** — from GWB bash wrapper (Linux-only, requires GDAL
  and GWB installation) to direct binary interface (cross-platform,
  self-contained).
- **I/O convention** — from directory-based batch processing to
  single-file function calls.
- **GDAL dependency removed** — all raster I/O now uses `rasterio`,
  which ships with self-contained GDAL binaries via Python wheels,
  eliminating system-level GDAL installation requirements.
- **Function naming** — `gwb_frag` → `frag()`, `gwb_mspa` → `mspa()`,
  `gwb_lm` → `landmos()`, `gwb_acc` → `acc()`, `gwb_rss` → `rss()`.
- **`get_module_root()`** replaced with `MODULE_ROOT = Path(__file__).resolve().parent`
  for pip compatibility.
- **`write_guidos_input()`** split into `write_mspa_input()` and
  `write_spatcon_input()` with separate signatures and responsibilities.

### Removed

- GWB dependency — `gwb_dist`, `gwb_parc`, `gwb_rec`, `gwb_sc`,
  `gwb_gsc`, `gwb_spa` are not yet available in v2 and are planned
  for future 2.x releases.
- Linux-only constraint — v2 runs on Linux, Windows, and macOS.

---

## [1.0.0] - 2025-07-11

### Overview

First public release of pyGuidos. Provides a Python interface to
GuidosToolbox Workbench (GWB) on Linux by wrapping GWB module calls
as Python functions. Each function prepares an input directory,
writes a GWB parameter file, and invokes the corresponding GWB bash
command via Python's `subprocess` module. Requires a working GWB
installation and system-level GDAL on Linux.

### Added

- **`gwb_acc()`** — Accounting analysis (object identification and
  area thresholding).
- **`gwb_frag()`** — Fragmentation analysis with FAD, FED, and FAC
  methods at user-defined observation scales.
- **`gwb_mspa()`** — Morphological Spatial Pattern Analysis.
- **`gwb_rss()`** — Restoration Status Summary analysis.
- **`gwb_dist()`** — Euclidean Distance analysis, optionally with
  Hypsometric Curve.
- **`gwb_lm()`** — Landscape Mosaic analysis (19-class and 103-class).
- **`gwb_parc()`** — Parcellation analysis for land cover
  classification.
- **`gwb_rec()`** — Recoding of categorical class values in TIFF maps.
- **`gwb_sc()`** — Spatial Convolution (SpatCon) for various landscape
  metrics.
- **`gwb_gsc()`** — Gray Spatial Convolution (GraySpatCon) for
  grayscale image metrics.
- **`gwb_spa()`** — Simplified Spatial Pattern Analysis.
- **Example notebooks** — Jupyter notebooks demonstrating key
  functions with real landscape data.
- **Unit tests** — Test suite covering core function behavior.
- **`pyproject.toml`** — Standard pip packaging configuration.

---

[Unreleased]: 
[2.6.0]: https://code.europa.eu/jrc-forest/guidos/pyguidos/-/releases/v2.6.0
[2.0.0]: https://code.europa.eu/jrc-forest/guidos/pyguidos/-/releases/v2.0.0
[1.0.0]: https://code.europa.eu/jrc-forest/guidos/pyguidos/-/releases/v1.0.0
