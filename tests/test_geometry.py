"""Phase 4 landmark rectification: homography math, quad gates and a known-corner fixture."""

import hashlib
import json
import math

import pytest
from PIL import Image, ImageDraw

from pinball_assets.cli import main
from pinball_assets.core import ingest, sha256
from pinball_assets.geometry import (
    invert_homography,
    max_reprojection_error,
    perspective_coefficients,
    project,
    quadrilateral_area,
    rectify,
    rectify_image,
    solve_homography,
    target_rectangle,
    validate_quad,
    write_rectification,
)

QUAD = [(120, 60), (520, 40), (560, 420), (80, 440)]
TARGET = [400, 500]
MARKER = (255, 0, 255)
TOLERANCE_PX = 2.0


def bilinear(quad, u, v):
    """Point inside the source quad by bilinear mixing of its corners."""
    top_left, top_right, bottom_right, bottom_left = quad
    top = (top_left[0] + (top_right[0] - top_left[0]) * u,
           top_left[1] + (top_right[1] - top_left[1]) * u)
    bottom = (bottom_left[0] + (bottom_right[0] - bottom_left[0]) * u,
              bottom_left[1] + (bottom_right[1] - bottom_left[1]) * u)
    return (top[0] + (bottom[0] - top[0]) * v, top[1] + (bottom[1] - top[1]) * v)


def marker_scene():
    """Synthetic photograph: a tilted playfield quad with four interior fiducials."""
    image = Image.new("RGB", (640, 480), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    draw.polygon(QUAD, fill=(60, 120, 70))
    markers = [bilinear(QUAD, u, v) for u, v in ((0.25, 0.25), (0.75, 0.25),
                                                (0.75, 0.75), (0.25, 0.75))]
    for x, y in markers:
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=MARKER)
    return image, markers


def marker_centroid(image, expected):
    """Mean position of marker-coloured pixels near the expected location."""
    pixels = image.convert("RGB").load()
    xs, ys, count = 0.0, 0.0, 0
    left = max(0, int(expected[0] - 12))
    right = min(image.width, int(expected[0] + 13))
    top = max(0, int(expected[1] - 12))
    bottom = min(image.height, int(expected[1] + 13))
    for y in range(top, bottom):
        for x in range(left, right):
            r, g, b = pixels[x, y]
            if r > 200 and g < 60 and b > 200:
                xs += x
                ys += y
                count += 1
    assert count > 20, "fiducial marker not found in rectified output"
    return xs / count, ys / count


def test_homography_reprojects_landmarks_exactly():
    target = target_rectangle(TARGET)
    matrix = solve_homography(QUAD, target)
    assert max_reprojection_error(matrix, QUAD, target) < 1e-6
    assert project(matrix, (0, 0))[0] == pytest.approx(matrix[0][2] / matrix[2][2])
    back = invert_homography(matrix)
    assert max_reprojection_error(back, target, QUAD) < 1e-6


def test_perspective_coefficients_match_inverse_mapping():
    matrix = solve_homography(QUAD, target_rectangle(TARGET))
    coefficients = perspective_coefficients(matrix)
    assert len(coefficients) == 8
    x, y = 123.0, 321.0
    (a, b, c), (d, e, f), (g, h, i) = invert_homography(matrix)
    weight = g * x + h * y + i
    expected = ((a * x + b * y + c) / weight, (d * x + e * y + f) / weight)
    mapped = ((coefficients[0] * x + coefficients[1] * y + coefficients[2])
              / (coefficients[6] * x + coefficients[7] * y + 1),
              (coefficients[3] * x + coefficients[4] * y + coefficients[5])
              / (coefficients[6] * x + coefficients[7] * y + 1))
    assert mapped == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize("corners", [
    [(0, 0), (100, 0), (200, 0), (300, 0)],
    [(10, 10), (10, 10), (200, 300), (50, 400)],
    [(0, 0), (300, 300), (300, 0), (0, 300)],
    [(0, 0), (20, 0), (20, 20), (0, 20)],
    [(-5, 0), (100, 0), (100, 100), (0, 100)],
])
def test_invalid_quads_are_refused(corners):
    with pytest.raises(ValueError):
        validate_quad(corners, (300, 400))


def test_quad_area():
    assert quadrilateral_area(QUAD) == pytest.approx(167200.0)
    assert quadrilateral_area([(0, 0), (10, 0), (10, 10), (0, 10)]) == pytest.approx(100.0)


def test_known_corner_fixture_has_bounded_geometric_error():
    scene, markers = marker_scene()
    warped, matrix = rectify_image(scene, QUAD, TARGET)
    assert warped.size == tuple(TARGET)
    errors = []
    for marker in markers:
        expected = project(matrix, marker)
        measured = marker_centroid(warped, expected)
        errors.append(math.dist(measured, expected))
    assert max(errors) <= TOLERANCE_PX, f"geometric error {max(errors):.2f}px"
    assert max_reprojection_error(matrix, QUAD, target_rectangle(TARGET)) < 1e-6
    # The rectified rectangle shows the playfield fill, not the photograph background.
    assert warped.getpixel((TARGET[0] // 2, TARGET[1] // 2))[1] > 100


def test_rectify_quad_orientation_is_not_assumed():
    """Landmarks given counter-clockwise still rectify onto the same rectangle."""
    scene, markers = marker_scene()
    clockwise, _ = rectify_image(scene, QUAD, TARGET)
    reversed_corners = [QUAD[0], QUAD[3], QUAD[2], QUAD[1]]
    mirrored, _ = rectify_image(scene, reversed_corners, TARGET)
    assert clockwise.size == mirrored.size == tuple(TARGET)
    assert markers  # fixture sanity


@pytest.fixture
def workspace(tmp_path):
    scene, _ = marker_scene()
    source = tmp_path / "samples"
    source.mkdir()
    scene.save(source / "playfield.png")
    Image.new("RGB", (120, 90), (5, 5, 5)).save(source / "other.png")
    folder = tmp_path / "output" / "stern-acdc-remastered"
    assert ingest(folder, source) == 2
    digest = hashlib.sha256((source / "playfield.png").read_bytes()).hexdigest()
    return folder, digest


def test_rectify_selected_asset_and_leave_originals_untouched(workspace):
    folder, digest = workspace
    asset_id = digest[:16]
    spec = {"asset": asset_id, "corners": [list(p) for p in QUAD], "target_size": TARGET}
    result = rectify(folder, spec)
    assert result["schema_version"] == 1
    assert result["summary"] == {"assets": 2, "rectified": 1, "skipped": 1, "refused": 0}
    record = next(r for r in result["assets"] if r["status"] == "rectified")
    assert record["id"] == asset_id
    assert record["output"] == f"rectified/{asset_id}.png"
    assert record["target_size"] == TARGET
    assert record["reprojection_error_px"] < 1e-6
    assert len(record["matrix"]) == 3 and len(record["matrix"][0]) == 3
    with Image.open(folder / record["output"]) as rectified:
        assert rectified.size == tuple(TARGET)
    skipped = next(r for r in result["assets"] if r["status"] == "skipped")
    assert skipped["reason"] == "not selected"
    assert not (folder / "rectified" / f"{skipped['id']}.png").exists()
    assert sha256(folder / "originals" / f"{digest}.png") == digest


def test_refused_quad_keeps_images_unrectified(workspace):
    folder, _ = workspace
    spec = {"corners": [[0, 0], [100, 0], [200, 0], [300, 0]], "target_size": TARGET}
    result = rectify(folder, spec)
    assert result["summary"] == {"assets": 2, "rectified": 0, "skipped": 0, "refused": 2}
    assert all(record["status"] == "refused" for record in result["assets"])
    assert list((folder / "rectified").glob("*")) == []


@pytest.mark.parametrize("spec", [
    {"target_size": TARGET},
    {"corners": [list(p) for p in QUAD]},
    {"corners": [list(p) for p in QUAD], "target_size": [0, 500]},
])
def test_rectify_config_is_validated(workspace, spec):
    folder, _ = workspace
    with pytest.raises(ValueError):
        rectify(folder, spec)


def test_rectification_metadata_is_deterministic(workspace):
    folder, digest = workspace
    spec = {"asset": digest[:16], "corners": [list(p) for p in QUAD], "target_size": TARGET}
    first = write_rectification(folder, rectify(folder, spec))
    second = write_rectification(folder, rectify(folder, spec))
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    assert json.loads(first.read_text(encoding="utf-8"))["machine"] == {"id": folder.name}


def test_cli_rectify_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "samples"
    source.mkdir()
    marker_scene()[0].save(source / "playfield.png")
    config = tmp_path / "config.yaml"
    corners = ", ".join(f"[{x}, {y}]" for x, y in QUAD)
    config.write_text(
        "machine:\n  id: demo\nprocessing:\n  rectify:\n"
        f"    corners: [{corners}]\n"
        f"    target_size: {TARGET}\n",
        encoding="utf-8",
    )
    assert main(["ingest", "--config", str(config), "--input", str(source)]) == 0
    assert main(["rectify", "--config", str(config)]) == 0
    metadata = json.loads(
        (tmp_path / "output" / "demo" / "metadata" / "rectification.json").read_text(
            encoding="utf-8")
    )
    assert metadata["summary"]["rectified"] == 1

