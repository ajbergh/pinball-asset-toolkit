# Getting started

Pinball Asset Toolkit runs on Python 3.11+ (developed and tested on Python 3.14 on Windows) and also ships as a single-file Windows executable. This guide installs it, runs the first workspace end to end, and explains where files live.

## Install from source

```powershell
git clone https://github.com/ajbergh/pinball-asset-toolkit.git
cd pinball-asset-toolkit
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

`[dev]` adds `pytest`, `pytest-cov` and `ruff`; the `exe` extra adds `pyinstaller` for building the frozen executable.

## Build and run the single-file executable

```powershell
pwsh -File scripts\build-exe.ps1 -Clean    # builds dist\pinball-assets.exe (PyInstaller, single file)
pwsh -File scripts\start-ui.ps1            # serves the UI at http://127.0.0.1:8000/
pwsh -File scripts\start-ui.ps1 -FromExe   # same, using the built dist\pinball-assets.exe
```

`build-exe.ps1` creates `.venv` when missing (override with `-Python`/`-Venv`), installs the package with the `exe` extra (`pyinstaller`), bundles `schemas/`, `data/`, OpenCV and numpy into a single-file console executable under `dist/` (~74 MB, up from ~17 MB before OpenCV) and smoke-tests it: `--help` plus `info`, asserting the frozen flag, the bundled VPMU snapshot and the schemas. Use `-Clean` to wipe previous PyInstaller work files and `-SkipInstall` to reuse an existing environment.

`start-ui.ps1` prefers `dist\pinball-assets.exe` when `-FromExe` is passed, otherwise `.venv\Scripts\pinball-assets.exe`, otherwise `.venv\Scripts\python.exe -m pinball_assets`; `-Port` changes the loopback port (default 8000) and `-OpenBrowser` opens the page once the server starts. Ctrl+C stops it.

A built executable is frozen-aware: read-only resources are read from the bundle, while `output/` and `cache/` are written beside the executable. `pinball-assets info` prints the resolved bundle and working roots, the VPMU snapshot counts, the Stern SPIKE 3 confirmed/unconfirmed counts and the bundled schemas.

## Quick start (source install)

```powershell
pinball-assets init --config configs/machines/stern-acdc-remastered.yaml
pinball-assets ingest --config configs/machines/stern-acdc-remastered.yaml --input "C:\path\to\photos"
pinball-assets process --config configs/machines/stern-acdc-remastered.yaml
pinball-assets report --config configs/machines/stern-acdc-remastered.yaml
pinball-assets package --config configs/machines/stern-acdc-remastered.yaml
pinball-assets finalize --config configs/machines/stern-acdc-remastered.yaml   # final deduped PNG set + PNG-only ZIP
pytest
```

Image ingestion accepts JPEG, PNG, TIFF, WEBP, BMP, and GIF (first frame) through Pillow; original bytes are copied unchanged, then indexed by SHA-256. Duplicate originals are recorded as source references rather than duplicated. Processing creates EXIF-corrected playfield-oriented bounding-box crops when a crop is configured; otherwise it creates non-destructive full-frame PNG references. **No images are automatically fetched from third-party sites in this initial version.**

To do the same from a browser instead, start the local UI with `pinball-assets ui --port 8000` (see the [UI guide](HOWTO-UI.md)).

## Pipeline and commands

`init` creates a local workspace, `ingest` imports local material, `process` renders working PNG references, `report` creates CSV/JSON manifests, `package` creates a reproducible workspace ZIP (for browser portability), and `finalize` writes the deduplicated final processed PNG set plus a PNG-only ZIP (with optional `--clean-work` to remove regenerable work trees while keeping originals, and separate `--discard-originals` to delete originals after archive verification). `run` executes the initial steps together with an optional `--input` directory. `status` prints the current inventory. `analyze` writes `metadata/quality.json`: per-asset difference hash, sharpness and clipping measurements, near-duplicate clusters, and one representative per cluster (also produced by `run`). `info` reports resolved resource/working roots and bundled resources (useful for a built exe). `detect` proposes playfield boundaries and `rectify` warps the selected quad (operator landmarks or auto proposals); `parts`, `align` and `composite` are operator-driven steps described in the how-to guides.

| Command | What it does | Guide |
| --- | --- | --- |
| `init`, `ingest`, `process`, `report`, `package`, `finalize`, `run`, `status` | workspace setup, local import, working PNGs, CSV/JSON reports, workspace ZIP, final deduped PNG set/ZIP with optional `--clean-work` / `--discard-originals`, status | this page |
| `discover`, `download`, `curate`, `acquisition-report` | offline and opt-in live image discovery and acquisition | [HOWTO-COLLECT.md](HOWTO-COLLECT.md) |
| `analyze`, `detect`, `rectify`, `parts`, `align`, `composite` | QA, boundary proposals, rectification, component crops, alignment, compositing | [HOWTO-PROCESS.md](HOWTO-PROCESS.md) |
| `manifest`, `overlays` | versioned interchange manifests and overlay previews | [HOWTO-PROCESS.md](HOWTO-PROCESS.md) |
| `browser`, `portfolio`, `mcp` | offline asset browser, multi-machine portfolio, read-only MCP service | [HOWTO-PUBLISH.md](HOWTO-PUBLISH.md) |
| `ui`, `info` | loopback web UI and resource/root inspection | [HOWTO-UI.md](HOWTO-UI.md) |

Metadata lives alongside the workspace under `output/<machine-id>/metadata/`; downloads and third-party images are ignored by Git. Consult [ROADMAP.md](../ROADMAP.md), [AGENTS.md](../AGENTS.md) and [docs/ARCHITECTURE.md](ARCHITECTURE.md) for the manifest schemas and invariants.

### Workspace layout

```
output/<machine-id>/
  originals/        ingested bytes, unchanged, named by SHA-256
  processed/        EXIF-corrected working PNGs
  final/            finalize output: deduped processed PNGs by edition, manifest.json, contact sheets
  rectified/        warped playfield PNGs
  aligned/          aligned RGBA PNGs (reference frame)
  parts/            exported component crops
  composite/        composite.png, provenance.png, missing.png
  browser/          offline browser page, thumbs, contact sheets
  overlays/         normalized placement previews
  metadata/         assets.json, quality.json, detection.json, rectification.json,
                    parts.json, alignment.json, composite.json, asset-manifest.v1.json,
                    playfield-map.v1.json, overlays.json, browser.json, discovery.json, ...
```

`cache/` holds downloads, UI state (`cache/ui/<machine-id>.yaml`) and other regenerable files. `output/`, `cache/` and `workspace/` are Git-ignored.

## Development

```powershell
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

Contributions should keep original files immutable, source provenance traceable, and unverified research distinct from verified machine facts. CI runs `ruff check`, `pytest`, a CLI smoke test and a wheel build/install on Windows with Python 3.14.

## Troubleshooting

- **`dist\pinball-assets.exe` cannot be rebuilt**: a running `pinball-assets` process locks the file. Stop it (for example `Get-Process pinball-assets | Stop-Process`) and rerun `scripts\build-exe.ps1`.
- **`pip` prints DNS retries for `pypi.ngc.nvidia.com`**: a stale `extra-index-url` in your user pip configuration; installs still succeed.
- **Where do files go when running the exe?** Beside the executable (`pinball-assets info` prints the roots), so run it from a writable folder.
- **A live seed fails with a TLS chain error**: the toolkit never bypasses certificate validation; record the failure and use local files instead.
