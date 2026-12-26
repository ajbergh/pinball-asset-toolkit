"""VPMU machine-list snapshot: README parsing and the bundled data file."""

import pytest

from pinball_assets.vpmu import (
    build_snapshot,
    find_machine,
    load_snapshot,
    parse_supported_machines,
    slugify,
    snapshot_machines,
)

SAMPLE = """# VPMU

## Download

| a | b |
|---|---|
| Godzilla (Pro 1.16.0) | `wrong_section` |

## Supported machines

Some prose about ROM sets.

### Stern SPIKE 2

| Machine | Set |
|---|---|
| Godzilla (Pro 1.16.0) | `godzilla_116` |
| Godzilla (Limited Edition 1.17.0) | `godzilla_117h` |
| Aerosmith (Pro 1.15.0) | `aero_115` |

### Chicago Gaming

| Machine | Set |
|---|---|
| Attack From Mars (Chicago Gaming remake, 1.0) | `afmr_100` |

## Making a ROM set

| Machine | Set |
|---|---|
| Not A Machine (1.0) | `xxxx` |
"""


def test_parse_groups_editions_and_manufacturers():
    machines = parse_supported_machines(SAMPLE)
    assert [m["id"] for m in machines] == ["godzilla", "aerosmith", "attack-from-mars"]
    godzilla = machines[0]
    assert godzilla["manufacturer"] == "Stern"
    assert godzilla["platform"] == "SPIKE 2"
    assert [entry["detail"] for entry in godzilla["entries"]] == [
        "Pro 1.16.0", "Limited Edition 1.17.0"]
    assert [entry["set"] for entry in godzilla["entries"]] == ["godzilla_116", "godzilla_117h"]
    assert machines[2]["manufacturer"] == "Chicago Gaming"
    assert machines[2]["platform"] == ""
    assert machines[2]["entries"] == [
        {"detail": "Chicago Gaming remake, 1.0", "set": "afmr_100"}]


def test_parse_ignores_tables_outside_the_supported_section():
    machines = parse_supported_machines(SAMPLE)
    assert all(machine["title"] != "Not A Machine" for machine in machines)
    assert all(entry["set"] != "wrong_section"
               for machine in machines for entry in machine["entries"])


def test_parse_requires_supported_section():
    with pytest.raises(ValueError, match="Supported machines"):
        parse_supported_machines("# nothing here\n")


def test_title_without_detail_still_parses():
    text = "## Supported machines\n### Dutch Pinball\n| Machine | Set |\n|---|---|\n| Demo | `demo_1` |\n"
    machines = parse_supported_machines(text)
    assert machines == [{
        "id": "demo", "title": "Demo", "manufacturer": "Dutch Pinball", "platform": "",
        "manufacturer_heading": "Dutch Pinball", "entries": [{"detail": "", "set": "demo_1"}],
    }]


def test_build_snapshot_records_provenance():
    snapshot = build_snapshot(SAMPLE, fetched_at="2026-01-01")
    assert snapshot["schema_version"] == 1
    assert snapshot["fetched_at"] == "2026-01-01"
    assert len(snapshot["source_sha256"]) == 64
    assert snapshot["counts"] == {"machines": 3, "sets": 4}
    assert "no ROMs" in snapshot["note"]


def test_bundled_snapshot_lists_vpmu_machines():
    snapshot = load_snapshot()
    machines = snapshot_machines()
    assert snapshot["schema_version"] == 1
    assert "VPMUnleashed/vpmu" in snapshot["source"]
    assert len(snapshot["source_sha256"]) == 64
    assert snapshot["fetched_at"]
    assert snapshot["counts"]["machines"] == len(machines)
    assert snapshot["counts"]["sets"] == sum(len(machine["entries"]) for machine in machines)
    assert len(machines) >= 45
    manufacturers = {machine["manufacturer"] for machine in machines}
    assert {"Stern", "Chicago Gaming", "Spooky Pinball", "Dutch Pinball"} <= manufacturers
    assert find_machine("godzilla")["title"] == "Godzilla"
    assert len(find_machine("godzilla")["entries"]) == 6


def test_slugs_are_url_safe_and_unknown_ids_fail():
    assert slugify("Godzilla") == "godzilla"
    assert slugify("The Big Lebowski") == "the-big-lebowski"
    assert slugify("FunHouse 2.0: Rudy's Nightmare") == "funhouse-2-0-rudy-s-nightmare"
    with pytest.raises(ValueError):
        find_machine("../etc/passwd")
