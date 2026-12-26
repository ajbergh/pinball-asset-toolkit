# How to use the local UI

`pinball-assets ui --port 8000` starts a loopback-only (`127.0.0.1`) web UI and prints its URL. It is a small front end over the same pipeline: pick a machine, edit its search URLs and approved hosts, discover/download/process with explicit network opt-in, inspect collected images and rectify one asset from a labelled grid. Everything it writes lands in the same workspace folders the CLI uses (`output/<machine-id>/`, `cache/ui/<machine-id>.yaml`).

Prefer a one-liner? `pwsh -File scripts\start-ui.ps1` (add `-FromExe` to use `dist\pinball-assets.exe`, `-Port 8081` to change the port, `-OpenBrowser` to open the page). See [GETTING-STARTED.md](GETTING-STARTED.md).

> The screenshots below were captured against a synthetic demo workspace (`output/medieval-madness`, generated shapes only) so no third-party artwork appears in the repository.

## The main screen

![Local UI: machine picker, editable search URLs, status log and collected images](screenshots/ui-main.png)

- **Machine picker** - every machine in the bundled VPMU snapshot (50 machines, 103 ROM sets across Stern SPIKE 2, Chicago Gaming, Pedretti Gaming, Spooky Pinball, American Pinball and Dutch Pinball), grouped by manufacturer, plus the six released Stern SPIKE 3 machines tracked in `data/stern-spike3-machines.json` (see below). A live filter narrows the dropdown by title, manufacturer, platform or id and reports "N of 56 machines shown"; options show set and collected-image counts, and the header summarises which workspaces already hold images. The snapshot is factual metadata parsed from the VPMU README (`data/vpmu-machines.json`, with source URL, SHA-256 and date) and refreshed with `python tools/update_vpmu_machines.py`. No ROMs or VPMU code are included.
- **Machine details** - selecting a machine shows platform badges (SPIKE 2 / SPIKE 3 / unconfirmed), release date and source, the quoted platform evidence (or the unconfirmed note) and, for curated titles, **Add suggested source** buttons that append the suggested URL and its host to the form without saving.
- **Workspace aliases** - a machine record may list `workspace_aliases`; if an alias folder already holds `metadata/assets.json` the UI uses it, so AC/DC Remastered (`ac-dc-remastered`) opens the existing 57-image `output/stern-acdc-remastered` workspace from the CLI config instead of an empty folder.
- **Editable search URLs and approved hosts** - per-machine working state is stored in `cache/ui/<machine-id>.yaml` (Git-ignored) and the workspace is `output/<machine-id>` (or the aliased folder). Page URLs are scanned for image links; URLs ending in an image suffix become image candidates directly. Invalid URLs, host names and years are rejected with a message in the status panel and a toast.
- **Network opt-in** - live requests stay disabled until the checkbox is ticked and saved; when enabled they still go through `PublicClient` (approved hosts only, robots.txt, crawl delay, retries, resume).
- **Buttons** - Save, Discover images, Download (with limit), Process & analyze. The status panel lists summaries, per-URL records and every error in red; transient toasts confirm saves, finished jobs, rectifications and errors.
- **Collected images gallery** - clickable, keyboard-focusable cards of the workspace's processed/rectified images with dimensions, source host, sharpness and badges (rectified, representative, licence unknown). Clicking or pressing Enter selects the card for rectification and highlights it; an empty state explains how to collect images.
- **Rectify helper** - pick an asset to see the labelled coordinate grid on a canvas: click the grid to place up to four numbered corners (drawn as a polygon), or type `x,y` lines; **Clear corners** resets them. The result or the refusal reason appears in the status panel and as a toast.
- **Layout and theme** - responsive single-column layout (max 1200px, mobile-friendly), dark theme by default with a light theme via `prefers-color-scheme`, visible focus outlines and `aria-live` status/toast regions.

### Gallery details

![Collected images gallery with rectified, representative and licence-unknown badges](screenshots/ui-gallery.png)

Cards are sorted by pixel area and show the rectified image once one exists; the `rectified`, `representative` and `licence unknown` badges mirror `metadata/quality.json` and `metadata/rectification.json` exactly, so what you see in the gallery is the same state the manifests and portfolio report.

## Rectifying an asset in the UI

![Rectify helper: labelled grid with four numbered corners and the typed coordinates](screenshots/ui-rectify.png)

Select an asset in the gallery (or the Asset dropdown), place four corners clockwise on the grid or type them into the textarea, set the target size and press **Rectify**. The result is written to `rectified/<asset-id>.png` with the record appended to `metadata/rectification.json`, the gallery card gains a `rectified` badge and the status panel reports the reprojection residual:

![Status panel after a successful rectification](screenshots/ui-rectify-status.png)

The same validation as the CLI applies: a quad that is degenerate, non-convex or outside the image is refused with the reason shown in red, and nothing is written. For the config-driven alternative (`detect` proposals and `rectify` auto mode), see [HOWTO-PROCESS.md](HOWTO-PROCESS.md).

## Curated Stern SPIKE 3 machines

![Stern SPIKE 3 machine details with quoted platform evidence and a suggested source button](screenshots/ui-spike3.png)

VPMU emulates Stern's SPIKE 2 platform, so its README lists nothing newer. Stern's SPIKE 3 titles are tracked separately in `data/stern-spike3-machines.json`, and `machines.py` merges them into the UI dropdown as **Stern (SPIKE 3)** and **Stern (SPIKE 3, unconfirmed)** groups:

| Title | Release | Platform evidence |
| --- | --- | --- |
| Star Wars: Fall of the Empire | 2025-09-02 | Stern release 2025-09-12: "launch on Stern's next-generation SPIKE 3 technology platform"; Pinball News calls it the first cornerstone game with the new Spike 3 controller board |
| The Walking Dead Remastered | 2025-11-05 | Stern release 2025-11-04: "features Stern's next-generation SPIKE 3 technology platform" |
| Pokémon | 2026-02-13 | Stern release 2026-02-13: "Powered by Stern's SPIKE 3 technology" |
| AC/DC Remastered | 2026-10-14 | Stern release 2026-10-15: "fully integrated on the SPIKE 3 platform" |
| Fallout | 2026-09-13 | released after SPIKE 3 launched; no published SPIKE 3 statement found (grouped as unconfirmed) |
| TRANSFORMERS: More Than Meets the Eye | 2026-05-06 | released after SPIKE 3 launched; no published SPIKE 3 statement found (grouped as unconfirmed) |

Each confirmed entry stores the quoted evidence URL and sentence fragment in the JSON file; `machines.py` rejects a confirmed entry without HTTP(S) evidence that names SPIKE 3, an unconfirmed entry without an explanatory note, and entries not ordered newest-first. Selecting a machine in the UI logs its platform evidence (or the unconfirmed note) in the status panel. These titles have no VPMU set codes, so they show no set count; their workspaces are `output/<machine-id>`. The list is curated (not scraped) and dated (`fetched_at` in the file) because Stern's press releases are the source of record. `pinball-assets info` reports the SPIKE 3 confirmed/unconfirmed counts next to the VPMU snapshot counts.

## Server endpoints and confinement

The server exposes only `/`, `/api/machines`, `/api/machine`, `/api/run`, `/api/rectify`, `/api/image` and `/api/grid`; image paths are confined to the selected workspace and paths that escape it are rejected. `/api/machines` returns per-machine `images` and `rectified` counts plus the curated SPIKE 3 provenance (`stern_spike3`: source, date, note and confirmed/unconfirmed counts); `/api/machine` adds `suggested_sources` and the resolved workspace folder name. The server binds to loopback addresses only (`127.0.0.1`), and live downloads still require the per-machine opt-in and approved hosts.

## See also

- [HOWTO-COLLECT.md](HOWTO-COLLECT.md) - the same discovery and download flow from the CLI.
- [HOWTO-PROCESS.md](HOWTO-PROCESS.md) - automatic boundary proposals, parts, alignment, compositing, manifests.
- [HOWTO-PUBLISH.md](HOWTO-PUBLISH.md) - offline asset browser, portfolio page, read-only MCP service.
