"""VPMU machine-list snapshot.

The VPMU project (https://github.com/VPMUnleashed/vpmu) publishes the machines it
emulates in the "Supported machines" tables of its README. This module parses that
text and loads the bundled snapshot written by ``tools/update_vpmu_machines.py``.
The list is factual metadata only; no ROMs or VPMU code are included.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from pinball_assets.paths import resource_dir

SNAPSHOT_SCHEMA_VERSION = 1
SNAPSHOT_PATH = resource_dir("data") / "vpmu-machines.json"
REPO_URL = "https://github.com/VPMUnleashed/vpmu"
README_URL = "https://raw.githubusercontent.com/VPMUnleashed/vpmu/main/README.md"
SECTION_HEADING = "## Supported machines"
MANUFACTURERS = {
    "Stern SPIKE 2": ("Stern", "SPIKE 2"),
    "Chicago Gaming": ("Chicago Gaming", ""),
    "Pedretti Gaming": ("Pedretti Gaming", ""),
    "Spooky Pinball": ("Spooky Pinball", ""),
    "American Pinball": ("American Pinball", ""),
    "Dutch Pinball": ("Dutch Pinball", ""),
}
MACHINE_ROW = re.compile(r"^\|\s*(?P<machine>[^|]+?)\s*\|\s*`(?P<set>[^`]+)`\s*\|\s*$")


def slugify(value: str) -> str:
    """Lower-case machine id using letters, digits and hyphens only."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return slug or "machine"


def _split_title(text: str) -> tuple[str, str]:
    if text.endswith(")") and " (" in text:
        title, detail = text[:-1].split(" (", 1)
        return title.strip(), detail.strip()
    return text.strip(), ""


def parse_supported_machines(readme: str) -> list[dict]:
    """Group the README ``| Machine | Set |`` rows by machine title and manufacturer."""
    lines = readme.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.strip() == SECTION_HEADING), None)
    if start is None:
        raise ValueError(f"README has no '{SECTION_HEADING}' section")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
               len(lines))
    grouped: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    heading = None
    for raw in lines[start + 1:end]:
        line = raw.strip()
        if line.startswith("### "):
            heading = line[4:].strip()
            continue
        if heading is None:
            continue
        match = MACHINE_ROW.match(line)
        if not match:
            continue
        title, detail = _split_title(match.group("machine"))
        key = (heading, title)
        if key not in grouped:
            manufacturer, platform = MANUFACTURERS.get(heading, (heading, ""))
            grouped[key] = {
                "title": title,
                "manufacturer": manufacturer,
                "platform": platform,
                "manufacturer_heading": heading,
                "entries": [],
            }
            order.append(key)
        grouped[key]["entries"].append({"detail": detail, "set": match.group("set")})
    machines = []
    used: dict[str, int] = {}
    for key in order:
        entry = grouped[key]
        base = slugify(entry["title"])
        count = used.get(base, 0)
        used[base] = count + 1
        machine_id = base if count == 0 else f"{base}-{slugify(entry['manufacturer'])}"
        machines.append({"id": machine_id, **entry})
    return machines


def build_snapshot(readme: str, source_url: str = README_URL,
                   fetched_at: str | None = None) -> dict:
    """Assemble the snapshot document from README text (used by the refresh tool)."""
    machines = parse_supported_machines(readme)
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "source": f"{REPO_URL} (README.md, '{SECTION_HEADING[3:]}' tables)",
        "source_url": source_url,
        "source_sha256": hashlib.sha256(readme.encode("utf-8")).hexdigest(),
        "fetched_at": fetched_at or datetime.now(UTC).date().isoformat(),
        "note": (
            "Factual machine and ROM-set list derived from the VPMU README. VPMU is an "
            "unofficial PinMAME derivative and is not affiliated with any manufacturer; "
            "no ROMs or VPMU code are included here."
        ),
        "counts": {
            "machines": len(machines),
            "sets": sum(len(machine["entries"]) for machine in machines),
        },
        "machines": machines,
    }


def load_snapshot(path: Path | None = None) -> dict:
    target = path or SNAPSHOT_PATH
    if not target.is_file():
        raise FileNotFoundError(f"VPMU machine snapshot is missing: {target}")
    data = json.loads(target.read_text(encoding="utf-8"))
    if data.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise ValueError("Unsupported VPMU snapshot schema version")
    return data


def snapshot_machines() -> list[dict]:
    return load_snapshot()["machines"]


def find_machine(machine_id: str) -> dict:
    for machine in snapshot_machines():
        if machine["id"] == machine_id:
            return machine
    raise ValueError(f"Unknown VPMU machine: {machine_id}")
