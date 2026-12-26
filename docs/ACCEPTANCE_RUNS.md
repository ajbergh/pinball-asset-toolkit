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
