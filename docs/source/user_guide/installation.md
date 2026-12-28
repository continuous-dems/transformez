# 📦 Installation

## From Conda (Recommended)

Transformez is available on `conda-forge`:

```bash
conda install -c conda-forge transformez
```

## From Pip/PyPI

```bash
pip install transformez
```

## From Source

Clone and install in editable mode (useful for development or tracking main):

```bash
git clone https://github.com/continuous-dems/transformez.git
cd transformez
pip install -e ./
```

Or install directly from the repository without cloning:

```bash
pip install git+https://github.com/continuous-dems/transformez.git#egg=transformez
```

## External Engines

Transformez manages its external geodetic engines through the CLI, downloading and configuring them automatically. Neither engine is required for every transformation: Transformez will tell you when a requested pathway needs one.

### HTDP

Transformez uses the NGS Horizontal Time-Dependent Positioning (HTDP) software for transformations involving dynamic reference frames and coordinate-epoch changes. Install it via the Transformez CLI:

```bash
transformez htdp install
```

By default HTDP installs into your user configuration. To install into the current project's cache instead (useful for reproducible project environments):

```bash
transformez htdp install --project
```

If your workflows stay within static tidal/geoid transformations, HTDP may not be needed at all. Transformez will surface a clear message if a requested transformation requires it.

#### Platform requirements

On Linux and macOS, Transformez builds HTDP from the upstream Fortran source. This requires `make` and `gfortran` to be installed and available on your `PATH`.

On Windows, the automatic installer currently uses the executable supplied in the upstream HTDP archive.

Some Windows users have reported problems running NOAA's precompiled HTDP executables, including programs terminating without producing output. If this occurs, a native 64-bit executable compiled from the NOAA Fortran source may be used instead.

#### Manual installation

Transformez can also use an existing HTDP executable, including a manually compiled version.

HTDP source code and releases are available from:

- [NOAA HTDP GitHub repository](https://github.com/noaa-ngs/HTDP)
- [NOAA HTDP software download page](https://www.ngs.noaa.gov/PC_PROD/HTDP/)

Transformez searches for the requested HTDP version in the following order:

| Scope | Linux/macOS | Windows |
|---|---|---|
| Project | `./transformez_cache/bin/` | `.\transformez_cache\bin\` |
| User | `~/.local/share/transformez/bin/` | `%LOCALAPPDATA%\transformez\bin\` |
| System | `PATH` | `PATH` |

For project and user installations, executables should be named according to their HTDP version, for example:

- `htdp_3.5.0` on Linux/macOS
- `htdp_3.5.0.exe` on Windows

Alternatively, place the executable on your system `PATH` using the standard name `htdp` or `htdp.exe`.

Project and user installations take precedence over executables available on `PATH`.

#### Verify your installation

To launch HTDP interactively:

```bash
transformez htdp run
```

A working executable should display the HTDP version information and interactive menu.

To verify that Transformez can execute an actual frame transformation, generate a small shift grid:

```bash
transformez build -R -124/-123/45/46 -I 6319 -O 4979 -E 1m
```

If HTDP fails to execute or produces invalid transformation results, Transformez raises an explicit error rather than substituting a zero vertical correction.

#### Windows troubleshooting

If the installed executable fails to run, please report the following information when opening a GitHub issue:

- Windows version and system architecture.
- Transformez and HTDP versions.
- Whether HTDP was installed automatically or compiled manually.
- The command used and complete error message.

Windows executable compatibility is currently being investigated. Successful installation alone does not guarantee that an upstream precompiled executable will run correctly on every system.


### NOAA VDatum Java

The NOAA VDatum Java engine is only needed for direct VDatum comparison and validation. It can likewise be installed from the Transformez CLI:

```bash
transformez vdatum install
```

> Next up: once installed, head to [Usage](usage.md) to generate your first transformation.
