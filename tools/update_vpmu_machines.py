"""Refresh the bundled VPMU machine snapshot from the VPMU README.

Run manually when the VPMU supported-machine tables change:

    python tools/update_vpmu_machines.py
    python tools/update_vpmu_machines.py --readme cache/vpmu-readme.md

The snapshot only holds factual machine/set metadata (see src/pinball_assets/vpmu.py);
no ROMs or VPMU code are downloaded or stored.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

from pinball_assets.vpmu import README_URL, SNAPSHOT_PATH, build_snapshot

AGENT = "PinballAssetToolkit/0.1 (+https://github.com/ajbergh/pinball-asset-toolkit)"


def fetch_readme(url: str, timeout: int = 30) -> str:
    request = Request(url, headers={"User-Agent": AGENT})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readme", type=Path, help="use a saved README instead of fetching it")
    parser.add_argument("--url", default=README_URL, help="README URL to fetch")
    parser.add_argument("--output", type=Path, default=SNAPSHOT_PATH)
    args = parser.parse_args(argv)
    readme = (args.readme.read_text(encoding="utf-8") if args.readme
              else fetch_readme(args.url))
    snapshot = build_snapshot(readme, source_url=args.url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    print(f"Wrote {args.output} ({snapshot['counts']['machines']} machines, "
          f"{snapshot['counts']['sets']} sets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
