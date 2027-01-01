"""Minimal CLI for local image asset packages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pinball_assets.acquisition import acquire_images, import_downloads, live_discover
from pinball_assets.align import align_workspace, write_alignment
from pinball_assets.browser import build_browser
from pinball_assets.composite import compose, write_composite
from pinball_assets.core import (
    ingest,
    initialize,
    load_config,
    package,
    process,
    report,
    workspace_path,
)
from pinball_assets.curation import acquisition_summary, curate
from pinball_assets.detect import DEFAULT_CONFIDENCE_THRESHOLD, detect_workspace, write_detection
from pinball_assets.discovery import write_discovery
from pinball_assets.finalize import export_final
from pinball_assets.geometry import rectify, write_rectification
from pinball_assets.http import PublicClient
from pinball_assets.machine import validate_machine
from pinball_assets.machines import stern_spike3_summary
from pinball_assets.manifests import write_manifests
from pinball_assets.mcp import serve_stdio
from pinball_assets.overlays import build_overlays
from pinball_assets.parts import export_parts, write_parts
from pinball_assets.paths import bundle_root, is_frozen, resource_dir, working_root
from pinball_assets.portfolio import build_portfolio
from pinball_assets.providers import SavedHtmlProvider, SeedProvider
from pinball_assets.quality import analyze, write_quality
from pinball_assets.ui import create_server, default_output_root
from pinball_assets.vpmu import load_snapshot


def _run_ui(port: int) -> int:
    """Serve the local loopback UI until interrupted."""
    server = create_server(port=port)
    host, actual_port = server.server_address[:2]
    print(f"Pinball Asset Toolkit UI: http://{host}:{actual_port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pinball-assets")
    parser.add_argument(
        "command", choices=["init", "ingest", "process", "report", "package", "run",
                            "status", "discover", "download", "curate", "acquisition-report",
                            "analyze", "align", "detect", "rectify", "parts", "composite",
                            "manifest", "browser", "overlays", "portfolio", "finalize", "ui", "mcp", "info"]
    )
    parser.add_argument("--config", type=Path, help="Machine configuration YAML")
    parser.add_argument("--input", type=Path, help="Directory of local images to ingest")
    parser.add_argument("--html", type=Path, help="Saved public HTML page")
    parser.add_argument("--page-url", help="Original URL of saved HTML")
    parser.add_argument("--edition", default="unverified")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--replace-catalog", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--refresh", action="store_true", help="Refetch cached images")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--port", type=int, default=8000, help="Loopback port for the ui command")
    parser.add_argument("--output-root", type=Path,
                        help="Workspace root for the portfolio command (default: output/)")
    parser.add_argument("--threshold", type=float,
                        help="Confidence threshold for the detect command (default 0.6)")
    parser.add_argument("--asset", help="Asset id selector for the detect command")
    parser.add_argument("--reference", help="Reference asset id for the align command")
    parser.add_argument("--clean-work", action="store_true",
                        help="Remove regenerable work trees after finalize (keeps originals/, final/ and metadata/)")
    parser.add_argument("--discard-originals", action="store_true",
                        help="Also remove originals/ after finalize verifies the final ZIP and manifest SHA-256s")
    parser.add_argument("--archive", type=Path,
                        help="Output path for the final PNG-only ZIP (default: <output>/<workspace>-final.zip)")
    args = parser.parse_args(argv)
    if args.command == "ui":
        return _run_ui(args.port)
    if args.command == "mcp":
        return serve_stdio()
    if args.command == "portfolio":
        root = args.output_root or default_output_root()
        result = build_portfolio(root)
        print(json.dumps(result["summary"], indent=2))
        print(f"Created {root / result['page']}")
        return 0
    if args.command == "info":
        snapshot = load_snapshot()
        curated = stern_spike3_summary()
        print(json.dumps({
            "frozen": is_frozen(),
            "bundle_root": str(bundle_root()),
            "working_root": str(working_root()),
            "vpmu_snapshot": snapshot["counts"],
            "stern_spike3_machines": {
                "confirmed": curated["confirmed"],
                "unconfirmed": curated["unconfirmed"],
                "fetched_at": curated["fetched_at"],
            },
            "schemas": sorted(path.name for path in resource_dir("schemas").glob("*.json")),
        }, indent=2))
        return 0
    if args.config is None:
        parser.error("--config is required for this command")
    config = load_config(args.config)
    folder = workspace_path(args.config, config)
    if args.live and args.html:
        parser.error("--live and --html are mutually exclusive")
    if args.command == "download" and args.dry_run:
        parser.error("--dry-run is only supported for discovery")
    if args.command == "acquisition-report":
        hosts = config.get("source_policy", {}).get("approved_hosts", [])
        print(json.dumps(acquisition_summary(folder, hosts), indent=2))
        return 0
    if args.command == "curate":
        path = folder / "metadata" / "discovery.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        if catalog["machine"]["id"] != config["machine"]["id"]:
            parser.error("Catalog machine mismatch")
        result = curate(catalog, args.include, args.exclude)
        print(f"Updated {write_discovery(folder, result, replace=True)}")
        return 0
    if args.command == "analyze":
        result = analyze(folder)
        quality_path = write_quality(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {quality_path}")
        return 0
    if args.command == "rectify":
        spec = config.get("processing", {}).get("rectify")
        if not spec:
            parser.error("rectify requires a processing.rectify section in the config")
        result = rectify(folder, spec)
        rectification_path = write_rectification(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {rectification_path}")
        return 0
    if args.command == "detect":
        threshold = (DEFAULT_CONFIDENCE_THRESHOLD if args.threshold is None
                     else args.threshold)
        result = detect_workspace(folder, asset=args.asset, threshold=threshold)
        detection_path = write_detection(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {detection_path}")
        return 0
    if args.command == "align":
        result = align_workspace(folder, reference=args.reference)
        alignment_path = write_alignment(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {alignment_path}")
        return 0
    if args.command == "parts":
        spec = config.get("components")
        if spec is None:
            parser.error("parts requires a components section in the config")
        result = export_parts(folder, spec, config["machine"])
        parts_path = write_parts(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {parts_path}")
        return 0
    if args.command == "composite":
        spec = config.get("compositing")
        if spec is None:
            parser.error("composite requires a compositing section in the config")
        result = compose(folder, spec)
        composite_path = write_composite(folder, result)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {composite_path}")
        return 0
    if args.command == "manifest":
        outputs = write_manifests(folder, config)
        print(json.dumps({kind: path.name for kind, path in outputs.items()}, indent=2))
        return 0
    if args.command == "finalize":
        result = export_final(folder, config, clean_work=args.clean_work,
                              discard_originals=args.discard_originals,
                              archive_path=args.archive)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "browser":
        result = build_browser(folder, config)
        print(json.dumps({"cards": result["cards"],
                          "contact_sheets": len(result["contact_sheets"]),
                          "links_checked": result["links"]["checked"],
                          "broken_links": result["links"]["broken"]}, indent=2))
        print(f"Created {folder / result['page']}")
        return 0
    if args.command == "overlays":
        result = build_overlays(folder, config)
        print(json.dumps(result["summary"], indent=2))
        print(f"Wrote {folder / 'metadata' / 'overlays.json'}")
        return 0
    client = None
    if args.live or args.command == "download":
        policy = config.get("source_policy", {})
        if not policy.get("allow_network_downloads") or not args.live:
            parser.error("Network access requires config opt-in and --live")
        client = PublicClient(policy.get("approved_hosts", []))
    if args.command == "download":
        catalog = json.loads((folder / "metadata" / "discovery.json").read_text())
        if catalog["machine"]["id"] != config["machine"]["id"]:
            parser.error("Catalog machine mismatch")
        records = acquire_images(folder, catalog, client, args.limit, args.refresh)
        print(f"Imported {import_downloads(folder)} unique images")
        print(json.dumps(records, indent=2))
        return int(any(r["status"] == "failed" for r in records))
    if args.command == "discover":
        validate_machine(config["machine"])
        if args.html and not args.page_url:
            parser.error("--html requires --page-url")
        provider = (
            SavedHtmlProvider(args.html, args.page_url, args.edition)
            if args.html else SeedProvider()
        )
        if args.live:
            result, errors = live_discover(config, client, folder)
            print(json.dumps(errors, indent=2))
        else:
            result = provider.collect(config)
        if args.dry_run:
            print(json.dumps(result, indent=2))
        else:
            print(f"Created {write_discovery(folder, result, args.replace_catalog)}")
        return int(bool(errors)) if args.live else 0
    if args.command in ("init", "run"):
        initialize(folder)
    if args.command in ("ingest", "run"):
        if args.input is None and args.command == "ingest":
            parser.error("--input required for ingest")
        if args.input is not None:
            print(f"Added {ingest(folder, args.input)} new images")
    if args.command in ("process", "run"):
        print(f"Processed {process(folder, config.get('processing', {}).get('crop'))} images")
    if args.command == "run":
        write_quality(folder, analyze(folder))
    if args.command in ("report", "run", "status"):
        print(json.dumps(report(folder), indent=2))
    if args.command in ("package", "run"):
        print(f"Created {package(folder)}")
    if args.command == "init":
        print(f"Initialized {folder}")
    return 0
