# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.0] - 2026-12-28

### Added

* Comprehensive regional prefetch resource inventory derived from supported reference bindings and ancillary resource requirements.
* Lightweight transformation execution and sampled coverage validation during targeted prefetch.
* Acquisition summaries reporting acquired, unavailable, and failed resources.
* Regression tests covering prefetch orchestration, resource acquisition, geographic absence, and transformation failure handling.

### Changed

* Prevent logging configuration from leaking between tests, ensuring consistent diagnostic capture during full test suite runs.
* Refactored targeted prefetching to reuse the reference transformation executor, inheriting normal transformation planning, geographic fallbacks, and execution validation.
* Reworked full regional prefetching into an independent resource acquisition operation using a declarative inventory of supported transformation resources.
* Separated VDatum xGEOID resource acquisition from numerical grid evaluation, allowing acquisition logic to be shared between prefetch and production transformations.
* Moved prefetch implementation into `transformez.reference.prefetch`, simplifying the public API.
* Add configurable missing-coverage policies (`nan`, `raise` and `preserve`) to `PointTransformer`, defaulting to NaN elevations for points without valid vertical corrections.
* Add regression tests for raster sampling, missing transformation coverage, and point transformation policies.
* Detect HTDP-reported abnormal termination even when the executable returns a successful process exit status.
* Include bounded HTDP stdout and stderr diagnostics in transformation execution errors, and accept string or Path control-file arguments.
* Migrate DTU25 Mean Sea Surface acquisition to Fetchez's `dtu-subset` bundle, using h5py and HTTP byte-range requests for efficient remote spatial subsetting.
* Extend the reference grid fetcher to support Fetchez bundles alongside existing data modules.
* Reuse discovered VDatum coverage pairs during mosaic construction, eliminating redundant acquisition calls.
* Simplify global proxy native frame selection using registered operation bindings.
* Increase the minimum Fetchez dependency to `0.14.3` and add h5py as a runtime dependency.
* Bump minimum fetchez version for `dtu-subset`.
* Use standard `dtu-subset` fetchez bundle for DTU fetching.
* Removed fetchez integration 'dtu' module.
* Update fetchez integration modules.base to use current error handling and atomic outputs.
* `generate_grid` and `transform_raster` now raise the original exception when they fail, instead of a generic `RuntimeError` or returning `None`. Grid acquisition and execution errors are still `RuntimeError` subclasses.
* Raise `NoCoverageError` when a shift grid has no valid cells for the requested region or raster.
* Reject regions that extend past ±180° longitude or ±90° latitude.
* Accept separate X/Y increments, such as `1s/3s`.

### Fixed

* Write transformed DEMs atomically, so a failed transformation no longer damages an existing output.
* Fixed incorrect operation dispatch during targeted prefetching.
* Prevented incomplete resource acquisition from being reported as successful prefetching.
* Distinguished geographically unavailable resources from failed downloads, missing files, and unsuccessful archive extraction.
* Corrected regional xGEOID absence handling when prefetching outside supported coverage areas.
* Improved consistency of region CRS normalization between prefetching and production grid generation.
* Prevent point transformations from silently applying zero vertical corrections when transformation coverage is unavailable.
* Improve raster sampling to respect nodata metadata, validity masks, and non-finite raster values, including integer rasters.
* Safely handle non-finite and out-of-bounds query coordinates.

* Fixed HTDP failures when temporary directory paths exceed HTDP's internal filename length limitation by executing HTDP in an isolated workspace using relative filenames.
* Prevented failed HTDP reference frame transformations from silently returning zero corrections.
* Added strict validation of HTDP output grids, including incomplete, duplicate, and non-finite transformation results.
* Improved HTDP subprocess diagnostics and propagation of execution errors through the reference transformation engine.
* Added regression tests for HTDP workspace handling, output validation, and transformation failure propagation.
* Remove the dependency on GDAL's Linux-specific remote NetCDF functionality for DTU25 acquisition, addressing reported failures in global tidal transformations on Windows.
* Improve global model acquisition reliability through Fetchez's validated subset caching, retry handling and atomic output.
* Fix `transformez htdp install` running `make` in the filesystem root instead of the extracted HTDP source folder.
* Fix `transformez htdp run --control`, which never ran HTDP, and exit with an error when HTDP fails.

## [1.0.2] - 2026-12-22
### Added

* Coverage-dependent transformation replanning using registered global tidal proxy references.
* Execution trace reporting of global proxy fallback decisions, with preservation of requested and effective transformation plans.
* Regression tests for regional/global fallback, native frame consistency and missing model coverage.
* Shift grid coverage inspection through the ShiftGrid API, including valid-cell counts, coverage fractions, and validity masks.
* A `py.typed` marker, so type checkers read transformez's type annotations in code that uses it.

### Changed

* Discover regional VDatum coverage before acquiring regional geoid models, avoiding unnecessary model acquisition outside supported regions.
* Improve distinction between absent geographic coverage and model acquisition or processing failures.
* Strengthen global tidal model validation while preserving partial coverage and valid zero-valued shifts.

### Fixed

* Restore automatic global tidal proxy fallback outside regional VDatum coverage, resolving failures in worldwide elevation processing workflows introduced during the reference architecture refactor.
* Ensure fallback transformations use the appropriate native reference frames without incorporating obsolete frame corrections.
* Prevent failed global model acquisition from silently producing zero or incomplete vertical transformations.
* Correct handling of entirely empty regional coverage mosaics and valid zero-valued tidal surfaces.
* Distinguish unavailable vertical transformations from valid zero shifts and identity transformations in execution diagnostics.
* Report valid transformation coverage and calculate shift statistics using valid cells only.
* Preserve valid zero-valued shifts in grid previews.
* Prevent empty-subset runtime warnings during global tidal model processing.
* Improve transformation exception logging.
* Shift grids (`GridWriter.write`) and cached remote grid subsets are written to a temporary file and moved into place atomically, so a thread or process reading a shared cached grid never sees a partly written one.

## [1.0.1] - 2026-10-16
### Changed

* Update cli logging to use `fetchez.logging.configure_logging`
* Update cli imports from `fetchez.cli.utils`.
* Every dependency now has a minimum version that installs on Python 3.12, transformez's oldest supported Python: the first release with Python 3.12 wheels for compiled packages, or a release from around Python 3.12's own (fall 2023) for pure-Python ones. `numpy>1.24` becomes `numpy>=1.26.0`, since older numpy releases have no Python 3.12 wheels. CI now also runs the tests with each dependency at its minimum, and on Python 3.14.


## [1.0.0] - 2026-09-26

### Breaking

* Reworked Transformez around a typed reference → resolution → planning → execution architecture. Standard EPSG CRSs and explicit namespaced references are now the canonical reference model, while legacy datum names (e.g. `mllw`, `msl`, `hat`) remain supported as aliases.
* Reorganized the package into explicit `reference`, `engine`, `grid`, `integration`, and CLI boundaries, with external engines and Fetchez integrations behind dedicated package interfaces.
* Renamed the primary CLI commands to `transformez build` for shift-grid generation and `transformez shift` for raster transformation. Legacy `grid` and `raster` commands remain available as deprecated aliases.

### Added

* **Typed reference system (`transformez.reference`):** centralized parsing and metadata for EPSG, compound, and namespaced references (`vdatum:*`, `global:*`), including compatibility with legacy Transformez/CUDEM reference syntax.
* **Transformation planning:** source and target references are resolved into explicit grid, model, and reference-frame operations that can be inspected before data are fetched or transformations are executed.
* **`ShiftGrid`:** a canonical representation of generated transformations carrying spatial metadata, references, epochs, provenance, cache identity, reprojection support, and direct raster output. `build_shift_grid()` is the canonical grid-generation interface.
* **Reworked NOAA VDatum processing:** each regional coverage package is completed through its native geodetic chain, including modern IGS/xGEOID paths, before normalized coverages are mosaiced according to coverage priority.
* **Physical coastal context:** resolution-independent inland decay based on Dist2Coast distances, with VDatum-aware estuary/river coverage, inland buffers, configurable shoreline extension, and optional unrestricted extrapolation for hydrodynamic modeling.
* **Reference and system inspection:** expanded CLI commands for inspecting references, providers, transformation plans, external engines, and runtime configuration.
* `vdatum:mtl` (mean tide level) and `vdatum:dtl` (diurnal tide level) references.
* Common vertical datum names (e.g. `navd88`, `egm2008`, `egm96`, `prvd02`, `vivd09`, `cgvd2013`, `mean lower low water`) are accepted by `parse_reference()`.

### Changed

* Unified the high-level Python API around the same reference-resolution and grid-generation path used by raster, point, component, and standalone-grid transformations.
* Generated-grid cache identity now accounts for references, epochs, region, resolution, coastal behavior, and other generation options.
* Vertical units and other coordinate-reference metadata are now derived from the typed reference model rather than the legacy datum registry.
* Coastal blending and inland decay now use physical Dist2Coast distances rather than pixel-derived distance transforms.
* Refactored corrupt-grid recovery so grid readers no longer modify cached resources directly; cache invalidation and clean re-fetch recovery are now handled by the reference fetcher.
* Improved corrupt-grid errors to retain the affected source path and distinguish possible read corruption from confirmed persistent corruption.
* VDatum grid members are extracted through fetchez.utils.p_f_extract().
* GZIP resources fetched by ReferenceFetcher use p_f_extract().
* VDatum package installation uses p_f_extract() for archive extraction.
* HTDP package installation uses p_f_extract() for archive extraction.

### Fixed

* Fixed VDatum overlap and xGEOID/TSS handling so coverage from different VDatum generations is normalized through its native geodetic path before mosaicing.
* Fixed coastal/global compositing so global proxy surfaces fill missing coastal coverage without redefining the valid tidal-water domain.
* Fixed Dist2Coast processing that could introduce edge artifacts or incorrectly discard zero-valued coastline cells as nodata.
* Fixed HTDP latitude/longitude handling and validated frame transformations against the configured HTDP engine version.
* Fixed Dist2Coast fetch failure. Now raises MissingGridException rather than returning None.
* Fixed VDatum model grids (e.g. xGEOID20B) being extracted into the current working directory instead of the cache directory.
* `InvalidReferenceError` and `UnsupportedReferenceError` now derive from `ReferenceInputError` (a `ValueError`) instead of Python's built-in `ReferenceError`.

### Deprecated

* Legacy `SRSParser`, `grid`/`raster` CLI aliases, datum aliases, and legacy reference syntax remain supported for compatibility. Explicit EPSG and namespaced references are preferred for new code.

### Validation

* Revalidated tidal, orthometric, global-model, and tectonic transformation paths against NOAA VDatum, NOAA CO-OPS, FES/DTU-derived references, and NGS HTDP.
* Documented expected differences from NOAA VDatum arising from coverage overlap priorities, continuous xGEOID/NAVD88 mosaicing, coastal/global fallback behavior, and differences between external HTDP software versions.
* Expanded regression coverage for reference parsing and planning, VDatum package normalization, coastal compositing, projected rasters, and physical-distance inland decay.

## [0.6.0] - 2026-08-27

### Added

- PointTransformer api class/functionality to be able to transform point clouds directly.
- Comprehensive validation suite (`tests/validation/`) comparing Transformez output against NOAA CO-OPS tide gauges, the VDatum Java CLI, international FES2014 altimetry, and NGS HTDP tectonics.
- Automated Markdown report generation for validation results.
- Pytest configuration for CI/CD integration with `slow` and `accuracy` markers.
- Detailed methodology documentation covering the Hub-and-Spoke model, sign conventions, coastal blending, and inland tidal decay.
- `transformez prefetch` CLI command for offline field use.
- Support for DTU25 MSS baseline alongside FES2014.

### Changed

- **Breaking:** Simplified `VerticalTransform._vertical_transform()` API — removed redundant `epsg_in`/`epsg_out` arguments; the method now uses instance state exclusively. All call sites in `api.py` and `srs.py` updated accordingly.
- Improved error handling in `vdatum.py`: structured Java availability checks, graceful degradation when JAR is missing.
- Refined `RasterQuery` in `utils.py` to handle longitude normalization (`[-180, 180]`) more robustly.
- Consolidated `GridGen` class into `grid_engine.py`; `gridgen.py` is now a deprecated stub.
- Standardized docstrings (Args/Returns format) across all public methods.
- Expanded type hint coverage to 100% of public APIs across all modules.
- Updated documentation index to highlight the Continuous DEMs Project.
- Dynamic blur distance in `GridEngine.fill_nans()` — blur sigma now scales with `decay_pixels` instead of using a hardcoded value.

### Fixed

- Fixed file extension matching in `hooks.py` (`.las` → `".laz", ".las"`).
- Fixed circular import risk in `srs.py` by deferring `VerticalTransform` import to method level.
- Fixed None-safety crashes in `transform.py` when EPSG codes or `SURFACES` entries are missing.
- Removed duplicate `fetch_grid_()` method from `transform.py`.
- Removed deprecated `_get_global_chain_depreciated()` method.
- Pruned all commented-out dead code across the codebase.
- Fixed `vdatum.py` `run_cmd` calls that previously suppressed stderr.
- Fixed HTDP `run_cmd` error handling to catch `CalledProcessError` specifically.

### Removed

- Duplicate `GridGen` class definition (top-level in `grid_engine.py`).
- Dead/deprecated code blocks in `grid_engine.py`, `transform.py`, and `htdp.py`.

## [0.4.4] - 2026-06-25

### Added
- support for projected input rasters in the raster command
- add 'save_shift' to transform_raster api/cli

### CHANGED
- rety failed downloads, such as FES

## [0.4.3] - 2026-05-04

### Added
- new logo
- force htdp 3.5.0

## [0.3.5] - 2026-04-08

### Added

- RTD documentation
- Validation scripts and docs

### Changed

- Vdatum grid ordering (small->large)
- FES -> navd88 when merging with vdatum

## [0.3.4] - 2026-04-06

### Added

- HAT as proxy for mhw (symmetry method)
- Unit conversions in api/cli

### Changed

- Split cli 'run' command into 'grid' and 'raster'

## [0.3.2] - 2026-03-27

### Added
- support for FES2014
- Coastal blend where vdatum cuts off
- decay extrapolation to 0 inland from tidal datums
- Add API

### Changed
- cli now uses click

<...missed...>

## [0.1.0] - 2026-02-10
### Added

### Changed
- Now uses raserio
- Renamed project to `transformez`.
- Refactored and decoupled from old cudem.vdatums
