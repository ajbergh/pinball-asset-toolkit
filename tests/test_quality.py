"""Phase 3 quality metrics and clustering against a labelled synthetic benchmark gallery."""

import hashlib
import io
import json

import pytest
from PIL import Image, ImageDraw, ImageFilter

from pinball_assets.core import ingest
from pinball_assets.quality import (
    CONTENT_CORRELATION_THRESHOLD,
    DUPLICATE_THRESHOLD,
    analyze,
    cluster,
    dhash,
    hamming_distance,
    measure,
    write_quality,
)


def view_a(width=480, height=240):
    """Playfield-ish pattern: diagonal stripes, outlined inserts and a solid block."""
    image = Image.new("RGB", (width, height), (18, 24, 56))
    draw = ImageDraw.Draw(image)
    for x in range(0, width, 40):
        draw.line((x, 0, width - x, height), fill=(200 - x % 160, 120 + x % 100, 60), width=3)
    for i in range(6):
        draw.ellipse(
            (30 + i * 70, 40 + (i % 3) * 50, 90 + i * 70, 100 + (i % 3) * 50),
            outline=(250, 240, 30), width=4,
        )
    draw.rectangle((width // 3, height // 3, 2 * width // 3, 2 * height // 3), fill=(220, 40, 40))
    return image


def view_b(width=360, height=180):
    """Different viewpoint: bright header band plus a bold diagonal."""
    image = Image.new("RGB", (width, height), (40, 60, 20))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, height // 3), fill=(10, 200, 240))
    draw.line((0, 0, width, height), fill=(255, 255, 255), width=9)
    draw.polygon([(width // 2, height - 10), (width // 2 + 60, height - 10),
                  (width // 2 + 30, height // 2)], fill=(230, 120, 20))
    return image


def view_c(width=200, height=320):
    """Portrait third viewpoint: checker grid of insert lights."""
    image = Image.new("RGB", (width, height), (12, 12, 12))
    draw = ImageDraw.Draw(image)
    for row in range(0, height, 40):
        for col in range(0, width, 40):
            if (row // 40 + col // 40) % 2 == 0:
                draw.rectangle((col + 4, row + 4, col + 36, row + 36), fill=(240, 220, 40))
    return image


def jpeg_copy(image, quality=35):
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=quality)
    return Image.open(io.BytesIO(stream.getvalue()))


def gallery(tmp_path):
    """Label: view_a has four near-duplicate captures; view_b and view_c are unique angles."""
    source = tmp_path / "gallery"
    source.mkdir()
    base = view_a()
    full = source / "view_a_full.png"
    base.save(full)
    base.resize((240, 120), Image.Resampling.LANCZOS).save(source / "view_a_half.png")
    base.filter(ImageFilter.GaussianBlur(2)).save(source / "view_a_blurred.png")
    jpeg_copy(base).save(source / "view_a_recompressed.jpg", format="JPEG")
    view_b().save(source / "view_b.png")
    view_c().save(source / "view_c.png")
    return source, full


@pytest.fixture
def workspace(tmp_path):
    source, full = gallery(tmp_path)
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 6
    return folder, full


def test_benchmark_clusters_by_label(workspace):
    folder, _ = workspace
    result = analyze(folder)
    assert result["schema_version"] == 1
    assert result["summary"] == {
        "assets": 6, "clusters": 3, "near_duplicate_assets": 4, "representatives": 3,
    }
    assert sorted(len(c["members"]) for c in result["clusters"]) == [1, 1, 4]


def test_benchmark_label_separation():
    """Distinct views must sit farther apart than near-duplicate captures of one view."""
    base = view_a()
    blurred_small = base.resize((240, 120), Image.Resampling.LANCZOS).filter(
        ImageFilter.GaussianBlur(2))
    close = hamming_distance(dhash(base), dhash(blurred_small))
    assert close <= DUPLICATE_THRESHOLD
    for other in (view_b(), view_c()):
        assert hamming_distance(dhash(base), dhash(other)) > DUPLICATE_THRESHOLD
    assert hamming_distance(dhash(view_b()), dhash(view_c())) > DUPLICATE_THRESHOLD


def test_benchmark_selects_highest_quality_representative(workspace):
    folder, full = workspace
    result = analyze(folder)
    full_id = hashlib.sha256(full.read_bytes()).hexdigest()[:16]
    group = next(c for c in result["clusters"] if full_id in c["members"])
    assert group["representative"] == full_id
    assert (group["width"], group["height"]) == (480, 240)
    members = {entry["id"]: entry for entry in result["assets"]}
    assert members[full_id]["representative"] is True
    assert members[full_id]["duplicate_count"] == 4
    assert sum(1 for entry in result["assets"] if entry["representative"]) == 3
    peers = [members[i] for i in group["members"] if i != full_id]
    assert all(members[full_id]["sharpness"] > peer["sharpness"] for peer in peers)


def test_unique_angles_are_retained(workspace):
    folder, _ = workspace
    result = analyze(folder)
    assert len({entry["cluster"] for entry in result["assets"]}) == 3
    assert len([c for c in result["clusters"] if len(c["members"]) == 1]) == 2


def test_measure_reports_exposure_and_hash():
    metrics = measure(view_b())
    assert (metrics["width"], metrics["height"]) == (360, 180)
    assert len(metrics["dhash"]) == 16
    assert metrics["sharpness"] > 0
    assert metrics["bright_clip_fraction"] > 0  # near-white diagonal stripe
    assert 0.0 <= metrics["dark_clip_fraction"] <= 1.0


def test_threshold_controls_grouping():
    entries = [
        {"sha256": "a", "dhash": dhash(view_a())},
        {"sha256": "b", "dhash": dhash(view_a().resize((240, 120)))},
    ]
    assert len(cluster(entries, threshold=-1)) == 2
    assert len(cluster(entries, threshold=DUPLICATE_THRESHOLD)) == 1


def test_quality_output_is_deterministic(workspace):
    folder, _ = workspace
    first = write_quality(folder, analyze(folder))
    second = write_quality(folder, analyze(folder))
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    data = json.loads(first.read_text(encoding="utf-8"))
    assert data["machine"] == {"id": folder.name}
    assert data["threshold"] == DUPLICATE_THRESHOLD


def test_altered_original_is_rejected(workspace):
    folder, full = workspace
    digest = hashlib.sha256(full.read_bytes()).hexdigest()
    (folder / "originals" / f"{digest}.png").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="missing or altered"):
        analyze(folder)


def test_rank_key_prefers_resolution_over_artifact_sharpness():
    from pinball_assets.quality import rank_key

    high_res = {"width": 2500, "height": 1667, "sharpness": 900.0,
                "dark_clip_fraction": 0.0, "bright_clip_fraction": 0.0, "sha256": "a"}
    small_jpeg = {"width": 826, "height": 550, "sharpness": 2400.0,
                  "dark_clip_fraction": 0.0, "bright_clip_fraction": 0.0, "sha256": "b"}
    assert max([high_res, small_jpeg], key=rank_key) is high_res


def test_content_correlation_merges_padded_and_rescaled_copy(tmp_path):
    source = tmp_path / "gallery"
    source.mkdir()
    base = view_a(800, 400)
    padded = Image.new("RGBA", (900, 520), (0, 0, 0, 0))
    padded.paste(base.convert("RGBA"), (50, 60))
    padded.save(source / "a_transparent.png")
    white = Image.new("RGB", (520, 330), (255, 255, 255))
    white.paste(base.resize((400, 200), Image.Resampling.LANCZOS), (70, 80))
    white.save(source / "b_white.jpg", quality=92)
    view_b().save(source / "c_other.png")
    # The raw difference hashes disagree because of padding and background.
    assert hamming_distance(
        dhash(Image.open(source / "a_transparent.png")),
        dhash(Image.open(source / "b_white.jpg")),
    ) > DUPLICATE_THRESHOLD
    folder = tmp_path / "output" / "demo"
    assert ingest(folder, source) == 3
    result = analyze(folder)
    assert result["summary"] == {
        "assets": 3, "clusters": 2, "near_duplicate_assets": 2, "representatives": 2,
    }
    pair = next(c for c in result["clusters"] if len(c["members"]) == 2)
    assert (pair["width"], pair["height"]) == (900, 520)
    assert pair["merge_reason"] == "content-correlation"
    assert pair["min_content_correlation"] >= CONTENT_CORRELATION_THRESHOLD
    member_evidence = next(e for e in pair["evidence"] if e["role"] == "member")
    assert member_evidence["merge_reason"] == "content-correlation"
    assert member_evidence["dhash_distance"] > DUPLICATE_THRESHOLD
    assert member_evidence["content_correlation"] >= CONTENT_CORRELATION_THRESHOLD


def test_quality_records_merge_reason_and_correlation_evidence(workspace):
    folder, full = workspace
    result = analyze(folder)
    assert result["content_correlation_threshold"] == CONTENT_CORRELATION_THRESHOLD
    assert result["dhash_content_rejections"] == 0
    assert result["dhash_rejected_pairs"] == []
    group = next(c for c in result["clusters"] if len(c["members"]) == 4)
    assert group["merge_reason"] == "difference-hash+content-correlation"
    assert group["min_content_correlation"] >= CONTENT_CORRELATION_THRESHOLD
    assert {item["role"] for item in group["evidence"]} == {"representative", "member"}
    assert len(group["evidence"]) == 4
    for item in group["evidence"]:
        assert item["dhash_distance"] <= DUPLICATE_THRESHOLD
        if item["role"] == "member":
            assert item["merge_reason"] == "difference-hash+content-correlation"
            assert item["content_correlation"] >= CONTENT_CORRELATION_THRESHOLD
    full_id = hashlib.sha256(full.read_bytes()).hexdigest()[:16]
    member = next(entry for entry in result["assets"]
                  if entry["id"] != full_id and entry["cluster"] == group["cluster"])
    assert member["merge_reason"] == "difference-hash+content-correlation"
    assert member["dhash_distance"] <= DUPLICATE_THRESHOLD
    assert member["content_correlation"] >= CONTENT_CORRELATION_THRESHOLD
    singleton = next(c for c in result["clusters"] if len(c["members"]) == 1)
    assert singleton["merge_reason"] == "singleton"
    assert singleton["min_content_correlation"] == 1.0
    assert singleton["evidence"] == [{
        "id": singleton["representative"],
        "sha256": next(entry["sha256"] for entry in result["assets"]
                       if entry["id"] == singleton["representative"]),
        "role": "representative", "dhash_distance": 0,
        "content_correlation": 1.0, "merge_reason": "representative",
    }]


def test_dhash_match_requires_content_correlation(workspace, monkeypatch):
    from pinball_assets import quality

    folder, _ = workspace
    monkeypatch.setattr(quality, "content_correlation", lambda left, right: 0.0)
    result = quality.analyze(folder)
    # All four copies of view_a share a dHash, but none may merge without content evidence.
    assert result["summary"] == {
        "assets": 6, "clusters": 6, "near_duplicate_assets": 0, "representatives": 6,
    }
    assert result["dhash_content_rejections"] > 0
    assert len(result["dhash_rejected_pairs"]) == result["dhash_content_rejections"]
    assert all(pair["dhash_distance"] <= DUPLICATE_THRESHOLD
               and pair["content_correlation"] < CONTENT_CORRELATION_THRESHOLD
               for pair in result["dhash_rejected_pairs"])
    assert all(cluster["merge_reason"] == "singleton" for cluster in result["clusters"])
    assert all(entry["merge_reason"] == "representative" for entry in result["assets"])
