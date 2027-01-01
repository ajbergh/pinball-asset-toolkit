# How to browse, share and consume the workspace

Once a workspace has assets, manifests and overlays, this guide covers the read-only outputs: the self-contained offline asset browser, the multi-machine portfolio page, reproducible ZIP packages, and the read-only MCP service for agents and other clients.

## Offline asset browser (Phase 9)

![Offline asset browser with dashboard, filters, contact sheets and per-asset cards](screenshots/offline-browser.png)

`pinball-assets browser --config <config>` writes `browser/index.html`, thumbnails under `browser/thumbs/` and `metadata/browser.json`. The page is fully self-contained: inline CSS and inline JS, no external fonts, scripts or URLs, and every `src`/`href` is a relative path inside the workspace, so it works after extracting the packaged ZIP.

Each asset card shows processed and original thumbnails, links to the original, processed, rectified and part files, dimensions, edition, licence, source hosts, source count, sharpness, clipping and cluster membership. Filters cover free-text search, edition, source host and "representatives only". Cards and the header carry a `licence unknown - redistribution not approved` warning whenever the recorded licence is unknown, and the dashboard summarises asset, cluster, representative and sharpness counts plus composite coverage, missing and overlap pixels (or "no composite built").

Every `src`/`href` is verified during the build: links must stay inside the workspace and resolve to existing files, and any external URL is reported, so a broken or unsafe reference fails the command instead of shipping a broken page. `verify_links` can be run independently to re-check a page. `metadata/browser.json` records card, contact-sheet and link counts.

The build also writes **contact sheets** under `browser/contact-sheets/sheet-NN.jpg` (up to 12 labelled thumbnails per sheet, 4 columns, using processed images when present), links them from a "Contact sheets" section of the page and records them as `contact_sheets` in `metadata/browser.json`. Stale sheets are removed on rebuild and an empty workspace writes none. The real 57-image AC/DC Remastered workspace produced 5 sheets and 233 verified links with none broken.

## Multi-machine portfolio (Phase 12 start)

![Multi-machine portfolio page with per-machine qualification card and issue list](screenshots/portfolio.png)

`pinball-assets portfolio [--output-root <dir>]` scans every machine workspace under the output root (default `output/`, any directory with `metadata/assets.json`) and writes a reproducible cross-machine view:

- `portfolio/portfolio.json` - one qualification record per workspace: known machine id/title/manufacturer/platform (workspace aliases such as `stern-acdc-remastered` -> AC/DC Remastered are resolved), asset/processed counts, rectified and exported-part counts, quality clusters/representatives, composite coverage, manifest presence + schema validity + SHA-256, browser cards/contact sheets/broken links, overlay count, whether originals still match their recorded SHA-256, the representative thumbnail path, a `qualified` flag and an `issues` list (missing stages, invalid manifests, broken browser links, unknown licences).
- `portfolio/index.html` - a self-contained page (inline CSS, no external URLs, light/dark theme) with one card per machine, the issue list and relative links to each machine's offline browser, manifests and overlays. Every `src`/`href` is verified to stay inside the output root and to exist before the JSON is written.

The real AC/DC Remastered workspace (57 assets) reports valid manifests, 57 browser cards with 5 contact sheets and no broken links, overlays built, and four open issues: no rectification report, no parts report, no composite built and 57 assets with unknown licence. Multi-machine qualification with real photographs of the other Phase 12 machines still depends on operator-supplied material.

## Reproducible package and reports

- `pinball-assets report --config <config>` writes CSV/JSON manifests of the inventory.
- `pinball-assets package --config <config>` creates a reproducible ZIP of the workspace outputs (deterministic ordering; local only - never commit archives or third-party material). For the clean deliverable use `pinball-assets finalize --config <config>`: it writes only the deduplicated final processed PNGs to `output/<workspace>-final.zip` (see [HOWTO-PROCESS.md](HOWTO-PROCESS.md)); add `--clean-work` to remove regenerable work trees while keeping originals, or the separate `--discard-originals` to delete originals after the ZIP and manifest SHA-256s are verified.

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

## See also

- [HOWTO-PROCESS.md](HOWTO-PROCESS.md) - manifests, overlays and compositing that feed these outputs.
- [HOWTO-UI.md](HOWTO-UI.md) - the interactive loopback UI.
- [ARCHITECTURE.md](ARCHITECTURE.md) - manifest schemas (`browser.json`, `overlays.json`, `composite.json`, ...).
