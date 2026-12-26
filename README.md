# Pinball Asset Toolkit

**A provenance-first image pipeline for pinball table recreation.** Collect permitted reference photos, clean and rectify them, cut component regions, align and composite multiple photos without inventing pixels, and export versioned manifests, offline browsers and a read-only MCP service that downstream tools can consume.

![Pinball Asset Toolkit local UI](docs/screenshots/ui-main.png)

*Local UI over the bundled VPMU and Stern SPIKE 3 machine list: editable search URLs, explicit network opt-in, status log, collected-image gallery and a rectify helper. Screenshot from a synthetic demo workspace.*

## Why this exists

Recreating a pinball table from photographs is mostly bookkeeping: which photo came from where, which bytes are original, which pixels are derived, and what is still missing. This toolkit automates that bookkeeping and refuses to fake the rest:

- **Originals are immutable.** Every ingested file is copied byte-for-byte into `originals/`, indexed by SHA-256 and re-verified before any later step.
- **Every output is traceable.** Processed, rectified, aligned, cropped and composited pixels map back to real ingested assets through recorded matrices, provenance indices and missing-region maps.
- **No fabricated artwork.** No generative fill, no invented parts, no hallucinated upscaling; where photos do not cover a canvas, the composite stays transparent and the gap is recorded.
- **Claims carry evidence.** Machine facts, platform evidence and unverified research stay distinct, and accuracy claims are made only where tests measure them.

## What you can do

| Capability | What it gives you | Guide |
| --- | --- | --- |
| **Collect** | import local photos; discover candidate image URLs offline from saved HTML; opt-in live discovery and download with approved hosts, robots.txt, rate limits, retries and resumable downloads | [HOWTO-COLLECT.md](docs/HOWTO-COLLECT.md) |
| **Quality-check** | perceptual difference hash, sharpness and clipping metrics, near-duplicate clusters with representatives | [HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) |
| **Rectify** | manual corner landmarks or automatic OpenCV boundary proposals with a confidence gate; 3x3 matrix and residual recorded | [HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) |
| **Cut components** | annotation-driven part crops from a built-in taxonomy with edition awareness, review states and optional alpha cut-outs | [HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) |
| **Align and composite** | ORB/RANSAC alignment proposals, occlusion masks, photometric overlap matching, automatic placement from alignment transforms, per-pixel provenance and missing-region maps | [HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) |
| **Manifests and overlays** | schema-validated `asset-manifest.v1` and `playfield-map.v1` with a normalized coordinate registry (physical dimensions explicitly unverified) plus overlay previews | [HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) |
| **Browse and share** | self-contained offline asset browser with contact sheets and verified links; multi-machine portfolio page with qualification issues | [HOWTO-PUBLISH.md](docs/HOWTO-PUBLISH.md) |
| **Local UI** | loopback web UI over 50 VPMU machines and 6 curated Stern SPIKE 3 releases: machine picker, editable search URLs, gallery and rectify helper | [HOWTO-UI.md](docs/HOWTO-UI.md) |
| **MCP service** | read-only Model Context Protocol server (8 tools) for agents and VPX-MCP-style consumers | [HOWTO-PUBLISH.md](docs/HOWTO-PUBLISH.md) |
| **Portable** | runs from source or as a single-file Windows executable (`dist\pinball-assets.exe`, ~74 MB with OpenCV bundled) | [GETTING-STARTED.md](docs/GETTING-STARTED.md) |

## Screenshots

| Rectify helper | Stern SPIKE 3 evidence |
| --- | --- |
| ![Rectify helper with labelled grid and numbered corners](docs/screenshots/ui-rectify.png) | ![Curated Stern SPIKE 3 machine details with quoted evidence](docs/screenshots/ui-spike3.png) |

| Offline asset browser | Multi-machine portfolio |
| --- | --- |
| ![Offline asset browser with contact sheets and cards](docs/screenshots/offline-browser.png) | ![Multi-machine portfolio with qualification card](docs/screenshots/portfolio.png) |

More detail on each screen is in [docs/HOWTO-UI.md](docs/HOWTO-UI.md) and [docs/HOWTO-PUBLISH.md](docs/HOWTO-PUBLISH.md).

## Quick start

```powershell
git clone https://github.com/ajbergh/pinball-asset-toolkit.git
cd pinball-asset-toolkit
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"

# Option A: local UI (machine list, gallery, rectify helper)
pinball-assets ui --port 8000

# Option B: CLI pipeline
pinball-assets ingest   --config configs/machines/stern-acdc-remastered.yaml --input "C:\path\to\photos"
pinball-assets process  --config configs/machines/stern-acdc-remastered.yaml
pinball-assets analyze  --config configs/machines/stern-acdc-remastered.yaml
pinball-assets detect   --config configs/machines/stern-acdc-remastered.yaml   # boundary proposals
pinball-assets manifest --config configs/machines/stern-acdc-remastered.yaml
pinball-assets browser  --config configs/machines/stern-acdc-remastered.yaml
```

`rectify`, `parts`, `align` and `composite` read their settings (`processing.rectify`, `components`, `compositing`) from the machine config; see [docs/HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md) for those snippets.

Python 3.11+ (developed and tested on Python 3.14 on Windows). Prefer an executable? `pwsh -File scripts\build-exe.ps1` builds `dist\pinball-assets.exe`, and `pwsh -File scripts\start-ui.ps1 -FromExe` launches the UI from it. Install details, workspace layout and troubleshooting are in [docs/GETTING-STARTED.md](docs/GETTING-STARTED.md).

## Status

**Working today:** local inventory and archive CLI, permission-aware offline and live discovery/acquisition, perceptual QA and near-duplicate clusters, rectification (manual landmarks and automatic OpenCV proposals), annotated component crops, multi-photo alignment proposals, provenance-tracked compositing with occlusion masks, photometric overlap matching and automatic placement, versioned manifests and overlays, self-contained offline browser with contact sheets, loopback UI over the VPMU and Stern SPIKE 3 machine lists, read-only MCP service, multi-machine portfolio view and a single-file Windows executable.

**Still open:** automatic component segmentation, overlap blending (cross-fade), measured accuracy on real photographs (synthetic fixtures only so far), video/document research, verified physical playfield dimensions, a VPX-MCP consumer fixture and real-photo qualification for other machines. See [ROADMAP.md](ROADMAP.md) for the phase-by-phase plan and checkpoints.

## Documentation

- **[docs/GETTING-STARTED.md](docs/GETTING-STARTED.md)** - install, build the exe, first workspace, command map, troubleshooting.
- **[docs/HOWTO-COLLECT.md](docs/HOWTO-COLLECT.md)** - ingest local images, offline discovery, opt-in live acquisition, responsible use.
- **[docs/HOWTO-PROCESS.md](docs/HOWTO-PROCESS.md)** - QA, rectification, parts, alignment, compositing, manifests, overlays.
- **[docs/HOWTO-UI.md](docs/HOWTO-UI.md)** - the local UI tour, rectify helper, Stern SPIKE 3 list, endpoints.
- **[docs/HOWTO-PUBLISH.md](docs/HOWTO-PUBLISH.md)** - offline browser, portfolio, packaging, MCP service.
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** - module map, manifest schemas and invariants.
- **[docs/ACCEPTANCE_RUNS.md](docs/ACCEPTANCE_RUNS.md)** - recorded live-run evidence.
- **[docs/CODEX_PROMPTS.md](docs/CODEX_PROMPTS.md)** - implementation prompts and notes per increment.
- **[ROADMAP.md](ROADMAP.md)** - phases, checkpoints and open work. **[AGENTS.md](AGENTS.md)** - working rules.
- **[docs/README.md](docs/README.md)** - documentation index and screenshot gallery.

## Responsible use

Respect site access controls, licenses, robots policies and rate limits; do not defeat DRM or paywalls. This project does not grant permission to redistribute third-party photographs, playfield artwork, music, ROMs or scanned manuals. Downloaded material and workspaces (`output/`, `cache/`, `workspace/`) are Git-ignored, and the demo screenshots in this README use a synthetic workspace with generated shapes only.

## License

MIT. See [LICENSE](LICENSE).
