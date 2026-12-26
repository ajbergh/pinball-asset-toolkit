# Acceptance runs

Recorded evidence for real-machine runs. Only aggregate counts and provenance facts are
recorded here; no third-party image bytes, paths to local workspaces, or copyrighted
material are committed. Downloaded files stay in the Git-ignored workspace.

## Run 1 — 2026-12-25 — AC/DC Remastered (Premium / Limited Edition), Windows, Python 3.14.6

Configuration: a local copy of `configs/machines/stern-acdc-remastered.yaml` with
`source_policy.allow_network_downloads: true` kept outside version control (`cache/`), so
the committed machine configuration remains network-disabled by default. Approved hosts
were the three listed in that file (`www.sternpinball.com`, `pinside.com`,
`tiltamusements.com`); the client enforced HTTPS-only, DNS pinning, `robots.txt`,
`Crawl-delay` and a 1 second minimum per-host delay.

### Live discovery (`discover --live`)

- 259 candidates: 249 images, 6 pages, 4 documents.
- Candidate hosts: `i0.wp.com` 194, `tiltamusements.com` 55, `img.plasmic.app` 4,
  `www.sternpinball.com` 3, `pinside.com` 2, `pinball-universe.de` 1.
- Edition evidence labels came from the seed list: Premium and Limited Edition sources were
  kept separate; everything else stayed `unverified`.
- Two seed pages failed and were recorded as errors, not silently skipped:
  `pinside.com` premium and LE gallery pages returned an expired TLS certificate
  (`CERTIFICATE_VERIFY_FAILED`). Certificate validation was not weakened.
- Stern's product pages returned only three image URLs because the pages load their
  imagery from `img.plasmic.app`, a host the operator had not approved.

### Live acquisition (`download --live --limit 5`)

- First attempt (before host filtering existed) spent all five attempts on `img.plasmic.app`
  and `i0.wp.com` candidates and failed each with "URL must use HTTPS and an approved host".
  That run is why candidates outside `approved_hosts` are now skipped before any request.
- After the fix: 5 images downloaded from `tiltamusements.com` (35,442 / 343,060 / 106,464 /
  113,902 / 124,920 bytes), each HTTP content type checked, Pillow-verified, SHA-256 hashed,
  imported as 5 unique originals, then processed, reported and packaged locally.
- `acquisition-report` afterwards: 259 candidates, 249 eligible images, 198 on unapproved
  hosts (`i0.wp.com`, `img.plasmic.app`), 5 downloaded, 244 pending, 0 failures.

### Quality pass (`analyze`)

Ran on the same five originals after Phase 3 landed: 5 assets, 5 clusters, 0 near-duplicate
assets. Sizes 1651x1101, 758x339, 826x550, 1614x1076, 1551x1034; sharpness ranged 781.6 to
2226.0. The 758x339 file is the distributor logo (a palette PNG with transparency), which
exposed a Pillow mode-conversion warning that was fixed so processed PNGs keep alpha.
Note that these five files are not near-duplicates of each other, so this run exercises the
metric path on real pixels but does not benchmark clustering accuracy.

### What this run does not prove

- Playfield coverage: only 5 of 51 approved-host image candidates were fetched, and the
  approval list has not been extended to the CDNs that actually serve most imagery.
- Redistribution rights: still `unknown` for every acquired image.
- Duplicate/clustering accuracy: the only labelled benchmark is the synthetic gallery in
  `tests/test_quality.py`.
- Perspective, segmentation and geometry: not implemented at this point in the roadmap.

## Run 2 — 2026-12-25 — CDN hosts approved; 57 images acquired

Same machine configuration with `allow_network_downloads: true` in a local copy, and
`i0.wp.com` plus `img.plasmic.app` added to `source_policy.approved_hosts` (the committed
config lists all five approved hosts but keeps network downloads off).

### Discovery

- 261 candidates after adding two origin image seeds (below); 249 image candidates, all on
  approved hosts: `i0.wp.com` 194, `tiltamusements.com` 51, `img.plasmic.app` 4.
- Edition evidence: 5 sources labelled Premium and 5 Limited Edition from their seed pages;
  the remaining 300 sources stayed `unverified`. Two image seeds deliberately carry no
  edition despite file names containing "LE" or "Premium".

### TLS finding that shaped the run

- First batch: 4 `img.plasmic.app` images downloaded; every `i0.wp.com` attempt (34 before the
  batch was stopped) failed with `CERTIFICATE_VERIFY_FAILED: certificate has expired`, and the
  two `pinside.com` seeds failed the same way.
- Inspection: the presented chains (leaf → `YE1` → `Root YE` → `ISRG Root X2` → `ISRG Root X1`)
  are all in date, and the servers' `Date` headers agree with the local clock. The Windows
  **CA store** contains an expired `ISRG Root X2` intermediate
  (thumbprint `151682F5218C0A511C28F4060A73B9CA78CE9A53`, not after 2025-09-15) that Python's
  default SSL context loads as trusted, which is why OpenSSL rejects that hierarchy while
  Windows SChannel (`curl.exe`, `Invoke-WebRequest`) still accepts `i0.wp.com` with HTTP 200.
  `pinside.com` additionally answers HTTP 403 to non-browser clients; neither restriction was
  bypassed and certificate validation was not weakened.
- Workaround used: 50 of the 52 distinct `i0.wp.com` image paths mirror `tiltamusements.com`
  uploads. The two remaining files (`ACDCLERightView.png`, `ACDC-Premium-Right.png`) were
  confirmed to answer `200 image/png` at `tiltamusements.com/wp-content/uploads/2026/10/` and
  added as image seeds with `kind: image`, priority 25. All 194 `i0.wp.com` candidates were then
  excluded through curation; history keeps their 34 failed records as `inactive_failures`, so
  `failures` now lists only eligible candidates.

### Result

- `download --live --limit 60`: 53 new downloads from `tiltamusements.com` plus 4 cache hits
  from `img.plasmic.app` = **57 unique images** (24.1 MB total, 1 KB to 1,645 KB, 0 failures, 0
  resumed transfers).
- `process`: 57 PNGs. `analyze`: 57 assets, 56 clusters, 2 near-duplicate assets (one 68×68
  pair), 56 representatives; sharpness 114.93 min / 1,576.78 median / 4,874.14 max. 29 assets
  have a dimension of at least 1,000 px and 18 are at least 1,600 px wide.
- `manifest`: `asset-manifest.v1.json` and `playfield-map.v1.json` written and schema-valid;
  `browser`: 57 cards, 228 links checked, 0 broken; `package`: ZIP created.
- `acquisition-report`: 261 candidates, 57 eligible images, 194 excluded, statuses
  `{cached: 4, downloaded: 53}`, `unique_downloads: 57`, `failures: []`,
  `inactive_failures: 34`.

### What Run 2 does not prove

- Rights: every acquired image is still `license: unknown`; nothing was committed to Git.
- Edition applicability: the majority of assets are `unverified`; file names are not evidence.
- Pinside coverage: the gallery seeds remain unreachable from this environment.
- Trust-store fix: `i0.wp.com` would work only after the stale intermediate is removed from the
  Windows CA store (or a fresh CA bundle is supplied); the toolkit still refuses it here.
- Rectification, component regions, composite and geometry: none of these steps were applied
  to Run 2 assets yet, and no playfield dimensions have been measured.
