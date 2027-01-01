# How to collect images

This guide covers getting reference images into a workspace: importing local files, discovering candidate URLs from saved HTML (offline), and opt-in live discovery and download. Everything writes into `output/<machine-id>/`; original bytes are never modified and third-party material stays out of Git (`output/`, `cache/` are ignored).

## Import local images

```powershell
pinball-assets ingest --config configs/machines/stern-acdc-remastered.yaml --input "C:\path\to\photos"
```

- Accepted formats: JPEG, PNG, TIFF, WEBP, BMP and GIF (first frame) through Pillow.
- Each original is copied unchanged into `originals/` and indexed by SHA-256; a duplicate file becomes a source reference on the existing asset instead of a second copy.
- `--edition` labels the import (`unverified` by default); licences stay `unknown` until you record them, and the UI/browser flag unknown licences as "redistribution not approved".
- `process` afterwards renders EXIF-corrected working PNGs (see [HOWTO-PROCESS.md](HOWTO-PROCESS.md)).

## Offline discovery from saved HTML

Discovery extracts candidate URLs from saved HTML and curated seeds without any network request:

```powershell
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --dry-run
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --html gallery.html --page-url https://example.org/gallery --edition Premium
```

Candidate permissions remain unknown; edition labels are supplied by the operator. Curated seeds of `kind: image` may also set `page_url` (the page that hosts the image) and `evidence` (the CMS field, alt text or caption that justifies the edition label) so provenance points at the source page instead of the image URL itself; when every downloaded source for an asset agrees on one edition, `download` records that edition on the imported asset (conflicting or missing evidence stays `unverified`). Seed URLs are starting points, not verified live sources. The catalog is written to `metadata/discovery.json` (or printed with `--dry-run`). Successive runs merge observations into the catalog; use `--replace-catalog` to start over. Dry-run prints only the current discovery batch.

Catalogs are validated on write against [`schemas/discovery-catalog.v1.schema.json`](../schemas/discovery-catalog.v1.schema.json) (`schema_version` 1, machine id, candidates with `url`/`kind` and source provenance fields `page_url`, `edition`, `evidence`, `priority`, `observed_at`); an invalid catalog raises before anything is written. `pinball-assets acquisition-report` includes a `coverage` block (`candidates`, `by_kind`, `by_permission`, `hosts`, `source_pages`, `excluded`, `without_sources`) so gaps such as candidates without provenance are visible.

## Live discovery and acquisition (experimental)

Review source terms and set `source_policy.allow_network_downloads` to `true` in the machine YAML. Explicitly approve each required HTTPS host. Then run:

```powershell
pinball-assets discover --config configs/machines/stern-acdc-remastered.yaml --live
pinball-assets download --config configs/machines/stern-acdc-remastered.yaml --live --limit 50
pinball-assets process --config configs/machines/stern-acdc-remastered.yaml
pinball-assets package --config configs/machines/stern-acdc-remastered.yaml
```

Robots rules are checked, requests are bounded and redirects are validated hop by hop. Unknown redistribution rights remain unknown. This is an experimental trusted-local CLI, not a hardened network service. Live dry-run still fetches pages. Source URLs have not been verified against live sites.

### Transport protections

Implemented in `src/pinball_assets/http.py`: system proxies are disabled; every URL must be HTTPS on an explicitly approved host with the default port; each hostname is resolved and rejected unless every answer is globally routable; the resolved address is then pinned so the connection itself targets the validated address rather than a second DNS answer (TLS SNI and certificate checks still use the hostname); `robots.txt` is fetched per host with its `Crawl-delay` honoured and a per-host minimum delay applied; response size and retry counts are bounded; redirects are followed only hop by hop through the same validation, robots check and loop detection, with the final URL recorded as provenance.

### Caching, retries and resumable downloads

Downloaded images are reused by URL when the stored SHA-256 still matches. Use `download --live --refresh` to refetch. Responsive image width hints influence candidate order within source priority. The primary asset manifest retains URL acquisition evidence. Transient HTTP failures (408/429/500/502/503/504) receive bounded retries that honour a numeric `Retry-After` up to 60 seconds.

Image downloads stream into a per-URL `.part` file in the downloads cache. When a body ends before its declared length, the kept bytes are resumed with a `Range` request on the next attempt or a later run, and the acquisition record reports `resumed: true`. Servers that ignore `Range` restart the file from zero, an oversized partial is discarded, and only a completed, image-verified file is hashed and moved into the cache. If a response is not an image content type or fails Pillow verification, the partial file is removed and the candidate is recorded as failed.

### Curating candidates and reading the report

Use `pinball-assets curate --config <config> --exclude <url>` to exclude an existing candidate, or `--include <url>` to restore it (repeat the flags for multiple URLs). `pinball-assets acquisition-report --config <config>` reports candidate counts, pending downloads and failures. The download limit counts network attempts, not verified cache hits, so repeated batches can advance.

Candidates whose host is not listed in `source_policy.approved_hosts` are skipped before any request: they keep their pending state, do not consume the `--limit` attempt budget, and are summarised by `acquisition-report` under `unapproved_images` and `unapproved_hosts` so the operator can decide whether to approve the host. Seed pages that fail (for example a TLS chain rejected because of a stale intermediate in the local trust store) are reported as errors and never bypassed, and `acquisition-report` separates `failures` for eligible candidates from `inactive_failures` whose candidate was excluded. The shipped AC/DC Remastered config approves the distributor origin plus the two CDNs its seeds reference; a network-enabled copy of that config acquired 57 originals in Run 2. See [ACCEPTANCE_RUNS.md](ACCEPTANCE_RUNS.md) for recorded live run evidence.

Redirects support approved HTTPS destinations, including changed paths, with robots validation at each hop and final URL provenance. Unapproved hosts are refused.

## Responsible acquisition

Respect site access controls, licenses, robots policies and rate limits. Do not attempt to defeat DRM or paywalls. This project does not grant permission to redistribute third-party photographs, playfield artwork, music, ROMs, or scanned manuals. Output archives are local by default, and `output/`, `cache/` and `workspace/` are Git-ignored so downloaded material is never committed.

## See also

- [GETTING-STARTED.md](GETTING-STARTED.md) - install, workspace layout, commands overview.
- [HOWTO-PROCESS.md](HOWTO-PROCESS.md) - QA, rectification, parts, alignment, compositing, manifests.
- [HOWTO-UI.md](HOWTO-UI.md) - run the same discovery/download flow from the local UI.
