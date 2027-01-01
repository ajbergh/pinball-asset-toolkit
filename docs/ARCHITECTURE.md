# Architecture

The initial system is a small local pipeline:

```text
machine YAML -> local input directory -> SHA-256 inventory
            -> immutable originals -> optional manual crop -> processed PNG
            -> metadata CSV / JSON -> master ZIP
```

The design separates reusable code from machine identity. Machine configurations live in `configs/machines/`. Each asset has a source-path list, cryptographic hash, edition verification state and license verification state. A future adapter may add URLs, date, rights and extraction evidence to the manifest.

The first implementation deliberately does not pretend to detect boundaries, identify hardware, or fetch online images. For the next phase split code into discovery providers, acquisition services, image processing, catalog, and CLI, maintaining backwards-compatible manifest migrations.

## Interface contract (v0)

`metadata/assets.json`: array of unique byte-identical originals. Keys: `id`, `sha256`, `original` (relative path), `source_paths`, `width`, `height`, `acquired_at`, `edition` (unverified by default), `license` (unknown by default), `processed` and optional `crop`.

**Do not assume this exploratory v0 schema is the final VPX-MCP interchange format.** Phase 8 introduces versioned JSON schemas for that purpose.

## Quality manifest (v1)

`metadata/quality.json` is written by `analyze` (and `run`). Keys: `schema_version` (1), `machine.id`,
`threshold`, `content_correlation_threshold`, `dhash_content_rejections`, `dhash_rejected_pairs`,
`summary` (`assets`, `clusters`, `near_duplicate_assets`, `representatives`), `clusters` and
`assets` sorted by `sha256`. Cluster keys: `cluster`, `representative`, `members`, `width`,
`height`, `merge_reason`, `min_content_correlation` and `evidence` (one item per member with
`id`, `sha256`, `role`, `dhash_distance`, `content_correlation` and `merge_reason`). Asset keys:
`id`, `sha256`, `width`, `height`, `dhash`, `sharpness`, `dark_clip_fraction`,
`bright_clip_fraction`, `cluster`, `duplicate_count`, `representative`, `merge_reason`,
`dhash_distance` and `content_correlation`. Measurements are heuristics; they are recorded
rather than interpreted so later thresholds can be re-applied without re-reading pixels.
Every near-duplicate merge is verified by content-thumbnail correlation (>= 0.985) after
compositing transparency over white and trimming a uniform background border; a dHash match
within Hamming distance 6 is kept only if the correlation also passes, otherwise the pair is
split and listed in `dhash_rejected_pairs`. Members merged only by content (dHash distance > 6
but correlation >= 0.985) get `merge_reason: content-correlation`, and dHash+content matches get
`difference-hash+content-correlation`. Representatives rank by pixel count, then sharpness,
clipping and SHA-256.

## Rectification manifest (v1)

`metadata/rectification.json` is written by `rectify`. Keys: `schema_version` (1), `machine.id`,
`mode` (`manual` or `auto`), `landmarks` (the shared operator quad, or null in auto mode),
`target_size`, `summary` (`assets`, `rectified`, `skipped`, `refused`) and `assets` sorted by
`sha256` with `id`, `sha256` and `status`; rectified assets add `output`, `landmarks`,
`target_size`, the 3x3 source-to-target `matrix`, `reprojection_error_px` and `landmarks_source`
(`operator` or `auto`), auto mode adds `confidence` and `detection_method`, `confidence_threshold`
is recorded at the top level, and refused or skipped assets add `reason` (auto refusals also carry
`landmarks_source` and `confidence`). Rectified pixels live in `rectified/`, separate from
`originals/` (untouched input) and `processed/` (cropped working PNGs).

## Automatic boundary proposals (v1)

`detect.py` (OpenCV headless + numpy) proposes a playfield quadrilateral: resize to a 1024 px
working side, bilateral filter + median-threshold Canny + dilate/close, `findContours`, convex
4-point `approxPolyDP`, scoring by edge support (sampled perimeter within 2.5 px of an edge pixel),
area fraction and side ratio, then corner refinement by `fitLine` on the supporting contour points.
Corners are returned clockwise from the top-left-most in original pixel coordinates with a
confidence in [0, 1] plus method, candidate count, area fraction, aspect ratio and edge support.
`metadata/detection.json` (`detect` command) records per-asset `detected`/`uncertain` proposals
with the threshold used; `rectify` with `auto: true` uses proposals at or above
`confidence_threshold` and refuses the rest. The confidence is a heuristic score, not a calibrated
probability.

## Alignment manifest (v1)

`metadata/alignment.json` is written by `align`. Keys: `schema_version` (1), `machine.id`,
`reference` (`asset`, `width`, `height`; null when the workspace has no assets), `parameters`
(`orb_features`, `ratio_test`, `ransac_threshold_px`, `min_matches`, `min_inliers`,
`min_inlier_ratio`, `rng_seed`), `summary` (`assets`, `aligned`, `refused`, `skipped`) and `pairs`
sorted by `sha256` with `id`, `sha256`, `status`, `matches`, `inliers`, `inlier_ratio`,
`confidence`, `matrix` (3x3, target-to-reference, or null), `reprojection_error_px` (worst inlier,
or null), `reason` and `output`. Aligned assets are warped into the reference frame as RGBA PNGs
under `aligned/<asset-id>.png` with alpha 0 wherever no source pixel maps; no blending, filling or
synthesis is performed. The reference is the sharpest quality representative when available,
otherwise the lowest-SHA-256 asset; RANSAC runs with a fixed seed so repeated runs are identical.

## Component parts manifest (v1)

`metadata/parts.json` is written by `parts`. Keys: `schema_version` (1), `machine.id`, `taxonomy`
(`key`, `label`, and the configured `editions` or null), `summary` (`regions`, `exported`,
`rejected`, `unverified`, `transparent`) and `regions` in config order with `asset`, `category`,
`label`, `edition`, `applicability` (`declared` or `unverified`), `review`, `source` (`original` or
`rectified`), `transparent`, `polygon`, `bounding_box`, `quality` (`kind`, `score`), `status`
(`exported` or `rejected`) and `output`. Crops live under `parts/<asset-id>/` and are always derived
from an ingested or rectified asset - never synthesised.

## Composite manifest (v2)

`metadata/composite.json` is written by `composite`. Keys: `schema_version` (2), `machine.id`,
`canvas` (`[width, height]`), `auto_align` (null, or `reference`, `width`, `height`,
`aligned_layers`, `ignored_pairs` when layers were generated from `metadata/alignment.json`),
`summary` (`layers`, `covered_pixels`, `missing_pixels`, `coverage_fraction`, `overlap_pixels`,
`clipped_layers`, `normalized_layers`, `excluded_pixels`, `excluded_filled_pixels`,
`excluded_unfilled_pixels`), `missing_bbox` (or null), `layers` in declaration order (`index`,
`asset`, `source`, `offset`, `crop`, `masked`, `excluded`, `excluded_pixels`,
`excluded_filled_pixels`, `normalization`, `placed_pixels`, `overlapped_pixels`, `clipped`) and
`outputs` (`composite`, `provenance`, `missing`). Layer `source` is `original`, `rectified`,
`processed` or `aligned` (`aligned/<asset-id>.png`, alpha channel as inclusion mask). `exclude`
occlusion polygons are removed from placement and coverage and may only be filled by a later real
layer; `normalization` is null or `{mode: "overlap-match", pixels, gain, offset}` (per-channel
gain/offset fitted to the already-covered overlap, gain clamped to [0.2, 5.0], at least 64 overlap
pixels). Layers are placed by declared offsets or generated from the alignment transforms; the
earlier layer wins an overlap, uncovered pixels stay transparent, and no pixel is ever synthesised.

## Interchange manifests and schemas (v1)

`metadata/asset-manifest.v1.json` and `metadata/playfield-map.v1.json` are written by `manifest`
and validated against `schemas/asset-manifest.v1.schema.json` and
`schemas/playfield-map.v1.schema.json`. Both carry `schema_version`, `kind`, `generator` and a
`machine` subset. The playfield map declares normalized space (`[0, 1]`, top-left origin),
`dimensions_verified` (always `false` until dimensions are measured), a transform registry per
rectified asset and normalized placements with `uncertainty`. Validation uses the dependency-free
subset validator in `manifests.py`; the schemas remain the documented contract for external
consumers such as VPX-MCP.

The discovery catalog (`metadata/discovery.json`) is validated on write against
`schemas/discovery-catalog.v1.schema.json` (schema_version const 1, machine id, candidates with
`url`/`kind`/optional `permission`/`excluded`/`sources`, source provenance fields `page_url`,
`edition`, `evidence`, `priority`, `observed_at` and optional `requested_page_url`).
`catalog_coverage` summarises candidates, kinds, permissions, hosts, source pages, exclusions and
candidates without sources, and `acquisition-report` includes it.

`pinball-assets overlays` renders `overlays/<asset-id>.png` for each rectified asset: the
rectified image with the mapped normalized placements outlined per part category and labelled,
plus `metadata/overlays.json` (`overlays`, `summary`: overlays/mapped/unmapped). Unmapped
placements are counted only; source assets are never modified and stale overlay PNGs are removed.

## Offline browser output (v1)

`browser/index.html` is self-contained: inline CSS and JS, no external URLs, thumbnails in
`browser/thumbs/` and links to workspace files relative to the page. Contact sheets are separate
files under `browser/contact-sheets/sheet-NN.jpg` (12 labelled thumbnails per sheet, 4 columns),
linked from the page. `metadata/browser.json` records `schema_version`, `machine.id`, `page`,
`cards`, `contact_sheets` and the link check result (`checked`, `broken`, `external`). The build
fails when any `src`/`href` escapes the workspace, is missing or is external, so the page stays
valid after the ZIP is extracted elsewhere.

## Portfolio output (v1)

`pinball-assets portfolio [--output-root <dir>]` scans directories under the output root that hold
`metadata/assets.json` and writes `portfolio/portfolio.json` plus a self-contained
`portfolio/index.html` (inline CSS, relative links only). Each machine record carries its identity
(id, known flag, title, manufacturer, platform; workspace aliases resolved), asset/processed/
rectified/part counts, quality clusters/representatives, composite coverage, manifest presence,
schema validity and SHA-256, browser cards/contact sheets/broken links, overlay count, original
SHA-256 integrity, representative thumbnail path, `qualified` and an `issues` list. Links on the
page are verified against the output root (`verify_links(..., root=...)`), the JSON is written only
after link verification succeeds, and the record aggregates existing metadata only. A workspace
named `portfolio` that has `metadata/assets.json` is rejected to avoid clobbering.

## Final set output (v1)

`pinball-assets finalize` (module `finalize.py`) refreshes `process`/`analyze`, then writes
`final/<edition-slug>/<source>-<label>.png` containing one processed PNG per verified cluster
representative and `final/manifest.json` (schema_version 1, machine, selection, summary with
originals/clusters/final_images/collapsed_duplicates/by_edition/by_source/
content_correlation_threshold/dhash_content_rejections, source_pages, and per-asset original
SHA-256, PNG SHA-256, file path, dimensions, source URL/page/evidence, licence, merge reason,
dHash distance, correlation, duplicate count and collapsed members). Per-edition contact
sheets are written beside the manifest. The archive
`output/<workspace>-final.zip` (override with `--archive`) contains only the final `.png`
files at edition-relative paths, sorted with fixed timestamps; it excludes `downloads/`,
`originals/`, `processed/`, metadata and contact sheets. Before any cleanup the archive is
verified: `ZipFile.testzip()` must be clean, the entry list must match the manifest and every
ZIP entry's SHA-256 must match `png_sha256` (and every final PNG on disk must match too);
verification failure raises before deletion. `--clean-work` removes only regenerable working
trees (`downloads`, `processed`, `pages`, `browser`, `rectified`, `aligned`, `parts`,
`composite`, `overlays`), keeping `originals/`, `final/`, `metadata/` and unrelated files.
`--discard-originals` is a separate opt-in flag that additionally removes `originals/` after
the same verification; the two flags are independent.

## Local UI service (v1)

`pinball-assets ui` runs a loopback-only `ThreadingHTTPServer` (`127.0.0.1`; other bind hosts are
refused) serving one self-contained page. Endpoints: `GET /`, `GET /api/machines` (bundled VPMU
snapshot merged with the curated Stern SPIKE 3 list, with `platform_status`, `release_date` and
SPIKE 3 provenance counts), `GET /api/machine?machine=<id>`, `POST /api/machine` (validate and save search URLs,
approved hosts, network opt-in and optional year), `POST /api/run` (`discover`, `download`,
`process`), `POST /api/rectify` (operator corners for one asset), `GET /api/image` and
`GET /api/grid` (workspace-confined image bytes and a labelled coordinate grid). Per-machine
working state lives in `cache/ui/<machine-id>.yaml`; workspaces are `output/<machine-id>` or an
aliased folder (`machine_workspace` prefers a `workspace_aliases` folder that already holds
`metadata/assets.json`). `/api/machines` also returns per-machine `images`/`rectified` counts and
`/api/machine` returns `suggested_sources`. The page filters the picker client-side, shows machine
detail badges with quoted evidence, selects gallery cards for rectification, places corners by
clicking the canvas grid (synced with the textarea) and uses toasts, `aria-live` regions and a
`prefers-color-scheme` light/dark theme. Errors are returned as `{"error": "..."}` with
400/404/500 and shown in the page status panel.

## Local MCP service (v1)

`pinball-assets mcp` serves newline-delimited JSON-RPC 2.0 on stdio (MCP protocol
`2025-06-18`, negotiating `2025-03-26`/`2024-11-05` when a client asks). It implements
`initialize`, `ping`, `tools/list` and `tools/call` with read-only tools: `list_machines`,
`machine_status`, `list_assets`, `inspect_asset`, `acquisition_report`, `list_candidates`,
`get_manifest` and `list_workspaces`. Every tool takes a machine id from the bundled machine
list (VPMU snapshot plus curated Stern SPIKE 3 releases) and resolves it under the output root;
no tool accepts a filesystem path, so workspace containment holds by construction. Tool
failures return MCP `isError: true` content with the reason; protocol failures return JSON-RPC
errors (`-32700`/`-32600`/`-32601`/`-32602`). Notifications receive no response. The service is
read-only; writes remain in the CLI and the loopback UI.

## Security / legal

Workspace paths must be relative and not traverse parent directories. Source material is copied; it is never modified in place. Outputs are under a Git-ignored location. Third-party licenses must be investigated before distribution. ZIP packaging does not confer distribution rights.

Outbound acquisition is opt-in per machine configuration. The HTTP client in `src/pinball_assets/http.py` allows only approved HTTPS hosts, rejects any hostname that resolves to a non-global address, and pins the validated address for the outbound socket so a second DNS answer cannot retarget the connection. Redirects, robots rules and size/retry limits are enforced hop by hop, and tests use a loopback fixture server rather than live sites.
