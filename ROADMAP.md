# Engineering Roadmap — Pinball Asset Toolkit

**Version:** 0.1 (2026-12-25)  
**Reference machine:** Stern AC/DC Remastered (Premium / Limited Edition)  
**Primary integration:** [vpx-mcp](https://github.com/ajbergh/vpx-mcp)  
**Guiding principle:** Build a useful local workflow first; add responsible internet discovery and advanced reconstruction incrementally.

## Definition of done

The toolkit should acquire *authorized/publicly accessible* pinball research images with provenance, preserve originals, detect duplicates, isolate playfields and parts, derive trustworthy coordinate maps, and export portable, versioned machine-readable asset packs for VPX-MCP. Each phase requires tests, documentation, and a real machine acceptance run. Do not claim detection/reconstruction accuracy without benchmark evidence.

## Current baseline — Phase 0 (scaffold)

- [x] Python src-layout package, installable CLI, basic configuration and machine ID.
- [x] Local workspace creation, immutable original-image copies, SHA-256 duplicate detection.
- [x] Deterministic inventory manifests and PNG processing with optional explicit rectangular crop.
- [x] ZIP export, unit/integration tests, CI workflow, licensing guardrails and agent instructions.
- [x] Real-image acceptance runs on Windows/Python 3.14 (see `docs/ACCEPTANCE_RUNS.md`): Run 1 fetched 5 approved-host images; Run 2 approved the two CDNs the seeds reference and acquired 57 originals with hashes, quality metrics, manifests, an offline browser and a package. Coverage is still partial: 194 Jetpack-CDN candidates are excluded because Python's OpenSSL rejects their chain here (a stale expired `ISRG Root X2` intermediate sits in the Windows CA store), `pinside.com` answers 403 to non-browser clients, and playfield coverage has not been measured.
- [ ] Research and source discovery engine (not in scaffold).
- [ ] Automatic playfield detection and advanced segmentation (not in scaffold).

## Phase 1 — Machine identity and source research (P0)

Implement manufacturer + machine + edition schemas, name aliases, verifiable variant traits, discovery-provider interfaces, URL de-duplication, source priority and manual candidate curation. Include Stern retailer/product photo paths, responsive `srcset` and public PDF link discovery where permitted. **Acceptance:** deterministic discovery record for AC/DC Remastered; each candidate has traceable source URL, edition evidence, timestamp and acquisition permissions status. No scraping bypasses.

**Implementation checkpoint:** Offline curated seeds, HTML image/srcset/PDF extraction, URL deduplication, edition labels and provenance are implemented on the Phase 1 branch. Provider interfaces, machine identity validation and incremental catalog accumulation are added. Live discovery ran against the curated seeds on 2026-12-25 (259 candidates, `docs/ACCEPTANCE_RUNS.md`); a published JSON schema for the catalog and coverage validation remain outstanding.

## Phase 2 — Responsible download and provenance (P0)

Add opt-in HTTP fetching with per-domain rate limiting, robots/terms-aware adapters, retry/backoff, request limits, caching, resumable downloads when supported, content-type validation, license/status metadata and source attribution. Never bypass authentication, paywalls or technical controls. **Acceptance:** fixture-server integration tests; duplicate source records retained; unchanged source-byte checksums.

**Phase 2 checkpoint:** opt-in HTTPS transport, robots checks, bounded responses, live seed HTML discovery, image validation and SHA-256 acquisition records, and local import implemented. Bounded transient retries, verified URL cache reuse, responsive width ranking and primary manifest URL provenance added. Manual curation, acquisition summary and progressive download batches added. Validated approved-host redirects and final URL provenance added. Resolved host addresses are now pinned for the outbound connection (DNS rebinding protection between validation and connect), robots.txt is fetched over the validated origin, and a loopback fixture-server suite exercises real HTTP transport (redirects, robots disallow, `Crawl-delay`, `Retry-After` recovery, size limit, discovery plus acquisition plus import). Image fetches stream to per-URL `.part` files and resume with `Range` after an incomplete body, restarting when a server ignores `Range`; fixture tests cover truncation recovery, retained partials, and oversized-partial discard. Official Stern edition pages and distributor seed verified through public search. Candidates on hosts outside `source_policy.approved_hosts` are now skipped before any request, so they neither consume the attempt budget nor produce failure records, and `acquisition-report` lists them with `unapproved_images` / `unapproved_hosts`. Host approval was extended to `i0.wp.com` and `img.plasmic.app`, two origin image seeds were added for files only exposed through the CDN, and `acquisition-report` now separates `failures` (eligible candidates) from `inactive_failures` (records whose candidate was excluded). Run 2 (`docs/ACCEPTANCE_RUNS.md`) acquired 57 originals. Outstanding: the `i0.wp.com`/`pinside.com` TLS chain rejection is an environment trust-store problem (not bypassed), pinside returns 403 to non-browser clients, and playfield coverage is still unmeasured.

## Phase 3 — Image QA and perceptual deduplication (P0)

EXIF normalization, perceptual hash/dHash, visual near-duplicate clustering, sharpness and blur scoring, resolution and occlusion heuristics, source selection preserving multiple angles. **Acceptance:** benchmark gallery with labels; demonstrably retained unique angles and selected higher-resolution duplicates.

**Phase 3 checkpoint:** `pinball-assets analyze` writes `metadata/quality.json` with a 64-bit difference hash, Laplacian-variance sharpness measured on a 512 px grey image, near-black/near-white clipping fractions, near-duplicate clustering at Hamming distance <= 6 and one representative per cluster ranked by sharpness, then pixel count, then clipping. EXIF normalisation was already applied by `process`. Benchmark: the labelled synthetic gallery in `tests/test_quality.py` (full-size capture, half-size resize, Gaussian blur and JPEG recompression of one view plus two distinct views) yields three clusters, selects the full-size capture as representative and keeps both distinct views separate; measured hash distances are 0 for the duplicate captures and 31-33 between distinct views. Outstanding: no labelled real-photo benchmark, thresholds are unvalidated defaults for photographs, and occlusion heuristics are not implemented (clipping fractions are exposure metrics only).

## Phase 4 — Playfield boundary detection / perspective (P0)

Manual polygon/landmark overrides first, followed by CV contour and homography tools with confidence thresholds. Export cropped, rectified and unmodified images separately. **Acceptance:** known-corner fixture produces bounded geometric error; uncertain images stay unrectified; transformation matrices and landmarks recorded.

**Phase 4 checkpoint (manual landmarks only):** `geometry.py` solves the 3x3 homography for four operator-supplied corners (pure Python Gaussian elimination, no new dependencies), inverts it for Pillow's perspective warp, and `rectify` exports `rectified/<asset-id>.png` separately from `originals/` and `processed/`. `metadata/rectification.json` records the landmarks, the operator-supplied target size, the 3x3 matrix, the reprojection residual and a per-asset `rectified` / `refused` / `skipped` status. Degenerate input is refused: duplicate, collinear, out-of-bounds, self-intersecting or tiny (<5% of image area) quads; assets not selected or refused stay unrectified. Known-corner fixture (`tests/test_geometry.py`): four interior fiducials measured after warping show a worst-case error of 0.26 px with a reprojection residual of 1.2e-13 px. Outstanding: automatic contour/corner detection, a confidence model, and accuracy measurement on real photographs; the target size is an operator choice, not a validated playfield dimension.

## Phase 5 — Component identification and segmentation (P1)

Edition-aware taxonomy (ramps, plastics, inserts, flippers, cannon, bell, train, TNT assembly, wiring), source-linked masks, tight crops, optional transparency, manual QA overrides. **Acceptance:** per-part references and segmentation quality scores; no invented artwork; uncertain categories explicitly marked.

**Phase 5 checkpoint (manual annotations only):** `parts.py` defines the taxonomy (`ramp`, `plastic`, `insert`, `flipper`, `cannon`, `bell`, `train`, `tnt`, `wiring`, `playfield`, `backglass`, `cabinet`, `other`) and exports operator-outlined regions via `pinball-assets parts`: tight crops under `parts/<asset-id>/`, optional RGBA cut-outs with the polygon as alpha mask, and `metadata/parts.json` recording asset, category, label, edition, applicability, review, source (`original` or `rectified`), polygon, bounding box, output path and a `outline-edge-heuristic` score. Unknown categories, unknown editions, unknown assets and degenerate/out-of-bounds polygons are refused. Edition applicability is only `declared` when the configured taxonomy lists the region edition; everything else is `unverified`. Regions with `review: rejected` are recorded but not exported (manual QA override). Fixture evidence: outline score 0.96 when aligned to a drawn feature and 0.0 when the polygon sits on flat colour; a mislabelled region is therefore visibly low-scoring rather than silently trusted. No artwork is synthesised - every crop comes from an ingested or rectified asset. Outstanding: automatic component identification/segmentation, a validated segmentation quality benchmark and real-photo annotation trials.

## Phase 6 — Alignment, compositing and coverage maps (P1)

Multi-photo feature matching, artifact suppression, overlap blending, photometric normalization, occlusion masks, missing-region map. **Acceptance:** synthetic and photographed regression cases; every pixel of composite traceable to actual photos; no generative fill.

**Phase 6 checkpoint (manual placement only):** `composite.py` places operator-declared layers on an operator-chosen canvas with optional crop and polygon mask, writing `composite/composite.png` (RGBA, uncovered pixels transparent), `composite/provenance.png` (layer index per pixel), `composite/missing.png` and `metadata/composite.json` (placed/overlapping/clipped per layer, covered and missing pixel counts, coverage fraction, missing bbox). Overlaps are counted rather than blended and the earlier layer wins; uncovered pixels are never filled, so every composite pixel maps to an actual ingested or rectified asset through the provenance index. Synthetic regression evidence (`tests/test_composite.py`): two tiles at offsets 0 and 100 on a 200x100 canvas give coverage 1.0 with provenance 1 on the left and 2 on the right; placing the second tile at 120 leaves a 20-pixel-wide gap recorded as `missing_bbox [100, 0, 120, 100]` with alpha 0 there; a fully overlapping layer reports 10,000 overlapping pixels and contributes 0 placed pixels. Outstanding: automatic multi-photo feature matching/alignment, overlap blending, photometric normalisation, occlusion masks and photographed regression cases.

## Phase 7 — Video and document research (P1)

Permitted video frame sampling with timestamp and blur/duplicate ranking; manufacturer manuals, parts lists, service diagrams and ruleset references with licensing provenance. **Acceptance:** deterministic extraction from local test video and PDF fixtures; no redistributed restricted material.

## Phase 8 — Geometry, normalized coordinates and VPX references (P1)

Validated playfield dimensions (never assumed), coordinate transform registry, ramp/insert/component placement and uncertainty, overlay previews; export `asset-manifest.v1.json`, `playfield-map.v1.json` and a formal JSON Schema. **Acceptance:** schema validation plus VPX-MCP consumer fixture; coordinates reproducibly derived from source landmarks.

**Phase 8 checkpoint (manifests and coordinates, no verified dimensions):** `manifests.py` plus the `manifest` command write `metadata/asset-manifest.v1.json` and `metadata/playfield-map.v1.json`, both validated by a dependency-free JSON Schema subset validator against the committed `schemas/asset-manifest.v1.schema.json` and `schemas/playfield-map.v1.schema.json` (draft 2020-12 documents). The playfield map records a transform registry per rectified asset (`source_to_rectified`, `rectified_to_normalized` scaling by the operator target size, composed `source_to_normalized`, landmarks and reprojection residual) and normalized placements for exported part regions routed through the transform matching each region's `source`. `dimensions_verified` is always `false` with the note that dimensions are not measured; regions without a transform are emitted with `normalized_polygon: null` and an `unmapped_reason`; absolute local paths are excluded from the asset manifest. Fixture evidence (`tests/test_manifests.py`): the rectified landmark provably maps to `(0, 0)` in normalized space, an original-space region is routed through the composed matrix and matches an independent `multiply`+`project` computation, and mutated manifests fail validation (missing property, wrong version const, unexpected property, invalid enum). Outstanding: physical playfield dimension verification, overlay previews, and a VPX-MCP consumer fixture.

## Phase 9 — Asset browser and packaging (P1)

Offline searchable gallery, contact sheets, machine/edition/source filters, original-vs-derived comparison, copyright flags, asset quality dashboards and coverage reports. **Acceptance:** offline browser from extracted ZIP; broken-link-free manifest and asset references.

**Phase 9 checkpoint:** `browser.py` plus the `browser` command write a self-contained `browser/index.html` (inline CSS/JS, no external URLs), per-asset thumbnails in `browser/thumbs/` and `metadata/browser.json`. Cards compare processed and original thumbnails, link original/processed/rectified/part files, and list dimensions, edition, licence, source hosts, sharpness, clipping and cluster membership; controls filter by free text, edition, source host and representatives-only; the dashboard reports asset/cluster/representative counts, sharpness range and composite coverage, missing and overlap pixels. Licence-unknown assets show an explicit "redistribution not approved" warning. `verify_links` checks every `src`/`href` for workspace containment and existence and fails the build on any broken or external reference. Fixture evidence (`tests/test_browser.py`): the page has no `http`/`https` references, 0 broken links, and re-verification from an extracted ZIP package passes with the same counts; deleting a processed file or pointing at a path outside the workspace is detected as broken; the real 5-image workspace produced 5 cards and 20 verified links with none broken. Outstanding: contact sheets as separate export files, and per-machine/edition multi-machine browser views (Phase 12).

## Phase 10 — VPX-MCP interoperability and resource-table support (P1)

Versioned exchange contract; asset packs importable by vpx-mcp; a guided mapping workflow for VPW example table, nFozzy, Fleep and permitted manufacturer-compatible assets. Keep code repositories independent. **Acceptance:** end-to-end dry run with current vpx-mcp API; no unsafe writes to real VPX tables without explicit opt-in.

## Phase 11 — Local service / MCP interface (P2)

Expose read-only research, search, manifests, status and image inspection; introduce explicit, sandboxed write operations later. **Acceptance:** integration tests; bounded filesystem roots; predictable operations and error semantics.

**Phase 11 checkpoint (local web UI and read-only MCP service):** `pinball-assets ui --port 8000` serves a loopback-only UI over the bundled VPMU machine snapshot (50 machines, 103 ROM sets parsed from the VPMU README with source SHA-256 and date; `tools/update_vpmu_machines.py` refreshes it). The page shows a machine dropdown grouped by manufacturer, editable per-machine search URLs and approved hosts, a network opt-in flag, Save/Discover/Download/Process actions, a status panel that surfaces every error, a gallery of the collected images (dimensions, host, sharpness, badges including licence unknown) and an operator-landmark rectify helper with a labelled coordinate grid. State is per machine in `cache/ui/<machine-id>.yaml`, workspaces are `output/<machine-id>`, live requests still go through the approved-host/robots client, and image requests are confined to the workspace with traversal rejected. Test evidence (`tests/test_ui.py`, `tests/test_vpmu.py`): state round-trip and validation, opt-in gating, discover/download/process jobs with a stub client, failure reporting, rectify accept/refuse, grid overlay and path-safety checks, and a loopback HTTP round-trip. Outstanding: write tools and richer search/inspection endpoints. `scripts/build-exe.ps1` packages the CLI and UI into a single-file Windows executable (`dist\pinball-assets.exe`, PyInstaller, `schemas/` and `data/` bundled; `paths.py` resolves resources and writable roots when frozen, and `pinball-assets info` reports them) and `scripts/start-ui.ps1` serves the UI on port 8000 from either the virtual environment or the built executable. The machine list also carries the released Stern SPIKE 3 machines via the curated, cited `data/stern-spike3-machines.json`: four titles are confirmed by Stern Pinball press releases that name SPIKE 3 (Star Wars: Fall of the Empire, The Walking Dead Remastered, Pokémon, AC/DC Remastered) and two released after SPIKE 3 launched are shown in a separate `Stern (SPIKE 3, unconfirmed)` group (Fallout, TRANSFORMERS: More Than Meets the Eye) because no published SPIKE 3 statement was found for them. `machines.py` validates the citations (HTTP(S) evidence naming SPIKE 3, notes for unconfirmed entries, newest-first order, unique ids across both sources) and `tests/test_machines.py` plus `tests/test_ui.py` cover the merge and the new API fields. The read-only MCP service is implemented in `mcp.py` (`pinball-assets mcp`, stdio JSON-RPC 2.0): `initialize`/`ping`/`tools/list`/`tools/call` with eight machine-id-addressed tools (`list_machines`, `machine_status`, `list_assets`, `inspect_asset`, `acquisition_report`, `list_candidates`, `get_manifest`, `list_workspaces`); no tool accepts a path, unknown and path-like machine ids are rejected, tool failures return `isError` content and protocol failures use JSON-RPC error codes. `tests/test_mcp.py` covers the handshake, tool list, every tool, error semantics, path-like machine ids, the stdio round trip and the CLI command.

## Phase 12 — Multi-machine qualification and release (P2)

Qualify AC/DC Remastered, Medieval Madness, Attack from Mars, Godzilla and another modern Stern machine. Windows/macOS/Linux test matrix, performance profiling, security audit, documentation, licensing review and package release. **Acceptance:** repeatable machine-specific packs and reproducible manifests across platforms.

## Autonomous engineering cadence

1. Work in one narrowly scoped feature branch per phase; maintain `docs/CODEX_PROMPTS.md` with concrete tasks.
2. Implement code and fixtures, add negative tests, run `ruff check .` and `pytest -q`.
3. Document behavior honestly; update this checklist and a progress report in the relevant PR.
4. Open a PR with test evidence; merge only after checks pass and changes are reviewed or explicitly authorized.
5. Never commit fetched third-party imagery or other licensed payloads. Keep local image bundles out of Git.

## Important research pitfalls

- Remastered and older Stern AC/DC machines must not be silently mixed.
- Premium and Limited Edition must retain edition labels even for shared hardware.
- Source imagery may not have redistribution permission, regardless of public accessibility.
- Full photographic playfield views often contain severe occlusion; preserve known gaps.
- Position estimates are not measured mechanical specifications.
