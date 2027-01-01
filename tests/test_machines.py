"""Stern SPIKE 3 release list merged into the UI machine picker."""

import json

import pytest

from pinball_assets.machines import (
    STERN_SPIKE3_SCHEMA_VERSION,
    all_machines,
    load_stern_spike3,
    stern_spike3_summary,
)
from pinball_assets.vpmu import load_snapshot, snapshot_machines


def test_bundled_stern_spike3_list_cites_its_sources():
    curated = load_stern_spike3()
    assert curated["schema_version"] == STERN_SPIKE3_SCHEMA_VERSION
    assert curated["manufacturer"] == "Stern"
    assert curated["platform"] == "SPIKE 3"
    confirmed = [m for m in curated["machines"] if m["platform_status"] == "confirmed"]
    unconfirmed = [m for m in curated["machines"] if m["platform_status"] == "unconfirmed"]
    assert len(confirmed) == 4
    assert len(unconfirmed) == 2
    for machine in confirmed:
        assert machine["evidence"]
        for item in machine["evidence"]:
            assert item["url"].startswith("https://")
            assert "spike 3" in item["quote"].casefold()
    for machine in unconfirmed:
        assert machine["note"]
        assert machine["evidence"] == []


def test_stern_spike3_covers_the_2025_2026_spike3_releases():
    curated = load_stern_spike3()
    by_id = {machine["id"]: machine for machine in curated["machines"]}
    assert set(by_id) == {
        "ac-dc-remastered",
        "fallout",
        "transformers-more-than-meets-the-eye",
        "pokemon",
        "the-walking-dead-remastered",
        "star-wars-fall-of-the-empire",
    }
    assert by_id["star-wars-fall-of-the-empire"]["release_date"] == "2025-09-02"
    assert by_id["ac-dc-remastered"]["release_date"] == "2026-10-14"
    assert {machine["platform_status"] for machine in by_id.values()} == {
        "confirmed", "unconfirmed"}
    dates = [machine["release_date"] for machine in curated["machines"]]
    assert dates == sorted(dates, reverse=True)
    assert stern_spike3_summary(curated)["confirmed"] == 4
    assert stern_spike3_summary(curated)["unconfirmed"] == 2


@pytest.mark.parametrize("patch, message", [
    ({"evidence": []}, "needs evidence"),
    ({"evidence": [{"url": "ftp://example.org", "quote": "SPIKE 3"}]}, "HTTP"),
    ({"evidence": [{"url": "https://example.org", "quote": "new platform"}]}, "SPIKE 3"),
    ({"platform_status": "maybe"}, "platform_status"),
    ({"release_date": "recently"}, "Invalid isoformat"),
    ({"workspace_aliases": ["../escape"]}, "workspace_aliases"),
    ({"workspace_aliases": ["ac-dc-remastered"]}, "workspace_aliases"),
    ({"suggested_sources": ["ftp://example.org"]}, "suggested_sources"),
    ({"id": "Bad Id"}, "machine id"),
])
def test_stern_spike3_rejects_incomplete_entries(tmp_path, patch, message):
    curated = load_stern_spike3()
    broken = {**curated, "machines": [{**curated["machines"][0], **patch}]}
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_stern_spike3(path)


def test_stern_spike3_requires_newest_first_order(tmp_path):
    curated = load_stern_spike3()
    oldest_first = {**curated, "machines": list(reversed(curated["machines"]))}
    path = tmp_path / "reversed.json"
    path.write_text(json.dumps(oldest_first), encoding="utf-8")
    with pytest.raises(ValueError, match="newest release first"):
        load_stern_spike3(path)


def test_all_machines_merges_vpmu_snapshot_and_stern_spike3():
    snapshot = load_snapshot()
    curated = load_stern_spike3()
    machines = all_machines()
    assert len(machines) == len(snapshot_machines()) + len(curated["machines"])
    ids = [machine["id"] for machine in machines]
    assert len(ids) == len(set(ids))
    vpmu_count = len(snapshot["machines"])
    vpmu = {machine["id"]: machine for machine in machines[:vpmu_count]}
    assert vpmu["godzilla"]["source"] == "VPMU"
    assert vpmu["godzilla"]["platform"] == "SPIKE 2"
    assert vpmu["godzilla"]["entries"]
    assert vpmu["godzilla"]["platform_status"] == "confirmed"
    assert vpmu["godzilla"]["release_date"] is None
    spike3 = {machine["id"]: machine for machine in machines[vpmu_count:]}
    assert spike3["ac-dc-remastered"]["manufacturer"] == "Stern"
    assert spike3["ac-dc-remastered"]["platform"] == "SPIKE 3"
    assert spike3["ac-dc-remastered"]["platform_status"] == "confirmed"
    assert spike3["ac-dc-remastered"]["release_date"] == "2026-10-14"
    assert spike3["ac-dc-remastered"]["game_url"].startswith("https://www.sternpinball.com/")
    assert spike3["ac-dc-remastered"]["source"].startswith("Stern Pinball")
    assert spike3["fallout"]["platform_status"] == "unconfirmed"
    assert spike3["fallout"]["entries"] == []
    assert spike3["fallout"]["evidence"] == []
    assert spike3["fallout"]["note"]


def test_stern_spike3_workspace_alias_and_suggested_sources():
    curated = load_stern_spike3()
    by_id = {machine["id"]: machine for machine in curated["machines"]}
    acdc = by_id["ac-dc-remastered"]
    assert acdc["workspace_aliases"] == ["stern-acdc-remastered"]
    assert acdc["suggested_sources"] == [
        "https://www.sternpinball.com/game/ac-dc-remastered/",
        "https://tiltamusements.com/ac-dc-remastered/",
    ]
    machines = {machine["id"]: machine for machine in all_machines()}
    assert machines["ac-dc-remastered"]["workspace_aliases"] == ["stern-acdc-remastered"]
    assert machines["pokemon"]["suggested_sources"] == [
        "https://www.sternpinball.com/game/pokemon/"]
    assert machines["fallout"]["suggested_sources"] == [
        "https://www.sternpinball.com/game/fallout/"]
    assert machines["fallout"]["workspace_aliases"] == ["stern-fallout"]
    assert machines["godzilla"]["workspace_aliases"] == []
    assert machines["godzilla"]["suggested_sources"] == []


def test_all_machines_rejects_duplicate_ids_across_sources():
    curated = load_stern_spike3()
    clash = {**curated, "machines": [{**curated["machines"][0], "id": "godzilla"}]}
    with pytest.raises(ValueError, match="Duplicate machine id"):
        all_machines(stern_spike3=clash)
