# Documentation

Start here for the Pinball Asset Toolkit documentation. The [project README](../README.md) is the overview; the guides below are the operator how-tos and technical references.

## Operator guides

| Guide | What it covers |
| --- | --- |
| [GETTING-STARTED.md](GETTING-STARTED.md) | install from source or build the single-file exe, first workspace, command map, workspace layout, development, troubleshooting |
| [HOWTO-COLLECT.md](HOWTO-COLLECT.md) | import local images, offline discovery from saved HTML, opt-in live discovery/download, curate and report, responsible acquisition |
| [HOWTO-PROCESS.md](HOWTO-PROCESS.md) | working PNGs, QA and near-duplicate clusters, automatic boundary proposals, rectification, component regions, multi-photo alignment, compositing with provenance, manifests, overlays |
| [HOWTO-UI.md](HOWTO-UI.md) | the loopback web UI tour with screenshots, rectify helper, curated Stern SPIKE 3 machines, server endpoints |
| [HOWTO-PUBLISH.md](HOWTO-PUBLISH.md) | offline asset browser and contact sheets, multi-machine portfolio, reproducible package, read-only MCP service |

## Technical references

| Document | What it covers |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | modules, manifest schemas and invariants |
| [ACCEPTANCE_RUNS.md](ACCEPTANCE_RUNS.md) | recorded live-run evidence |
| [CODEX_PROMPTS.md](CODEX_PROMPTS.md) | implementation prompts and notes per increment |
| [ROADMAP.md](../ROADMAP.md) | phases, checkpoints and open work |
| [AGENTS.md](../AGENTS.md) | contributor and agent working rules |

## Screenshots

All screenshots live in [screenshots/](screenshots/) and were captured against a synthetic demo workspace (generated shapes only, no third-party artwork).

| Local UI | Rectify helper |
| --- | --- |
| ![Local UI](screenshots/ui-main.png) | ![Rectify helper](screenshots/ui-rectify.png) |

| Stern SPIKE 3 evidence | Offline asset browser |
| --- | --- |
| ![Stern SPIKE 3 details](screenshots/ui-spike3.png) | ![Offline asset browser](screenshots/offline-browser.png) |

![Multi-machine portfolio](screenshots/portfolio.png)

## Quick links

- New here? Read [GETTING-STARTED.md](GETTING-STARTED.md), then take the [UI tour](HOWTO-UI.md).
- Building a playfield reference from photos? [HOWTO-COLLECT.md](HOWTO-COLLECT.md) then [HOWTO-PROCESS.md](HOWTO-PROCESS.md).
- Feeding an agent or a VPX-MCP-style consumer? [HOWTO-PUBLISH.md](HOWTO-PUBLISH.md).
