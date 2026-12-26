# Pinball Asset Toolkit

A reusable, provenance-first research and image-processing toolkit for pinball table recreation. The long-term goal is to discover permitted reference material, create playfield/component image assets, and export structured references consumable by VPX-MCP.

**Status:** Phase 0 scaffold and a working **local** acquisition, image inventory, deduplication, cropping, and archive CLI. Automated web discovery, computer-vision perspective correction, and VPX geometry generation are roadmap work, not implemented.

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

`init` creates a local workspace, `ingest` imports local material, `process` renders working PNG references, `report` creates CSV/JSON manifests, `package` creates a reproducible ZIP. `run` executes those steps together with an optional `--input` directory. `status` prints the current inventory.

Metadata lives alongside the workspace under `output/<machine-id>/metadata/`; downloads and third-party images are ignored by Git. Consult [ROADMAP.md](ROADMAP.md), [AGENTS.md](AGENTS.md), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

Candidates whose host is not listed in `source_policy.approved_hosts` are skipped before any request: they keep their pending state, do not consume the `--limit` attempt budget, and are summarised by `acquisition-report` under `unapproved_images` and `unapproved_hosts` so the operator can decide whether to approve the host. Seed pages that fail (for example an expired TLS certificate) are reported as errors and never bypassed. See [docs/ACCEPTANCE_RUNS.md](docs/ACCEPTANCE_RUNS.md) for recorded live run evidence.

Redirects now support approved HTTPS destinations, including changed paths, with robots validation at each hop and final URL provenance. Unapproved hosts are refused. DNS pinning is still outstanding; use only as a trusted local CLI.
