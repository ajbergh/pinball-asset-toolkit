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

## Run 3 — 2027-01-01 — Fallout (Premium / Limited Edition), Windows, Python 3.14.6

Configuration: `configs/machines/stern-fallout.yaml` (machine id `stern-fallout`, workspace
`output/stern-fallout`, editions Pro/Premium/Limited Edition with Pro intentionally not seeded).
Approved hosts: `www.sternpinball.com` (seed provenance), `site-assets.plasmic.app` (Stern's
Plasmic CMS asset CDN), `operationpinball.com` and `pinballtycoon.com` (dealer product pages).
The run targeted Premium and Limited Edition only.

### Sources and discovery

- Stern's Fallout game page embeds a Plasmic CMS payload (`__NEXT_DATA__`) with one `Game Model`
  object per edition. Each Premium and Limited Edition object names 12 images: Backglass,
  Playfield, Game Fan Layout, three Cabinet Features, three Playfield Features and Left/Front/
  Right Facing Cabinet, served from `site-assets.plasmic.app` at 1476–4883 px on the long side.
  Alt text on the same objects names the "Premium Model" / "Limited Edition Model"; 24 image
  seeds carry that CMS field and page URL as evidence.
- Operation Pinball's Fallout Premium product page contributed 16 image originals (3 cabinet,
  1 playfield, 12 playfield detail; alt text "Fallout Premium Pinball ...") and 1 flyer PDF
  recorded as a `document` candidate (not downloaded).
- Pinball Tycoon's edition-specific product pages (`/products/fallout-premium/` and
  `/products/fallout-limited/`) contributed 55 high-resolution webp images (up to 2214x1440):
  machine view, 3 cabinet views, playfield and 19 Premium / 26 Limited Edition detail photos,
  each alt text naming the edition and view.
- `discover`: 96 candidates (95 images, 1 document), edition evidence `{Premium: 53, Limited
  Edition: 43}`, hosts `{pinballtycoon.com: 55, site-assets.plasmic.app: 24,
  operationpinball.com: 17}`, 5 source pages, 0 without sources.
- Checked but not used: Amusement Machine Distributors' six-image edition-captioned gallery
  (its `static.wixstatic.com` CDN answers HTTP 403 to the toolkit client; those four
  Premium/LE URLs were dropped from the config rather than bypassed); Pinball News' Fallout
  reveal gallery (real Premium/LE photos, but `www.pinballnews.com` fails the local TLS chain
  with an expired certificate like `pinside.com` in Runs 1-2, so it was not acquired and
  certificate validation was not weakened); `kineticist.com` (HTTP 429). Stern's press-release
  page returned no direct image URLs in its HTML.

### Live acquisition, QA and deduplication

- `download --live --limit 120`: 95 of 95 eligible images downloaded in 106 s, 0 failures, 95
  unique originals; editions propagated from unanimous seed evidence: 52 Premium, 43 Limited
  Edition. (`import_downloads` now sets an asset's edition only when all of its source records
  agree; conflicts stay `unverified`.)
- `process`: 95 PNGs. `analyze`: 95 originals -> **63 clusters** (28 Premium, 35 Limited
  Edition), 56 assets in multi-member clusters, 32 duplicates collapsed; 39 singleton clusters,
  16 `difference-hash+content-correlation` clusters and 8 `content-correlation` clusters.
  Content-verified duplicate families (correlation 1.000) include Stern's transparent cut-outs
  for Premium Left/Front/Right Facing Cabinet, Limited Edition Left/Front/Right Facing Cabinet,
  Premium Playfield and LE Playfield matching dealer copies of the same render (for example
  Premium "Left Facing" ↔ dealer `PREMRightCabinet.png/.webp` and
  `Fallout-premium-machine.webp`; the dealer "left/right" naming is viewer-opposite). Dealer
  detail photos match Stern's feature images; Stern's 12-per-edition originals and Pinball
  Tycoon's detail photos win the representatives on resolution (1476–4883 px vs 550–2214 px).
  Every merge now carries `merge_reason`, `dhash_distance` and `content_correlation` evidence
  in `metadata/quality.json` (per cluster, per member evidence list and per asset), and
  `dhash_content_rejections` / `dhash_rejected_pairs` list the **6 dHash-colliding pairs** that
  content verification rejected: `bc53dc…` vs `Fallout-Limited-Detail-24` (correlation -0.552),
  `1f930e…` vs `Fallout-Limited-Detail-21` (-0.540), `eb92a6…` vs `Fallout-Premium-Detail-1`
  (0.131), `c6fc9a…` vs `Fallout-Limited-Detail-1` (0.219), and `536bb4…` vs `Fall272.jpg` /
  `Fallout-Premium-Detail-19` (0.127); those false dHash merges are split into separate
  clusters, moving the count from the earlier 58 (dHash-only representative pass) to 63.
- Quality fixes from this run are covered by tests: the representative rank prefers pixel count
  first (an 826x550 dealer JPEG previously outranked the 3750x2500 Stern original it duplicates
  because Laplacian sharpness was measured on a 512 px grey image), and every dHash merge is
  verified by content-thumbnail correlation (alpha composited on white, uniform border trimmed,
  32x32 grey, correlation >= 0.985); a monkeypatched zero-correlation case proves dHash matches
  are rejected without content evidence. Synthetic evidence is in `tests/test_quality.py`;
  thresholds are still unvalidated defaults for real photographs.
- **Final deduplicated set (`finalize`):** `output/stern-fallout/final/` — 63 processed PNGs
  (28 Premium in `premium/`, 35 Limited Edition in `limited-edition/`), one per cluster, with
  `final/manifest.json` (original and PNG SHA-256, dimensions, source URL/page/evidence, merge
  reason, dHash distance, content correlation, collapsed members) and per-edition contact
  sheets. Final sources: Stern official 24 (12 Premium + 12 LE) and Pinball Tycoon 39 (16
  Premium details + 23 LE details); all 16 Operation Pinball originals were lower-resolution
  duplicates and collapsed (their bytes remain in `originals/`). The final archive
  `output/stern-fallout-final.zip` (about 265 MB) contains **only the 63 `.png` files** at
  edition-relative paths; no `downloads/`, `originals/`, `processed/`, manifest or contact
  sheets are in the ZIP. `--clean-work` (optional, not applied to the retained workspace) removes
  regenerable working trees and keeps `originals/`; the separate `--discard-originals` flag
  would also remove originals after ZIP CRC and manifest SHA-256 verification.
- `report`, `manifest` (`asset-manifest.v1.json`, `playfield-map.v1.json`), `browser` (95 cards,
  8 contact sheets, 388 links checked, 0 broken) and `package` all succeeded (the workspace ZIP
  was superseded for delivery by the PNG-only finalize archive). `acquisition-report`: 96 candidates, 95 eligible images, statuses
  `{downloaded: 95}`, 0 failures, 0 inactive failures, 0 unapproved.

### What Run 3 does not prove

- Rights: every acquired image is `license: unknown` (redistribution not approved); nothing was
  committed to Git.
- Edition applicability is based on Stern's CMS model alt text / fields and dealer product-page
  alt text and captions, not on physical inspection of a machine; filename tokens alone were
  not used as evidence.
- Pro images were intentionally excluded; the existing `output/fallout` Pro workspace was left
  untouched.
- No perspective rectification, component annotations, alignment or compositing was applied,
  and the content-verified dedupe thresholds have been exercised on this 95-image run and
  synthetic fixtures only, not a labelled real-photo benchmark.
