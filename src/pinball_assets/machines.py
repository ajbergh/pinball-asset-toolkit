"""Machine list for the UI: the VPMU snapshot plus curated Stern SPIKE 3 releases.

VPMU emulates Stern's SPIKE 2 system, so the VPMU README says nothing about
machines on Stern's newer SPIKE 3 platform. Those titles are tracked separately
in ``data/stern-spike3-machines.json``: a curated list that cites the Stern
Pinball release or Pinball News article stating SPIKE 3 for each title. A title
released after SPIKE 3 launched (Star Wars: Fall of the Empire, September 2025)
whose published material never names the platform is kept as
``platform_status: unconfirmed`` with a note instead of being asserted as SPIKE 3.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from pinball_assets.paths import resource_dir
from pinball_assets.vpmu import load_snapshot

STERN_SPIKE3_SCHEMA_VERSION = 1
STERN_SPIKE3_PATH = resource_dir("data") / "stern-spike3-machines.json"
PLATFORM_STATUSES = {"confirmed", "unconfirmed"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def load_stern_spike3(path: Path | None = None) -> dict:
    """Load and validate the curated Stern SPIKE 3 release list."""
    target = path or STERN_SPIKE3_PATH
    if not target.is_file():
        raise FileNotFoundError(f"Stern SPIKE 3 machine list is missing: {target}")
    data = json.loads(target.read_text(encoding="utf-8"))
    if data.get("schema_version") != STERN_SPIKE3_SCHEMA_VERSION:
        raise ValueError("Unsupported Stern SPIKE 3 machine list schema version")
    machines = data.get("machines")
    if not isinstance(machines, list) or not machines:
        raise ValueError("Stern SPIKE 3 machine list has no machines")
    seen: set[str] = set()
    dates: list[str] = []
    for machine in machines:
        machine_id = machine.get("id")
        if (not isinstance(machine_id, str) or machine_id in seen
                or not SLUG_RE.fullmatch(machine_id)):
            raise ValueError(f"Invalid or duplicate Stern SPIKE 3 machine id: {machine_id!r}")
        seen.add(machine_id)
        status = machine.get("platform_status")
        if status not in PLATFORM_STATUSES:
            raise ValueError(f"Unknown platform_status for {machine_id}: {status!r}")
        released = str(machine.get("release_date", ""))
        date.fromisoformat(released)
        dates.append(released)
        aliases = machine.get("workspace_aliases", [])
        if (not isinstance(aliases, list) or machine_id in aliases
                or len(set(aliases)) != len(aliases)
                or any(not isinstance(alias, str) or not SLUG_RE.fullmatch(alias)
                       for alias in aliases)):
            raise ValueError(f"Invalid workspace_aliases for {machine_id}")
        suggestions = machine.get("suggested_sources", [])
        if (not isinstance(suggestions, list)
                or any(not isinstance(url, str) or not url.startswith(("https://", "http://"))
                       for url in suggestions)):
            raise ValueError(f"Invalid suggested_sources for {machine_id}")
        if status == "confirmed":
            evidence = machine.get("evidence") or []
            if not evidence:
                raise ValueError(f"Confirmed SPIKE 3 machine needs evidence: {machine_id}")
            for item in evidence:
                url = str(item.get("url", ""))
                if not url.startswith(("https://", "http://")):
                    raise ValueError(f"Evidence URL must be HTTP(S) for {machine_id}")
                if "spike 3" not in str(item.get("quote", "")).casefold():
                    raise ValueError(f"Evidence quote must name SPIKE 3 for {machine_id}")
        elif not machine.get("note"):
            raise ValueError(f"Unconfirmed machine needs a note explaining why: {machine_id}")
    if dates != sorted(dates, reverse=True):
        raise ValueError("Stern SPIKE 3 machines must be ordered newest release first")
    return data


def all_machines(vpmu_snapshot: dict | None = None, stern_spike3: dict | None = None) -> list[dict]:
    """Normalised machine records for the UI: VPMU machines first, then Stern SPIKE 3."""
    snapshot = vpmu_snapshot or load_snapshot()
    curated = stern_spike3 or load_stern_spike3()
    manufacturer = curated.get("manufacturer", "Stern")
    platform = curated.get("platform", "SPIKE 3")
    machines: list[dict] = []
    seen: set[str] = set()
    for machine in snapshot["machines"]:
        machines.append({
            **machine,
            "source": "VPMU",
            "platform_status": "confirmed",
            "release_date": None,
            "game_url": None,
            "evidence": [],
            "note": None,
            "workspace_aliases": [],
            "suggested_sources": [],
        })
        seen.add(machine["id"])
    for machine in curated["machines"]:
        if machine["id"] in seen:
            raise ValueError(f"Duplicate machine id across sources: {machine['id']}")
        game_url = machine.get("game_url")
        suggestions = machine.get("suggested_sources")
        if suggestions is None:
            suggestions = [game_url] if game_url else []
        machines.append({
            "id": machine["id"],
            "title": machine["title"],
            "manufacturer": manufacturer,
            "platform": machine.get("platform", platform),
            "manufacturer_heading": manufacturer,
            "entries": [],
            "source": curated.get("source", "Stern Pinball press releases"),
            "platform_status": machine["platform_status"],
            "release_date": machine["release_date"],
            "game_url": game_url,
            "evidence": machine.get("evidence", []),
            "note": machine.get("note"),
            "workspace_aliases": list(machine.get("workspace_aliases", [])),
            "suggested_sources": list(suggestions),
        })
        seen.add(machine["id"])
    return machines


def stern_spike3_summary(curated: dict | None = None) -> dict:
    """Counts and provenance for the curated Stern SPIKE 3 list."""
    data = curated or load_stern_spike3()
    statuses = [machine["platform_status"] for machine in data["machines"]]
    return {
        "source": data.get("source", ""),
        "fetched_at": data.get("fetched_at", ""),
        "note": data.get("note", ""),
        "confirmed": statuses.count("confirmed"),
        "unconfirmed": statuses.count("unconfirmed"),
    }
