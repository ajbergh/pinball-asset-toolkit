# Pinball Asset Toolkit

A reusable, provenance-first research and image-processing toolkit for pinball table recreation. The long-term goal is to discover permitted reference material, create playfield/component image assets, and export structured references consumable by VPX-MCP.

**Status:** local inventory, acquisition, processing and archive CLI, permission-aware live discovery and acquisition (Phases 1-2), an offline perceptual QA / near-duplicate pass (Phase 3), perspective rectification with manual landmarks and automatic OpenCV boundary proposals (Phase 4), manual-annotation component region crops (Phase 5), coverage compositing with provenance maps, occlusion masks, photometric overlap matching and automatic multi-photo alignment/placement (Phase 6), schema-validated versioned manifests with a normalized coordinate registry (Phase 8, dimensions unverified), a self-contained offline asset browser (Phase 9), and a loopback web UI over the VPMU machine list and released Stern SPIKE 3 machines with editable search URLs, gallery and rectify helper, plus a read-only MCP service over the machine list and workspaces and a multi-machine portfolio/qualification view (Phase 12 start). Automatic component segmentation, overlap blending, calibrated real-photo accuracy, video/document research, VPX-MCP interoperability and multi-machine qualification with real photographs remain roadmap work.

## Quick start (Python 3.11+)

```powershell
git clone https://github.com/ajbergh/pinball-asset-toolkit.git
cd pinball-asset-toolkit
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pinball-assets init --config configs/machines/stern-acdc-remastered.yaml
pinball-assets ingest --config configs/machines/stern-acdc-remastered.yaml --input "C:\\path\\to\\photos"
pinball-assets process --config configs/machines/stern-acdc-remastered.yaml
pinball-assets report --config configs/machines/stern-acdc-remastered.yaml
pinball-assets package --config configs/machines/stern-acdc-remastered.yaml
pytest
```

Image ingestion accepts JPEG, PNG, TIFF, WEBP, BMP, and GIF (first frame) through Pillow; original bytes are copied unchanged, then indexed by SHA-256. Duplicate originals are recorded as source references rather than duplicated. Processing creates EXIF-corrected playfield-oriented bounding-box crops when a crop is configured; otherwise it creates non-destructive full-frame PNG references. **No images are automatically fetched from third-party sites in this initial version.**

## Pipeline and commands

`init` creates a local workspace, `ingest` imports local material, `process` renders working PNG references, `report` creates CSV/JSON manifests, `package` creates a reproducible ZIP. `run` executes those steps together with an optional `--input` directory. `status` prints the current inventory. `analyze` writes `metadata/quality.json`: per-asset difference hash, sharpness and clipping measurements, near-duplicate clusters, and one representative per cluster (also produced by `run`). `info` reports resolved resource/working roots and bundled resources (useful for a built exe). `detect` proposes playfield boundaries and `rectify` warps the selected quad (operator landmarks or auto proposals); `parts` and `composite` are operator-driven steps described below.

Metadata lives alongside the workspace under `output/<machine-id>/metadata/`; downloads and third-party images are ignored by Git. Consult [ROADMAP.md](ROADMAP.md), [AGENTS.md](AGENTS.md), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Image QA and near-duplicate clustering (Phase 3)

`pinball-assets analyze --config <config>` (also run by `run`) measures every ingested original and writes `metadata/quality.json`:

- `dhash` - 64-bit difference hash of a 9x8 greyscale thumbnail.
- `sharpness` - variance of a Laplacian response after resizing the greyscale image to a 512 px long side, so scores are comparable across resolutions; lower means blurrier.
- `dark_clip_fraction`, `bright_clip_fraction` - share of near-black and near-white pixels. This is an exposure heuristic, not occlusion detection.
- `cluster`, `duplicate_count`, `representative` - near-duplicates join a cluster when their hashes are within Hamming distance 6 of the cluster's first member; the representative is the sharpest member, then the largest, then the least clipped, then lowest SHA-256 for determinism.

Scores are deterministic heuristics validated only against the labelled synthetic gallery in `tests/test_quality.py` (four captures of one view plus two distinct views). Thresholds are unvalidated defaults for real photographs, and distinct clusters are treated as distinct views rather than proven angles. Every original is re-verified by SHA-256 before measurement and originals are never modified.

## Perspective rectification (Phase 4: manual landmarks and automatic proposals)

Rectification takes either operator-supplied corner landmarks or automatic boundary proposals from OpenCV. Declare the quad in the machine config (coordinates in EXIF-normalised source pixels, any winding order, convex and at least 5% of the image area) and supply the target size explicitly - no playfield dimension is assumed:

```yaml
processing:
  rectify:
    asset: "0123456789abcdef"   # optional: restrict to one asset id; omit to apply to all
    corners: [[120, 60], [520, 40], [560, 420], [80, 440]]
    target_size: [400, 500]
```

**Automatic boundary proposals.** Set `auto: true` instead of `corners` (and optionally `confidence_threshold`, default 0.6):

```yaml
processing:
  rectify:
    auto: true
    confidence_threshold: 0.65
    target_size: [400, 500]
```

`detect.py` resizes the image to a 1024 px working side, builds an edge map (bilateral filter, median-threshold Canny, dilation and closing), finds contours, approximates convex 4-point polygons, scores candidates by edge support (share of sampled perimeter within 2.5 px of an edge pixel), area fraction and side ratio, refines corners by fitting lines to the supporting contour points, and returns corners in original pixel coordinates ordered clockwise from the top-left-most corner plus a confidence in [0, 1]. `pinball-assets detect --config <config> [--threshold 0.6] [--asset <id>]` records proposals for every original in `metadata/detection.json` (`detected` / `uncertain` per asset with corners, confidence, method, area fraction, aspect ratio and edge support) without rectifying anything. In `rectify` auto mode, assets below the threshold stay unrectified and are recorded as `refused` with the confidence and reason; rectified records carry `landmarks_source: "auto"`, `confidence` and `detection_method`, and manual mode records `landmarks_source: "operator"` with top-level `mode: "manual"` (`mode: "auto"` and `confidence_threshold` for auto).

**Dependency decision.** Automatic detection uses `opencv-python-headless` (with `numpy`, which it pulls in) rather than numpy alone: the tasks need Canny/contour/`approxPolyDP`/line-fit primitives here and ORB/SIFT feature matching with RANSAC homography for the later Phase 5-6 work, all provided by OpenCV as tested C++ code. The headless wheel has no GUI/Qt dependency, ships an abi3 wheel that installs on Python 3.14, and both licences (Apache-2.0 OpenCV, BSD numpy) fit this MIT project. Cost: ~157 MB installed and the PyInstaller exe grows from ~17 MB to ~74 MB.

`pinball-assets rectify --config <config>` then writes `rectified/<asset-id>.png` per rectified asset and `metadata/rectification.json` with the source landmarks, target size, 3x3 source-to-target matrix, reprojection residual and a per-asset status (`rectified`, `refused` with a reason, or `skipped` when another asset was selected). Assets that are not selected or whose quad fails validation stay unrectified: originals remain in `originals/`, working PNGs in `processed/`, and rectified output in `rectified/`. Originals are re-verified by SHA-256 and never modified.

The landmark fixture in `tests/test_geometry.py` rectifies a synthetic tilted quad with four interior fiducials; measured worst-case fiducial error after warping is 0.26 px with a reprojection residual of 1.2e-13 px. Automatic proposals are measured in `tests/test_detect.py`: a tilted 640x480 playfield scene is detected with confidence 1.0 and edge support 1.0, every corner within 3 px of the drawn quad; a 2.5x scaled 1600x1200 version maps back within 6 px; solid, gradient/circle and noise images yield no confident candidate and are refused in auto mode. These are synthetic checks - accuracy on real photographs is not measured yet and the confidence threshold is a default, not a calibrated probability.

## Component regions from manual annotations (Phase 5)

Component export is annotation-driven: no part artwork is invented and no automatic segmentation exists. Add region polygons to the machine config:

```yaml
components:
  taxonomy:
    - key: ramp
      editions: [Premium, Limited Edition]
  regions:
    - asset: "0123456789abcdef"
      category: ramp
      edition: Premium
      label: "Left ramp entrance"
      polygon: [[60, 50], [180, 50], [180, 140], [60, 140]]
      transparent: true        # optional cut-out with an alpha mask
      source: original         # or rectified for rectified/<id>.png
      review: unreviewed       # unreviewed | accepted | rejected
```

`pinball-assets parts --config <config>` writes `parts/<asset-id>/<category>-<nn>.png` tight crops and `metadata/parts.json`. Category keys come from the built-in taxonomy (`ramp`, `plastic`, `insert`, `flipper`, `cannon`, `bell`, `train`, `tnt`, `wiring`, `playfield`, `backglass`, `cabinet`, `other`); unknown categories, unknown editions, out-of-bounds, degenerate or too-short polygons and unknown assets are rejected. A region is `applicability: declared` only when its category edition is listed in the configured taxonomy, otherwise `unverified`. Regions marked `review: rejected` are recorded but not exported (a manual QA override); `transparent: true` exports RGBA with the polygon as alpha mask.

Each region records an `outline-edge-heuristic` score: mean edge response along the polygon boundary relative to the interior mean. On the test fixture an outline aligned to a drawn feature scores 0.96 while a polygon placed on flat colour scores 0.0, but this is an unvalidated heuristic, not a segmentation accuracy benchmark.

## Coverage compositing with provenance (Phase 6)

Compositing places declared layers on an operator-chosen canvas: no blending and no generative fill. Declare the canvas and layers in the machine config, or let `auto_align` build the layers from the alignment transforms:

```yaml
compositing:
  canvas: [400, 500]
  layers:
    - asset: "0123456789abcdef"
      source: rectified       # original, rectified, processed or aligned
      offset: [0, 0]          # top-left placement on the canvas
      crop: [0, 0, 200, 500]  # optional source crop
      mask: [[0, 0], [200, 0], [200, 500], [0, 500]]   # optional inclusion polygon
      exclude:                # optional occlusion polygons (one polygon or a list)
        - [[10, 10], [60, 10], [60, 60], [10, 60]]
      normalize: overlap-match   # optional per-channel gain/offset fitted to the overlap
```

`pinball-assets composite --config <config>` writes three images into `composite/`: `composite.png` (RGBA, uncovered pixels transparent), `provenance.png` (a layer index per covered pixel, 0 where uncovered) and `missing.png` (255 where nothing covers the canvas), plus `metadata/composite.json` (schema v2) with per-layer placement, placed/overlapping/excluded pixel counts, optional normalisation gain/offset and `covered_pixels`, `missing_pixels`, `coverage_fraction`, `overlap_pixels`, `normalized_layers`, `excluded_pixels`, `excluded_filled_pixels`, `excluded_unfilled_pixels` and `missing_bbox`.

Rules: layers are applied in declaration order and the earlier layer wins where they overlap; overlaps are counted rather than blended, so a conflict is visible in the manifest. `exclude` polygons mark occlusions (glare, a ball, a hand): excluded pixels are never placed or counted as covered and stay transparent unless a later real layer covers them - `excluded_filled_pixels` counts holes filled from another real photo and `excluded_unfilled_pixels` counts what is still missing. `normalize: overlap-match` fits a per-channel gain/offset so the layer's mean and standard deviation match the already-covered overlap (recorded per layer as `mode`, `pixels`, `gain`, `offset`; at least 64 overlapping pixels are required and gain is clamped to [0.2, 5.0]). `source: aligned` uses `aligned/<asset-id>.png` with its alpha channel as the inclusion mask, and `source: processed` uses the processed PNG. Uncovered pixels keep alpha 0 and are never filled - every composite pixel is traceable to an actual ingested, rectified, processed or aligned asset via the provenance map. Layers placed partly outside the canvas are marked `clipped`. The canvas size is an operator choice, not a validated playfield dimension, and accuracy of placement is not measured on real photographs.

### Automatic placement from alignment transforms (`auto_align`)

```yaml
compositing:
  auto_align: true
  # canvas: [400, 500]        # optional, defaults to the reference frame size
  # normalize: true           # optional photometric overlap-match on aligned layers
  occlusions:                 # optional canvas-coordinate polygons excluded per asset
    "0123456789abcdef":
      - [[10, 10], [60, 10], [60, 60], [10, 60]]
```

With `auto_align: true` the layers are generated from `metadata/alignment.json` (run `align` first): the reference asset (processed image, else original) at `[0, 0]`, then one layer per `aligned` pair using its `aligned/<asset-id>.png` at `[0, 0]`. `occlusions` attaches `exclude` polygons to the matching layer, so the reference's occluded areas are filled from the other real photos and the provenance map records which photo supplied each pixel. `compositing.layers` cannot be combined with `auto_align`; `metadata/composite.json` records the `auto_align` block (`reference`, `width`, `height`, `aligned_layers`, `ignored_pairs`). In `tests/test_composite.py` a textured 480x640 scene and a homography-warped view are aligned and composed: excluding a 141x141 px polygon on the reference fills all 19,881 pixels from the aligned photo (`excluded_filled_pixels == excluded_pixels`), the provenance map shows layer 2 inside the hole and layer 1 elsewhere, and the filled pixels match the reference within the neighbourhood tolerance.

### Multi-photo alignment proposals (automatic feature matching)

`pinball-assets align --config <config> [--reference <asset-id>]` matches ORB keypoints between a reference asset (default: the sharpest quality representative, else the lowest SHA-256 asset) and every other asset's working image (processed PNG, falling back to the original), keeps Lowe-ratio matches (0.75), estimates a homography onto the reference frame with RANSAC (3 px threshold, fixed RNG seed for deterministic results) and records `metadata/alignment.json` per pair: `matches`, `inliers`, `inlier_ratio`, `confidence`, the 3x3 `matrix`, `reprojection_error_px` (worst inlier) and status `aligned`, `refused` (with reason: insufficient matches, too few inliers or low inlier ratio) or `skipped` (reference). Accepted pairs are warped into the reference frame as `aligned/<asset-id>.png` RGBA images whose uncovered pixels stay transparent - nothing is blended or filled, and originals are re-verified by SHA-256 and never modified. The fixture in `tests/test_align.py` warps a textured 480x640 scene with a known homography; the recovered matrix maps four sample points back within 0.87 px, an unrelated image is refused with too few inliers, and repeated runs are byte-identical. Overlap blending (cross-fade) and photographed regression cases remain open.

## Versioned interchange manifests (Phase 8)

`pinball-assets manifest --config <config>` aggregates the workspace metadata into two versioned files validated against the JSON Schemas shipped in [`schemas/`](schemas/):

- `metadata/asset-manifest.v1.json` - one entry per asset with SHA-256, relative original path, dimensions, edition/license state, processed and rectified outputs, quality metrics, exported parts and provenance (URL records plus a local source count - absolute local paths are deliberately excluded).
- `metadata/playfield-map.v1.json` - a coordinate transform registry (`source_to_rectified`, `rectified_to_normalized`, composed `source_to_normalized`, landmarks, reprojection residual) and normalized placements for exported part regions, mapped through the transform that matches each region's declared `source`.

Normalized space is `[0, 1]` with a top-left origin and is defined as fractions of the operator-supplied target size. `dimensions_verified` is therefore always `false` with an explicit note: no physical playfield dimension is measured or assumed. Placements whose asset has no rectification transform are kept with `normalized_polygon: null` and an `unmapped_reason`.

Schema validation is performed by a small dependency-free validator in `manifests.py` covering the subset of JSON Schema used by these documents (type, required, properties, additionalProperties, items, enum, const, bounds, lengths).

`pinball-assets overlays --config <config>` draws the mapped normalized placements back onto each rectified image: one PNG per rectified asset under `overlays/<asset-id>.png` with an outline colour per part category and a label at the first vertex, plus `metadata/overlays.json` (per overlay: asset, output, target size, placement count; summary: overlays, mapped placements, unmapped placements). Unmapped placements (no rectification transform) are counted but not drawn, stale overlay PNGs are removed on rebuild, and the source assets are never modified. Outstanding: a VPX-MCP consumer fixture and physical playfield dimension verification.

## Offline asset browser (Phase 9)

`pinball-assets browser --config <config>` writes `browser/index.html`, thumbnails under `browser/thumbs/` and `metadata/browser.json`. The page is fully self-contained: inline CSS and inline JS, no external fonts, scripts or URLs, and every `src`/`href` is a relative path inside the workspace, so it works after extracting the packaged ZIP.

Each asset card shows processed and original thumbnails, links to the original, processed, rectified and part files, dimensions, edition, licence, source hosts, source count, sharpness, clipping and cluster membership. Filters cover free-text search, edition, source host and "representatives only". Cards and the header carry a `licence unknown - redistribution not approved` warning whenever the recorded licence is unknown, and the dashboard summarises asset, cluster, representative and sharpness counts plus composite coverage, missing and overlap pixels (or "no composite built").

Every `src`/`href` is verified during the build: links must stay inside the workspace and resolve to existing files, and any external URL is reported, so a broken or unsafe reference fails the command instead of shipping a broken page. `verify_links` can be run independently to re-check a page. `metadata/browser.json` records card, contact-sheet and link counts.

The build also writes **contact sheets** under `browser/contact-sheets/sheet-NN.jpg` (up to 12 labelled thumbnails per sheet, 4 columns, using processed images when present), links them from a "Contact sheets" section of the page and records them as `contact_sheets` in `metadata/browser.json`. Stale sheets are removed on rebuild and an empty workspace writes none. The real 57-image AC/DC Remastered workspace produced 5 sheets and 233 verified links with none broken.

## Local UI (VPMU and Stern SPIKE 3 machine picker)

`pinball-assets ui --port 8000` starts a loopback-only (`127.0.0.1`) web UI and prints its URL. It is a small front end over the same pipeline:

- **Machine picker** - every machine in the bundled VPMU snapshot (50 machines, 103 ROM sets across Stern SPIKE 2, Chicago Gaming, Pedretti Gaming, Spooky Pinball, American Pinball and Dutch Pinball), grouped by manufacturer, plus the six released Stern SPIKE 3 machines tracked in `data/stern-spike3-machines.json` (see below). A live filter narrows the dropdown by title, manufacturer, platform or id and reports "N of 56 machines shown"; options show set and collected-image counts, and the header summarises which workspaces already hold images. The snapshot is factual metadata parsed from the VPMU README (`data/vpmu-machines.json`, with source URL, SHA-256 and date) and refreshed with `python tools/update_vpmu_machines.py`. No ROMs or VPMU code are included.
- **Machine details** - selecting a machine shows platform badges (SPIKE 2 / SPIKE 3 / unconfirmed), release date and source, the quoted platform evidence (or the unconfirmed note) and, for curated titles, **Add suggested source** buttons that append the suggested URL and its host to the form without saving.
- **Workspace aliases** - a machine record may list `workspace_aliases`; if an alias folder already holds `metadata/assets.json` the UI uses it, so AC/DC Remastered (`ac-dc-remastered`) opens the existing 57-image `output/stern-acdc-remastered` workspace from the CLI config instead of an empty folder.
- **Editable search URLs and approved hosts** - per-machine working state is stored in `cache/ui/<machine-id>.yaml` (Git-ignored) and the workspace is `output/<machine-id>` (or the aliased folder). Page URLs are scanned for image links; URLs ending in an image suffix become image candidates directly. Invalid URLs, host names and years are rejected with a message in the status panel and a toast.
- **Network opt-in** - live requests stay disabled until the checkbox is ticked and saved; when enabled they still go through `PublicClient` (approved hosts only, robots.txt, crawl delay, retries, resume).
- **Buttons** - Save, Discover images, Download (with limit), Process & analyze. The status panel lists summaries, per-URL records and every error in red; transient toasts confirm saves, finished jobs, rectifications and errors.
- **Collected images gallery** - clickable, keyboard-focusable cards of the workspace's processed/rectified images with dimensions, source host, sharpness and badges (rectified, representative, licence unknown). Clicking or pressing Enter selects the card for rectification and highlights it; an empty state explains how to collect images.
- **Rectify helper** - pick an asset to see the labelled coordinate grid on a canvas: click the grid to place up to four numbered corners (drawn as a polygon), or type `x,y` lines; **Clear corners** resets them. The result or the refusal reason appears in the status panel and as a toast.
- **Layout and theme** - responsive single-column layout (max 1200px, mobile-friendly), dark theme by default with a light theme via `prefers-color-scheme`, visible focus outlines and `aria-live` status/toast regions.

The server exposes only `/`, `/api/machines`, `/api/machine`, `/api/run`, `/api/rectify`, `/api/image` and `/api/grid`; image paths are confined to the selected workspace and paths that escape it are rejected. `/api/machines` returns per-machine `images` and `rectified` counts plus the curated SPIKE 3 provenance (`stern_spike3`: source, date, note and confirmed/unconfirmed counts); `/api/machine` adds `suggested_sources` and the resolved workspace folder name.

### Stern SPIKE 3 releases

VPMU emulates Stern's SPIKE 2 platform, so its README lists nothing newer. Stern's SPIKE 3 titles are tracked separately in `data/stern-spike3-machines.json`, and `machines.py` merges them into the UI dropdown as **Stern (SPIKE 3)** and **Stern (SPIKE 3, unconfirmed)** groups:

| Title | Release | Platform evidence |
| --- | --- | --- |
| Star Wars: Fall of the Empire | 2025-09-02 | Stern release 2025-09-12: "launch on Stern's next-generation SPIKE 3 technology platform"; Pinball News calls it the first cornerstone game with the new Spike 3 controller board |
| The Walking Dead Remastered | 2025-11-05 | Stern release 2025-11-04: "features Stern's next-generation SPIKE 3 technology platform" |
| Pokémon | 2026-02-13 | Stern release 2026-02-13: "Powered by Stern's SPIKE 3 technology" |
| AC/DC Remastered | 2026-10-14 | Stern release 2026-10-15: "fully integrated on the SPIKE 3 platform" |
| Fallout | 2026-09-13 | released after SPIKE 3 launched; no published SPIKE 3 statement found (grouped as unconfirmed) |
| TRANSFORMERS: More Than Meets the Eye | 2026-05-06 | released after SPIKE 3 launched; no published SPIKE 3 statement found (grouped as unconfirmed) |

Each confirmed entry stores the quoted evidence URL and sentence fragment in the JSON file; `machines.py` rejects a confirmed entry without HTTP(S) evidence that names SPIKE 3, an unconfirmed entry without an explanatory note, and entries not ordered newest-first. Selecting a machine in the UI logs its platform evidence (or the unconfirmed note) in the status panel. These titles have no VPMU set codes, so they show no set count; their workspaces are `output/<machine-id>`. The list is curated (not scraped) and dated (`fetched_at` in the file) because Stern's press releases are the source of record. `pinball-assets info` reports the SPIKE 3 confirmed/unconfirmed counts next to the VPMU snapshot counts.

## MCP service (read-only)

`pinball-assets mcp` runs a read-only Model Context Protocol server on stdio (newline-delimited JSON-RPC 2.0, MCP protocol version `2025-06-18`, older versions negotiated). Point any MCP client at the command; no network or config file is needed. Eight tools are exposed:

| Tool | Arguments | Returns |
| --- | --- | --- |
| `list_machines` | `include_workspace?` | the 56-machine list (VPMU + Stern SPIKE 3) with platform status, release date and optional per-workspace image counts |
| `machine_status` | `machine` | workspace path, image/rectified counts, which pipeline stages have written metadata and the saved UI config |
| `list_assets` | `machine`, `limit?` | collected assets with dimensions, host, edition, licence, quality summary and rectified state |
| `inspect_asset` | `machine`, `asset` | provenance, quality metrics, rectification landmarks/matrix/residual, part regions and file presence |
| `acquisition_report` | `machine` | candidate counts, download statuses, unapproved hosts, failures (uses the saved approved-host list) |
| `list_candidates` | `machine`, `kind?`, `host?`, `limit?` | discovery catalog candidates with their latest acquisition status (read-only research/search) |
| `get_manifest` | `machine`, `kind` | schema-validated `asset-manifest` or `playfield-map` document |
| `list_workspaces` | - | every workspace under the output root that holds assets, with image counts and known/unknown machine ids |

Every tool is addressed by machine id and resolved under the output root; no tool accepts a filesystem path, so traversal is impossible by construction (unknown or path-like ids return a tool error). Protocol problems return JSON-RPC errors (`-32700` parse, `-32600` invalid request, `-32601` unknown method, `-32602` unknown tool/bad params); tool failures return `isError: true` content with the reason. Notifications (no `id`) are accepted without a response. The service is read-only: writes stay in the CLI and the loopback UI.

```powershell
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}' |
  pinball-assets mcp
```

## Multi-machine portfolio (Phase 12 start)

`pinball-assets portfolio [--output-root <dir>]` scans every machine workspace under the output root (default `output/`, any directory with `metadata/assets.json`) and writes a reproducible cross-machine view:

- `portfolio/portfolio.json` - one qualification record per workspace: known machine id/title/manufacturer/platform (workspace aliases such as `stern-acdc-remastered` → AC/DC Remastered are resolved), asset/processed counts, rectified and exported-part counts, quality clusters/representatives, composite coverage, manifest presence + schema validity + SHA-256, browser cards/contact sheets/broken links, overlay count, whether originals still match their recorded SHA-256, the representative thumbnail path, a `qualified` flag and an `issues` list (missing stages, invalid manifests, broken browser links, unknown licences).
- `portfolio/index.html` - a self-contained page (inline CSS, no external URLs, light/dark theme) with one card per machine, the issue list and relative links to each machine's offline browser, manifests and overlays. Every `src`/`href` is verified to stay inside the output root and to exist before the JSON is written.

The real AC/DC Remastered workspace (57 assets) reports valid manifests, 57 browser cards with 5 contact sheets and no broken links, overlays built, and four open issues: no rectification report, no parts report, no composite built and 57 assets with unknown licence. Multi-machine qualification with real photographs of the other Phase 12 machines still depends on operator-supplied material.

## Scripts

```powershell
pwsh -File scripts\build-exe.ps1 -Clean    # builds dist\pinball-assets.exe (PyInstaller, single file)
pwsh -File scripts\start-ui.ps1            # serves the UI at http://127.0.0.1:8000/
pwsh -File scripts\start-ui.ps1 -FromExe   # same, using the built dist\pinball-assets.exe
```

`build-exe.ps1` creates `.venv` when missing (override with `-Python`/`-Venv`), installs the package with the `exe` extra (`pyinstaller`), bundles `schemas/`, `data/`, OpenCV and numpy into a single-file console executable under `dist/` (~74 MB, up from ~17 MB before OpenCV) and smoke-tests it: `--help` plus `info`, asserting the frozen flag, the bundled VPMU snapshot and the schemas. Use `-Clean` to wipe previous PyInstaller work files and `-SkipInstall` to reuse an existing environment.

`start-ui.ps1` prefers `dist\pinball-assets.exe` when `-FromExe` is passed, otherwise `.venv\Scripts\pinball-assets.exe`, otherwise `.venv\Scripts\python.exe -m pinball_assets`; `-Port` changes the loopback port (default 8000) and `-OpenBrowser` opens the page once the server starts. Ctrl+C stops it.

A built executable is frozen-aware: read-only resources are read from the bundle, while `output/` and `cache/` are written beside the executable. `pinball-assets info` prints the resolved bundle and working roots, the VPMU snapshot counts, the Stern SPIKE 3 confirmed/unconfirmed counts and the bundled schemas.

## Responsible acquisition

Respect site access controls, licenses, robots policies and rate limits. Do not attempt to defeat DRM or paywalls. This project does not grant permission to redistribute third-party photographs, playfield artwork, music, ROMs, or scanned manuals. Output archives are local by default.

## Development

```powershell
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

Contributions should keep original files immutable, source provenance traceable, and unverified research distinct from verified machine facts.

## Offline discovery (Phase 1 increment)

```powershell
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --dry-run
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --html gallery.html --page-url https://example.org/gallery --edition Premium
```

Discovery extracts candidate URLs from saved HTML and curated seeds, without network requests. Candidate permissions remain unknown; edition labels are supplied by the operator. Seed URLs are starting points, not verified live sources. The catalog is written to metadata/discovery.json (or printed with --dry-run). Successive runs merge observations into the catalog. Use `--replace-catalog` to start over. Dry-run prints only the current discovery batch.

Catalogs are validated on write against [`schemas/discovery-catalog.v1.schema.json`](schemas/discovery-catalog.v1.schema.json) (`schema_version` 1, machine id, candidates with `url`/`kind` and source provenance fields `page_url`, `edition`, `evidence`, `priority`, `observed_at`); an invalid catalog raises before anything is written. `pinball-assets acquisition-report` includes a `coverage` block (`candidates`, `by_kind`, `by_permission`, `hosts`, `source_pages`, `excluded`, `without_sources`) so gaps such as candidates without provenance are visible.

## Live discovery and acquisition (experimental)

Review source terms and set source_policy.allow_network_downloads to true in the machine YAML. Explicitly approve each required HTTPS host. Then run:

```powershell
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --live
pinball-assets download --config configs/machines/stern-acdc-remastered.yaml --live --limit 50
pinball-assets process --config configs/machines/stern-acdc-remastered.yaml
pinball-assets package --config configs/machines/stern-acdc-remastered.yaml
````

Robots rules are checked, requests are bounded and redirects are validated hop by hop. Unknown redistribution rights remain unknown. This is an experimental trusted-local CLI, not a hardened network service. Live dry-run still fetches pages. Source URLs have not been verified against live sites.

Transport protections in `src/pinball_assets/http.py`: system proxies are disabled; every URL must be HTTPS on an explicitly approved host with the default port; each hostname is resolved and rejected unless every answer is globally routable; the resolved address is then pinned so the connection itself targets the validated address rather than a second DNS answer (TLS SNI and certificate checks still use the hostname); `robots.txt` is fetched per host with its `Crawl-delay` honoured and a per-host minimum delay applied; response size and retry counts are bounded; redirects are followed only hop by hop through the same validation, robots check and loop detection, with the final URL recorded as provenance.

Downloaded images are reused by URL when the stored SHA-256 still matches. Use `download --live --refresh` to refetch. Responsive image width hints influence candidate order within source priority. The primary asset manifest retains URL acquisition evidence. Transient HTTP failures (408/429/500/502/503/504) receive bounded retries that honour a numeric `Retry-After` up to 60 seconds.

Image downloads stream into a per-URL `.part` file in the downloads cache. When a body ends before its declared length, the kept bytes are resumed with a `Range` request on the next attempt or a later run, and the acquisition record reports `resumed: true`. Servers that ignore `Range` restart the file from zero, an oversized partial is discarded, and only a completed, image-verified file is hashed and moved into the cache. If a response is not an image content type or fails Pillow verification, the partial file is removed and the candidate is recorded as failed.

Use `pinball-assets curate --config <config> --exclude <url>` to exclude an existing candidate, or `--include <url>` to restore it. Repeat flags for multiple URLs. `pinball-assets acquisition-report --config <config>` reports candidate counts, pending downloads and failures. The download limit now counts network attempts, not verified cache hits, so repeated batches can advance.

Candidates whose host is not listed in `source_policy.approved_hosts` are skipped before any request: they keep their pending state, do not consume the `--limit` attempt budget, and are summarised by `acquisition-report` under `unapproved_images` and `unapproved_hosts` so the operator can decide whether to approve the host. Seed pages that fail (for example a TLS chain rejected because of a stale intermediate in the local trust store) are reported as errors and never bypassed, and `acquisition-report` separates `failures` for eligible candidates from `inactive_failures` whose candidate was excluded. The shipped AC/DC Remastered config approves the distributor origin plus the two CDNs its seeds reference; a network-enabled copy of that config acquired 57 originals in Run 2. See [docs/ACCEPTANCE_RUNS.md](docs/ACCEPTANCE_RUNS.md) for recorded live run evidence.

Redirects now support approved HTTPS destinations, including changed paths, with robots validation at each hop and final URL provenance. Unapproved hosts are refused. DNS pinning is still outstanding; use only as a trusted local CLI.
