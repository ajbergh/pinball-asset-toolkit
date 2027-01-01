# How to process images into reference assets

This guide walks through turning collected images into working references: working PNGs, quality QA, automatic boundary proposals and rectification, annotated component crops, multi-photo alignment, provenance-tracked compositing, versioned manifests and overlay previews. Nothing here invents artwork: every output is derived from an ingested original (or a rectified/aligned/processed derivative of one), originals are re-verified by SHA-256 and never modified, and uncovered or unverified areas stay empty.

## Render working PNGs

```powershell
pinball-assets process --config configs/machines/stern-acdc-remastered.yaml
```

Processing creates EXIF-corrected playfield-oriented bounding-box crops when a crop is configured; otherwise it creates non-destructive full-frame PNG references under `processed/`.

## Image QA and near-duplicate clustering (Phase 3)

`pinball-assets analyze --config <config>` (also run by `run`) measures every ingested original and writes `metadata/quality.json`:

- `dhash` - 64-bit difference hash of a 9x8 greyscale thumbnail.
- `sharpness` - variance of a Laplacian response after resizing the greyscale image to a 512 px long side, so scores are comparable across resolutions; lower means blurrier.
- `dark_clip_fraction`, `bright_clip_fraction` - share of near-black and near-white pixels. This is an exposure heuristic, not occlusion detection.
- `cluster`, `duplicate_count`, `representative`, `merge_reason`, `dhash_distance`, `content_correlation` - every cluster merge is verified by content-thumbnail correlation >= 0.985 (transparency composited over white, uniform background border trimmed, 32x32 grey, zero-mean unit-norm). Entries are visited best-first; each unassigned entry becomes a representative and absorbs every remaining entry whose content thumbnail correlates with it, so a difference-hash match alone never merges two images. A member's `merge_reason` is `difference-hash+content-correlation` when its dHash distance to the representative is <= 6 and the correlation passes, `content-correlation` when only the content pass matches (for example rescaled or differently padded copies), and `representative` for the representative. `dhash_distance` and `content_correlation` are measured against the cluster representative. The representative is the largest member, then the sharpest, then the least clipped, then lowest SHA-256 for determinism: resolution leads because the 512 px sharpness score can rate a small JPEG copy above the full-resolution original it duplicates.
- Evidence: each cluster carries `merge_reason` (`singleton`, `difference-hash+content-correlation`, `content-correlation` or `mixed`), `min_content_correlation` and an `evidence` list with every member's `role`, `dhash_distance`, `content_correlation` and `merge_reason`. Top-level `content_correlation_threshold` records the threshold, and `dhash_content_rejections` / `dhash_rejected_pairs` record every dHash match that failed content verification (pair ids, SHA-256s, distance and correlation).

Scores are deterministic heuristics validated against the labelled synthetic gallery in `tests/test_quality.py` (four captures of one view plus two distinct views, a padded transparent copy and a rescaled white-background copy that only the content pass merges, and a monkeypatched zero-correlation case proving dHash matches are rejected without content evidence) and exercised on real photographs in the Fallout run (`docs/ACCEPTANCE_RUNS.md`, 95 originals -> 63 clusters; 6 dHash-colliding pairs rejected by content verification). Thresholds remain unvalidated defaults for real photographs, and distinct clusters are treated as distinct views rather than proven angles. Every original is re-verified by SHA-256 before measurement and originals are never modified.

## Final deduplicated PNG set (`finalize`)

Once collection and quality analysis are done, export the deliverable with:

```powershell
pinball-assets finalize --config configs/machines/stern-fallout.yaml
# optional: custom archive path, clean regenerable work trees, discard originals explicitly
pinball-assets finalize --config configs/machines/stern-fallout.yaml --archive output/fallout-final.zip --clean-work
pinball-assets finalize --config configs/machines/stern-fallout.yaml --clean-work --discard-originals
```

`finalize` refreshes `process` and runs `analyze` (content-verified clusters), then writes
`final/<edition>/<name>.png` with one processed PNG per cluster representative, grouped by
edition slug (for example `premium/stern-backglass.png` and
`limited-edition/tycoon-fallout-limited-detail-2.png`), plus `final/manifest.json` (original
SHA-256, PNG SHA-256, dimensions, source URL/page/evidence, merge reason, dHash distance,
correlation, collapsed members) and per-edition contact sheets. It writes
`output/<workspace-name>-final.zip` (or `--archive`) containing **only those `.png` files** at
edition-relative paths - no `downloads/`, `originals/`, `processed/`, metadata or contact
sheets - with deterministic entry order and timestamps. `package` remains the full workspace ZIP
used for browser portability; `finalize` is the clean image deliverable.

Before any deletion, `finalize` verifies the archive: `ZipFile.testzip()` must pass (no CRC
failure), the ZIP entry list must exactly match the manifest, every archived PNG's SHA-256 must
equal its `final/manifest.json` `png_sha256`, and every final PNG on disk must match too. If
verification fails, finalize raises and deletes nothing.

Cleanup is opt-in and split into two independent flags:

- `--clean-work` removes regenerable working trees only: `downloads/`, `processed/`, `pages/`,
  `browser/`, `rectified/`, `aligned/`, `parts/`, `composite/`, `overlays/`. It **keeps**
  `originals/`, `final/`, `metadata/` and any unrelated files. Re-running `process`/`finalize`
  later works because the originals remain.
- `--discard-originals` additionally removes `originals/` after the same verified-archive
  checks (combine it with `--clean-work` to remove all working trees, or use it alone to keep
  processed PNGs). After originals are discarded, re-running `analyze`/`finalize` requires
  collecting/processing again; `final/`, `metadata/` and the ZIP retain the provenance and
  hashes.

## Perspective rectification (Phase 4: manual landmarks and automatic proposals)

Rectification takes either operator-supplied corner landmarks or automatic boundary proposals from OpenCV. Declare the quad in the machine config (coordinates in EXIF-normalised source pixels, any winding order, convex and at least 5% of the image area) and supply the target size explicitly - no playfield dimension is assumed:

```yaml
processing:
  rectify:
    asset: "0123456789abcdef"   # optional: restrict to one asset id; omit to apply to all
    corners: [[120, 60], [520, 40], [560, 420], [80, 440]]
    target_size: [400, 500]
```

### Automatic boundary proposals

Set `auto: true` instead of `corners` (and optionally `confidence_threshold`, default 0.6):

```yaml
processing:
  rectify:
    auto: true
    confidence_threshold: 0.65
    target_size: [400, 500]
```

`detect.py` resizes the image to a 1024 px working side, builds an edge map (bilateral filter, median-threshold Canny, dilation and closing), finds contours, approximates convex 4-point polygons, scores candidates by edge support (share of sampled perimeter within 2.5 px of an edge pixel), area fraction and side ratio, refines corners by fitting lines to the supporting contour points, and returns corners in original pixel coordinates ordered clockwise from the top-left-most corner plus a confidence in [0, 1]. `pinball-assets detect --config <config> [--threshold 0.6] [--asset <id>]` records proposals for every original in `metadata/detection.json` (`detected` / `uncertain` per asset with corners, confidence, method, area fraction, aspect ratio and edge support) without rectifying anything. In `rectify` auto mode, assets below the threshold stay unrectified and are recorded as `refused` with the confidence and reason; rectified records carry `landmarks_source: "auto"`, `confidence` and `detection_method`, and manual mode records `landmarks_source: "operator"` with top-level `mode: "manual"` (`mode: "auto"` and `confidence_threshold` for auto).

**Dependency decision.** Automatic detection uses `opencv-python-headless` (with `numpy`, which it pulls in) rather than numpy alone: the tasks need Canny/contour/`approxPolyDP`/line-fit primitives here and ORB/SIFT feature matching with RANSAC homography for the later Phase 5-6 work, all provided by OpenCV as tested C++ code. The headless wheel has no GUI/Qt dependency, ships an abi3 wheel that installs on Python 3.14, and both licences (Apache-2.0 OpenCV, BSD numpy) fit this MIT project. Cost: ~157 MB installed and the PyInstaller exe grows from ~17 MB to ~74 MB.

### Outputs and evidence

`pinball-assets rectify --config <config>` writes `rectified/<asset-id>.png` per rectified asset and `metadata/rectification.json` with the source landmarks, target size, 3x3 source-to-target matrix, reprojection residual and a per-asset status (`rectified`, `refused` with a reason, or `skipped` when another asset was selected). Assets that are not selected or whose quad fails validation stay unrectified: originals remain in `originals/`, working PNGs in `processed/`, and rectified output in `rectified/`. Originals are re-verified by SHA-256 and never modified.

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

## Multi-photo alignment proposals (automatic feature matching)

`pinball-assets align --config <config> [--reference <asset-id>]` matches ORB keypoints between a reference asset (default: the sharpest quality representative, else the lowest SHA-256 asset) and every other asset's working image (processed PNG, falling back to the original), keeps Lowe-ratio matches (0.75), estimates a homography onto the reference frame with RANSAC (3 px threshold, fixed RNG seed for deterministic results) and records `metadata/alignment.json` per pair: `matches`, `inliers`, `inlier_ratio`, `confidence`, the 3x3 `matrix`, `reprojection_error_px` (worst inlier) and status `aligned`, `refused` (with reason: insufficient matches, too few inliers or low inlier ratio) or `skipped` (reference). Accepted pairs are warped into the reference frame as `aligned/<asset-id>.png` RGBA images whose uncovered pixels stay transparent - nothing is blended or filled, and originals are re-verified by SHA-256 and never modified. The fixture in `tests/test_align.py` warps a textured 480x640 scene with a known homography; the recovered matrix maps four sample points back within 0.87 px, an unrelated image is refused with too few inliers, and repeated runs are byte-identical. Overlap blending (cross-fade) and photographed regression cases remain open.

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

## Versioned interchange manifests (Phase 8)

`pinball-assets manifest --config <config>` aggregates the workspace metadata into two versioned files validated against the JSON Schemas shipped in [`schemas/`](../schemas/):

- `metadata/asset-manifest.v1.json` - one entry per asset with SHA-256, relative original path, dimensions, edition/license state, processed and rectified outputs, quality metrics, exported parts and provenance (URL records plus a local source count - absolute local paths are deliberately excluded).
- `metadata/playfield-map.v1.json` - a coordinate transform registry (`source_to_rectified`, `rectified_to_normalized`, composed `source_to_normalized`, landmarks, reprojection residual) and normalized placements for exported part regions, mapped through the transform that matches each region's declared `source`.

Normalized space is `[0, 1]` with a top-left origin and is defined as fractions of the operator-supplied target size. `dimensions_verified` is therefore always `false` with an explicit note: no physical playfield dimension is measured or assumed. Placements whose asset has no rectification transform are kept with `normalized_polygon: null` and an `unmapped_reason`.

Schema validation is performed by a small dependency-free validator in `manifests.py` covering the subset of JSON Schema used by these documents (type, required, properties, additionalProperties, items, enum, const, bounds, lengths). The full manifest reference is in [ARCHITECTURE.md](ARCHITECTURE.md).

### Overlay previews

`pinball-assets overlays --config <config>` draws the mapped normalized placements back onto each rectified image: one PNG per rectified asset under `overlays/<asset-id>.png` with an outline colour per part category and a label at the first vertex, plus `metadata/overlays.json` (per overlay: asset, output, target size, placement count; summary: overlays, mapped placements, unmapped placements). Unmapped placements (no rectification transform) are counted but not drawn, stale overlay PNGs are removed on rebuild, and the source assets are never modified. Outstanding: a VPX-MCP consumer fixture and physical playfield dimension verification.

## See also

- [HOWTO-COLLECT.md](HOWTO-COLLECT.md) - ingest, discovery, opt-in live acquisition.
- [HOWTO-PUBLISH.md](HOWTO-PUBLISH.md) - offline browser, portfolio, MCP service.
- [HOWTO-UI.md](HOWTO-UI.md) - rectify and browse from the local UI.
- [ARCHITECTURE.md](ARCHITECTURE.md) - manifest schemas and module responsibilities.
