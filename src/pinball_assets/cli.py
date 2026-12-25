"""Minimal CLI for local image asset packages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pinball_assets.core import (
    ingest,
    initialize,
    load_config,
    package,
    process,
    report,
    workspace_path,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pinball-assets")
    parser.add_argument("command", choices=["init", "ingest", "process", "report", "package", "run", "status"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--input", type=Path, help="Directory of local images to ingest")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    folder = workspace_path(args.config, config)
    if args.command in ("init", "run"):
        initialize(folder)
    if args.command in ("ingest", "run"):
        if args.input is None and args.command == "ingest":
            parser.error("--input required for ingest")
        if args.input is not None:
            print(f"Added {ingest(folder, args.input)} new images")
    if args.command in ("process", "run"):
        print(f"Processed {process(folder, config.get('processing', {}).get('crop'))} images")
    if args.command in ("report", "run", "status"):
        print(json.dumps(report(folder), indent=2))
    if args.command in ("package", "run"):
        print(f"Created {package(folder)}")
    if args.command == "init":
        print(f"Initialized {folder}")
    return 0
