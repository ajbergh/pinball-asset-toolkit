# Codex implementation prompts

Use one phase per branch and PR. Keep the roadmap and docs synchronized. Complete tests and inspect CI before merging.

## PR 1 — Discovery and machine identity

> Read README.md, ROADMAP.md, AGENTS.md and docs/ARCHITECTURE.md. Implement Phase 1: machine and edition schemas, URL source records, discovery adapter interfaces, source provenance, deterministic candidate deduplication, and authorized public HTML image/srcset discovery. Use local HTML fixtures for tests (no live network in CI). Maintain explicit distinction between 2026 Stern AC/DC Remastered Premium and Limited Edition and earlier AC/DC tables. Add CLI discover command with a dry-run mode and explain limits. Update ROADMAP.md with evidence. Commit on a feature branch and open a PR. Do not merge before CI passes.

## PR 2 — HTTP acquisition

> Implement Phase 2 with opt-in downloads, domain-specific rate limiting, safe redirect/host checks, timeouts, retries, content validation, resumable sessions and preserved source bytes. No bypasses of access controls. Add fixture HTTP server tests and provenance/manifests. Open PR; validate CI.

**Phase 2 follow-up (transport hardening):** pin the validated DNS address for the outbound connection, fetch `robots.txt` from the validated origin, and cover the real transport with a loopback fixture server (redirect chain and final URL, robots disallow, `Crawl-delay`, `Retry-After` retry recovery, response size limit, live discovery plus acquisition plus import).

**Phase 2 follow-up (resumable downloads):** stream image fetches into per-URL `.part` files, resume with a `Range` request after an incomplete body, restart when the server ignores `Range`, keep the partial for later runs, and discard corrupted or oversized partials. Cover truncation recovery and retained partials with fixture-server tests.

**Phase 2 follow-up (approved-host filtering and acceptance):** skip candidates on hosts outside `source_policy.approved_hosts` before any request, report them via `unapproved_images` / `unapproved_hosts`, and record a real bounded acceptance run in `docs/ACCEPTANCE_RUNS.md` using a network-enabled config kept outside version control.

**Phase 2 follow-up (approved CDN hosts, Run 2):** approved `i0.wp.com` and `img.plasmic.app` for AC/DC Remastered, added origin image seeds for the two files only exposed through the CDN, excluded the unreachable CDN candidates through curation, and separated eligible `failures` from `inactive_failures` in `acquisition-report`. Run 2 acquired 57 originals. The CDN/pinside TLS rejection is an environment trust-store issue (expired `ISRG Root X2` intermediate on Windows) and was documented, not bypassed.

## PR 3 — Perceptual dedup / quality

> Implement Phase 3 with a reviewed set of benign fixture images, pHash/dHash, exposure and sharpness scoring, false-positive safeguards and deterministic highest-quality selection; retain unique viewpoints. Benchmark and document limitations. Open PR after tests.

**Phase 3 implementation note:** `quality.py` adds a 64-bit difference hash, Laplacian-variance sharpness (512 px grey normalisation), near-black/near-white clipping fractions, threshold clustering and deterministic representative selection; `analyze` (and `run`) writes `metadata/quality.json`. The labelled benchmark is generated in `tests/test_quality.py` rather than committed as images, so no third-party pixels enter Git. Perceptual hash beyond dHash, occlusion heuristics and a labelled real-photo benchmark remain open.

## PR 4 — Playfield crop / homography

> Implement Phase 4 using user-confirmable polygon corners and calibration points first, plus confidence-gated automatic contours. Export both original and perspective-normalized outputs with transforms and accuracy metrics; add synthetic tests. Open PR after tests.

**Phase 4 implementation note (manual landmarks):** `geometry.py` provides the homography solver, inverse mapping for Pillow's perspective warp, quad validation gates and the `rectify` command producing `rectified/` output plus `metadata/rectification.json`. The known-corner fixture in `tests/test_geometry.py` bounds fiducial error at 0.26 px. Automatic contour detection, confidence thresholds and real-photo accuracy measurement are still open and must not be claimed.

## PR 5 — Component identification and segmentation

> Implement Phase 5 with an edition-aware component taxonomy, source-linked masks, tight crops, optional transparency and manual QA overrides. Acceptance: per-part references plus segmentation quality scores, no invented artwork, uncertain categories marked. Prefer manual annotations over automatic classification until a labelled benchmark exists.

**Phase 5 implementation note (manual annotations):** `parts.py` plus the `parts` command export operator-outlined regions from originals or rectified images with an `outline-edge-heuristic` score and explicit `declared`/`unverified` edition applicability. Automatic component identification and a validated segmentation benchmark remain open.

## PR 6 — Coverage compositing

> Implement Phase 6 incrementally. Start with operator-declared placement and coverage bookkeeping: per-pixel provenance, a missing-region map, and no generative fill. Add feature matching, blending and photometric normalisation only once synthetic and photographed regression cases exist to measure them.

**Phase 6 implementation note (manual placement):** `composite.py` plus the `composite` command write `composite/composite.png`, `composite/provenance.png`, `composite/missing.png` and `metadata/composite.json`. Automatic alignment, blending, photometric normalisation and occlusion masks remain open.

## PR 8 — Normalized coordinates and versioned manifests

> Export `asset-manifest.v1.json` and `playfield-map.v1.json` with committed JSON Schemas. Keep physical playfield dimensions explicitly unverified until they are measured, record the coordinate transform registry and per-placement uncertainty, and validate every generated manifest against the schemas in CI. A VPX-MCP consumer fixture needs the vpx-mcp repository and stays a separate milestone.

**Phase 8 implementation note:** `manifests.py`, the `manifest` command and `schemas/*.v1.schema.json` implement the versioned interchange files with a dependency-free schema validator and normalized placements derived from the rectification transforms. Overlay previews and verified playfield dimensions remain open.

## PR 9 — Offline asset browser and packaging

> Ship an offline, self-contained gallery that works from the extracted ZIP: inline assets only, filters, original-vs-derived comparison, licence warnings, quality dashboard and coverage report. Fail the build on any broken or out-of-workspace link.

**Phase 9 implementation note:** `browser.py` and the `browser` command generate `browser/index.html`, thumbnails and `metadata/browser.json`, with `verify_links` enforcing workspace-relative, existing links only. Separate contact-sheet files and multi-machine views remain open.

## Local UI over the VPMU machine list

> Start the Phase 11 service with a loopback-only UI: machine dropdown from a bundled VPMU README snapshot, editable per-machine search URLs and approved hosts, network opt-in, discover/download/process actions, visible errors, a gallery of collected images and an operator-landmark rectify helper. Keep filesystem access inside the per-machine workspace.

**Implementation note:** `vpmu.py` + `data/vpmu-machines.json` (50 machines / 103 sets, refresh tool in `tools/`) and `ui.py` + the `ui` CLI command implement the above. The MCP interface itself is still open.

## Stern SPIKE 3 releases in the machine list

> Add the currently released Stern Pinball SPIKE 3 games to the UI machine list without mixing them with the VPMU (SPIKE 2) snapshot: keep the cited platform evidence in a curated data file, show confirmed and unconfirmed titles in separate dropdown groups, and never state SPIKE 3 for a title whose published material does not.

**Implementation note:** `data/stern-spike3-machines.json` lists the six released titles (newest first) with `release_date`, `game_url` and per-title evidence URLs/quotes taken from Stern Pinball press releases and Pinball News reveals. Four are `platform_status: confirmed` — Star Wars: Fall of the Empire (first SPIKE 3 cornerstone game, 2025-09), The Walking Dead Remastered (2025-11), Pokémon (2026-02), AC/DC Remastered (2026-10). Fallout (2026-09) and TRANSFORMERS: More Than Meets the Eye (2026-05) were released after SPIKE 3 launched but no published SPIKE 3 statement was found (press release, game page, Pinball News coverage; Stern's manual PDFs live on `wp.sternpinball.com`, whose TLS chain could not be verified here), so they are `unconfirmed` with a note. `machines.py` validates the file and merges it with the VPMU snapshot into one ordered list; `ui.py` exposes `platform_status`, `release_date`, `evidence` and `note`, groups the dropdown as `Stern (SPIKE 3)` / `Stern (SPIKE 3, unconfirmed)` and logs the citation when a machine is selected. Tests: `tests/test_machines.py`, `tests/test_ui.py`, `tests/test_core.py` (`info`).

## MCP service (Phase 11 remainder)

> Expose the Phase 11 local service as a read-only Model Context Protocol server on stdio: machine list, workspace status, collected assets, per-asset inspection, acquisition report, discovery candidates, versioned manifests and workspace overview. Address everything by machine id under the output root, accept no filesystem paths, return tool errors as MCP `isError` content and protocol errors as JSON-RPC codes.

**Implementation note:** `mcp.py` implements the MCP stdio transport (newline-delimited JSON-RPC 2.0, protocol `2025-06-18`, negotiating `2025-03-26`/`2024-11-05`) and the `pinball-assets mcp` CLI command. Tools: `list_machines` (optional workspace image counts), `machine_status` (image/rectified counts, stage presence, saved UI config), `list_assets`, `inspect_asset` (provenance, quality, rectification, parts, file presence), `acquisition_report` (saved approved hosts), `list_candidates` (kind/host filters, latest acquisition status), `get_manifest` (schema-validated `asset-manifest`/`playfield-map`) and `list_workspaces`. Unknown or path-like machine ids return `isError` before any path is built; unknown tools/params return `-32602`, unknown methods `-32601`, parse errors `-32700`; notifications get no response. Tests: `tests/test_mcp.py` (handshake, tool schemas, every tool, limit/kind validation, protocol errors, path-like ids, stdio round trip, CLI command). Write tools stay open.

## UI/UX upgrade (Phase 11 UI)

> Make the loopback UI pleasant and efficient for a 56-machine list and real workspaces: filter the picker, show machine provenance and suggested sources, surface existing workspaces through aliases, select gallery cards for rectification, place rectification corners by clicking the grid, and add toasts, theming, accessibility and responsive layout.

**Implementation note:** `ui.py` adds `machine_workspace(output_root, machine)` (machine id first, then `workspace_aliases` whose folder already has `metadata/assets.json`), `/api/machines` per-machine `images`/`rectified` counts and `/api/machine` `suggested_sources` (from `machines.py`, defaulting to the game page). `data/stern-spike3-machines.json` gives AC/DC Remastered `workspace_aliases: ["stern-acdc-remastered"]` and two suggested sources; `machines.py` validates ids/aliases as slugs and suggestions as HTTP(S) URLs. The page gains a machine filter with "N of 56 machines shown", machine detail badges with quoted evidence, **Add suggested source** buttons (URL + host appended, not saved), image counts in option labels and a header workspace summary, clickable/keyboard gallery cards that highlight and select the asset, a `<canvas id="grid">` rectify helper (click to place up to four numbered corners, polygon preview, textarea sync, Clear corners), toasts, `aria-live` regions, a responsive max-width layout and `prefers-color-scheme` light/dark CSS variables. Tests: `tests/test_ui.py` (page elements, payload fields, `machine_workspace`, aliased workspace round trip), `tests/test_machines.py` (alias/suggestion validation). Live check: the UI listed `ac-dc-remastered` with 57 images from `output/stern-acdc-remastered`.

## Roadmap leftovers: catalog schema, contact sheets, overlay previews

> Close the remaining open items that need no new dependency: validate the discovery catalog against a committed JSON Schema and report its coverage; export contact sheets as separate files from the browser; draw normalized placements back onto rectified assets as overlay previews.

**Implementation note:** `schemas/discovery-catalog.v1.schema.json` is validated on every `write_discovery` (`validate_catalog`, raising before writing) and `catalog_coverage` adds kinds, permissions, hosts, source pages, exclusions and candidates without sources to `acquisition-report`. `browser.py` writes `browser/contact-sheets/sheet-NN.jpg` (12 per sheet, 4 columns, labelled with id prefix and dimensions), links them from a "Contact sheets" section, records `contact_sheets` in `browser.json` and removes stale sheets; `build_browser` and `build_overlays` now create `metadata/` for empty workspaces. `overlays.py` plus the `overlays` CLI command write `overlays/<asset>.png` per rectified asset with per-category outlines and labels and `metadata/overlays.json` (overlays, mapped placements, unmapped placements). Tests: `tests/test_discovery.py` (schema pass, four rejection cases, coverage), `tests/test_curation.py` (coverage block), `tests/test_browser.py` (sheet size, link, metadata, determinism, empty workspace), `tests/test_overlays.py` (drawing, unmapped count, stale cleanup, empty workspace, CLI). Live check on the 57-image AC/DC workspace: 5 sheets, 233 links, none broken. Outstanding after this batch: VPX-MCP fixture, verified playfield dimensions, multi-machine browser views.

## Multi-machine portfolio and qualification view (Phase 12 start)

> Start Phase 12 with a reproducible view across every machine workspace: aggregate existing metadata into one qualification record per machine, flag missing stages, invalid manifests, broken browser links and unknown licences, and publish a self-contained cross-machine page whose links are verified against the output root.

**Implementation note:** `portfolio.py` plus `pinball-assets portfolio [--output-root <dir>]` scan directories with `metadata/assets.json`, resolve machine identity through ids and workspace aliases, and write `portfolio/portfolio.json` and `portfolio/index.html` (inline CSS, `prefers-color-scheme` theme, cards with representative thumbnails when a browser exists, relative links to `../<machine>/browser/index.html`, manifests and overlays). `verify_links` now takes an optional `root` so cross-workspace pages are confined to the output root. Records include assets/processed/rectified/parts counts, quality, composite coverage, manifest presence + validity + sha256, browser/overlay state, original SHA-256 integrity, `qualified` and `issues`. Tests: `tests/test_portfolio.py` (qualified synthetic machine, partial machine, unknown workspace id, link verification, deterministic rebuild, empty root, CLI). Real run on the 57-asset AC/DC workspace: 1 workspace, 57 assets, valid manifests, 57 cards / 5 sheets, 0 broken links, issues = missing rectification/parts/composite plus 57 unknown-licence assets. Outstanding: real-photo runs for the other Phase 12 machines, cross-platform matrix, profiling, security audit, release packaging.

## Automatic playfield boundary proposals (Phase 4 remainder, OpenCV)

> Decide the computer-vision dependency and implement automatic playfield corner proposals with an explicit confidence gate: detect a quadrilateral per image from edges/contours, record proposals and confidence in workspace metadata, let `rectify` opt into auto mode, and leave uncertain images unrectified. Never claim accuracy on real photographs without measurements.

**Dependency decision:** `opencv-python-headless` (with `numpy`) over numpy alone — Canny/contours/`approxPolyDP`/`fitLine` are needed now and ORB/SIFT + RANSAC homography for Phases 5-6; headless abi3 wheel installs on Python 3.14, no GUI/Qt, Apache-2.0 + BSD licences; cost is ~157 MB installed and exe growth 17 MB → 74 MB (PyInstaller bundles it fine).

**Implementation note:** `detect.py` (1024 px working side, bilateral + median-Canny edge map, contour quads via `approxPolyDP`, scoring by edge support/area fraction/side ratio, corner refinement via contour line fits, clockwise ordering from top-left-most, confidence in [0,1]); `detect` CLI command writes `metadata/detection.json` (`detected`/`uncertain` per asset, `--threshold`, `--asset`); `geometry.rectify` supports `auto: true` + `confidence_threshold` (default 0.6) with `mode`, `landmarks_source`, `confidence`, `detection_method` recorded and below-threshold assets refused; manual mode unchanged (`mode: "manual"`, `landmarks_source: "operator"`). MCP `machine_status` now reports the `detection` stage. Tests: `tests/test_detect.py` (detection accuracy on synthetic tilted/scaled scenes, uncertain images, auto rectify accept/refuse, spec validation, workspace metadata determinism, CLI detect + auto rectify); existing geometry/manifests/browser/UI tests still pass with the extra fields. Frozen exe verified with `ingest`/`detect`/`rectify` on a synthetic scene. Outstanding: accuracy on real photographs, calibrated confidence model.

## Multi-photo alignment proposals (Phase 6 increment, OpenCV)

> Use the OpenCV dependency for automatic multi-photo feature matching: estimate a homography from every asset onto a reference frame with ORB + RANSAC, record matches/inliers/ratio/matrix/reprojection error and confidence in workspace metadata, write aligned RGBA copies with transparent uncovered pixels, refuse unrelated images, and keep everything deterministic.

**Implementation note:** `align.py` + `pinball-assets align --config <cfg> [--reference <asset-id>]`: ORB (2000 features), BFMatcher Hamming knn + Lowe ratio 0.75, `findHomography` RANSAC 3 px with a fixed RNG seed, thresholds min 12 matches / 15 inliers / 0.35 inlier ratio, confidence heuristic; reference defaults to the sharpest quality representative else lowest SHA-256; pairs record `status` (`aligned`/`refused`/`skipped`), `matches`, `inliers`, `inlier_ratio`, `confidence`, `matrix`, `reprojection_error_px`, `reason`, `output`; aligned PNGs are RGBA with alpha 0 outside the warped image, stale outputs removed, originals re-verified by SHA-256, `metadata/alignment.json` written deterministically. MCP `machine_status` reports the `alignment` stage. Tests: `tests/test_align.py` (known-homography recovery within 0.87 px, unrelated refusal, determinism/reference validation, empty workspace, CLI). Outstanding: overlap blending, photometric normalisation, occlusion masks, composite auto-placement and real-photo regressions.

## Composite occlusion masks, photometric normalisation and auto-placement (Phase 6 increment)

> Complete the remaining Phase 6 compositing items without any synthesis: occlusion polygons whose pixels are never placed or counted as covered, a deterministic photometric overlap-match (per-channel gain/offset) recorded in metadata, artifact fill only from other real overlapping photos with provenance, and automatic layer placement from the alignment transforms with operator-declared occlusions.

**Implementation note:** `composite.py` (manifest schema v2): layers accept `exclude` (one occlusion polygon or a list), `normalize: "overlap-match"` (per-channel mean/std match against the already-covered overlap, minimum 64 overlap pixels, gain clamped to [0.2, 5.0], recorded per layer as `mode`/`pixels`/`gain`/`offset`) and sources `processed` (`processed/<asset>.png` from the manifest) and `aligned` (`aligned/<asset>.png`, alpha channel as inclusion mask); `auto_align: true` builds layers from `metadata/alignment.json` (reference first, then every `aligned` pair) with optional `occlusions` (asset id to canvas-coordinate polygons) and `normalize`, refuses combination with explicit `layers`, defaults the canvas to the reference frame and records the `auto_align` block; summary adds `normalized_layers`, `excluded_pixels`, `excluded_filled_pixels`, `excluded_unfilled_pixels`; excluded pixels stay transparent unless a later real layer fills them. Wrong types raise `TypeError`, invalid values `ValueError`. Tests: `tests/test_composite.py` (occlusion exclusion and multi-polygon counts, later-layer fill with provenance, gain/offset fit 0.4/80 on striped tiles, normalization overlap requirement and mode validation, invalid polygons, missing processed/aligned sources, auto-align placement/fill/validation, aligned/processed sources, CLI auto-align, byte-identical repeat runs). Outstanding: overlap blending (cross-fade), photographed regression cases and measured real-photo accuracy.

## Later phases
## Later phases

Use ROADMAP.md phases 5–12 to derive narrowly scoped implementation PRs. Preserve original media, provenance, rights labeling, and measurement confidence. Never claim to have collected or reconstructed assets without a real execution report.
