"""Versioned interchange manifests for VPX-MCP and schema self-checks.

These manifests aggregate existing workspace metadata; they never invent data.
Normalized coordinates are relative to the operator-supplied target size, and
physical playfield dimensions stay explicitly unverified until measured.
"""

from __future__ import annotations

import json
from pathlib import Path

from pinball_assets.geometry import multiply, project
from pinball_assets.paths import resource_dir

ASSET_MANIFEST_VERSION = 1
PLAYFIELD_MAP_VERSION = 1
SCHEMA_DIR = resource_dir("schemas")
SCHEMA_FILES = {
    "asset-manifest": "asset-manifest.v1.schema.json",
    "playfield-map": "playfield-map.v1.schema.json",
    "discovery-catalog": "discovery-catalog.v1.schema.json",
}
TYPE_CHECKS = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _machine_summary(machine: dict) -> dict:
    keys = ("id", "name", "manufacturer", "year", "editions", "aliases")
    return {key: machine[key] for key in keys if key in machine}


def _quality_index(quality: dict | None) -> dict:
    if not quality:
        return {}
    return {entry["id"]: entry for entry in quality.get("assets", [])}


def asset_manifest(folder: Path, config: dict) -> dict:
    metadata = folder / "metadata"
    assets = _read(metadata / "assets.json") or []
    quality = _quality_index(_read(metadata / "quality.json"))
    rectification = _read(metadata / "rectification.json")
    rectified = {entry["id"]: entry for entry in (rectification or {}).get("assets", [])
                 if entry.get("status") == "rectified"}
    parts = (_read(metadata / "parts.json") or {}).get("regions", [])
    entries = []
    for asset in sorted(assets, key=lambda item: item["sha256"]):
        metrics = quality.get(asset["id"])
        entry = {
            "id": asset["id"],
            "sha256": asset["sha256"],
            "original": asset["original"],
            "width": asset["width"],
            "height": asset["height"],
            "acquired_at": asset.get("acquired_at"),
            "edition": asset.get("edition", "unverified"),
            "license": asset.get("license", "unknown"),
            "processed": asset.get("processed"),
            "provenance": {
                "local_source_count": len(asset.get("source_paths", [])),
                "source_urls": asset.get("source_urls", []),
            },
            "rectified": None,
            "quality": None,
            "parts": [],
        }
        if asset["id"] in rectified:
            record = rectified[asset["id"]]
            entry["rectified"] = {
                "output": record["output"],
                "matrix": record["matrix"],
                "target_size": record["target_size"],
                "landmarks": record["landmarks"],
                "reprojection_error_px": record["reprojection_error_px"],
            }
        if metrics:
            entry["quality"] = {
                "dhash": metrics["dhash"],
                "sharpness": metrics["sharpness"],
                "dark_clip_fraction": metrics["dark_clip_fraction"],
                "bright_clip_fraction": metrics["bright_clip_fraction"],
                "cluster": metrics["cluster"],
                "representative": metrics["representative"],
            }
        for region in parts:
            if region.get("asset") != asset["id"] or region.get("status") != "exported":
                continue
            entry["parts"].append({
                "category": region["category"],
                "label": region.get("label"),
                "edition": region.get("edition"),
                "applicability": region.get("applicability"),
                "output": region.get("output"),
                "quality": region.get("quality"),
            })
        entries.append(entry)
    return {
        "schema_version": ASSET_MANIFEST_VERSION,
        "kind": "asset-manifest",
        "generator": "pinball-asset-toolkit",
        "machine": _machine_summary(config["machine"]),
        "summary": {"assets": len(entries)},
        "assets": entries,
    }


def _normalized_scale(target_size) -> list[list[float]]:
    width, height = target_size
    return [[1 / width, 0.0, 0.0], [0.0, 1 / height, 0.0], [0.0, 0.0, 1.0]]


def _round_matrix(matrix) -> list[list[float]]:
    return [[round(float(value), 9) for value in row] for row in matrix]


def playfield_map(folder: Path, config: dict) -> dict:
    metadata = folder / "metadata"
    rectification = _read(metadata / "rectification.json") or {}
    transforms = {}
    registry = []
    for record in rectification.get("assets", []):
        if record.get("status") != "rectified":
            continue
        scale = _normalized_scale(record["target_size"])
        combined = multiply(scale, record["matrix"])
        transforms[record["id"]] = (record["matrix"], scale, combined)
        registry.append({
            "asset": record["id"],
            "target_size": record["target_size"],
            "source_landmarks": record["landmarks"],
            "source_to_rectified": record["matrix"],
            "rectified_to_normalized": scale,
            "source_to_normalized": _round_matrix(combined),
            "reprojection_error_px": record["reprojection_error_px"],
        })
    placements = []
    for region in (_read(metadata / "parts.json") or {}).get("regions", []):
        if region.get("status") != "exported":
            continue
        placement = {
            "asset": region["asset"],
            "category": region["category"],
            "label": region.get("label"),
            "edition": region.get("edition"),
            "applicability": region.get("applicability"),
            "source": region.get("source", "original"),
            "uncertainty": "operator-annotation",
            "normalized_polygon": None,
            "unmapped_reason": None,
        }
        entry = transforms.get(region["asset"])
        if entry is None:
            placement["unmapped_reason"] = "asset has no rectification transform"
        elif placement["source"] == "rectified":
            scale = entry[1]
            placement["normalized_polygon"] = [
                [round(project(scale, point)[0], 9), round(project(scale, point)[1], 9)]
                for point in region["polygon"]
            ]
        else:
            combined = entry[2]
            placement["normalized_polygon"] = [
                [round(project(combined, point)[0], 9), round(project(combined, point)[1], 9)]
                for point in region["polygon"]
            ]
        placements.append(placement)
    return {
        "schema_version": PLAYFIELD_MAP_VERSION,
        "kind": "playfield-map",
        "generator": "pinball-asset-toolkit",
        "machine": _machine_summary(config["machine"]),
        "space": {"name": "normalized", "range": [0, 1], "origin": "top-left"},
        "dimensions_verified": False,
        "dimensions_note": (
            "No physical playfield dimensions are measured or assumed; normalized coordinates "
            "are relative to the operator-supplied target size."
        ),
        "summary": {"transforms": len(registry), "placements": len(placements),
                    "unmapped_placements": sum(1 for p in placements
                                               if p["normalized_polygon"] is None)},
        "transforms": registry,
        "placements": placements,
    }


def load_schema(kind: str) -> dict:
    return json.loads((SCHEMA_DIR / SCHEMA_FILES[kind]).read_text(encoding="utf-8"))


def _check(schema: dict, value, path: str) -> None:
    expected = schema.get("type")
    if expected is not None:
        kinds = expected if isinstance(expected, list) else [expected]
        allowed = tuple(TYPE_CHECKS[kind] for kind in kinds if kind in TYPE_CHECKS)
        if kinds == ["integer"] and isinstance(value, bool):
            raise ValueError(f"{path}: expected integer, found boolean")
        if kinds == ["boolean"] and not isinstance(value, bool):
            raise ValueError(f"{path}: expected boolean")
        if not isinstance(value, allowed):
            raise ValueError(f"{path}: expected {kinds}, found {type(value).__name__}")
    if "const" in schema and value != schema["const"]:
        raise ValueError(f"{path}: expected constant {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path}: value {value!r} is not one of {schema['enum']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise ValueError(f"{path}: {value} below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ValueError(f"{path}: {value} above maximum {schema['maximum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise ValueError(f"{path}: string shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise ValueError(f"{path}: string longer than {schema['maxLength']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                raise ValueError(f"{path}: missing required property {key}")
        properties = schema.get("properties", {})
        for key, child in value.items():
            if key in properties:
                _check(properties[key], child, f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                raise ValueError(f"{path}: unexpected property {key}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise ValueError(f"{path}: fewer than {schema['minItems']} items")
        if "items" in schema:
            for index, child in enumerate(value):
                _check(schema["items"], child, f"{path}[{index}]")


def validate_instance(kind: str, instance: dict) -> None:
    """Raise ValueError when ``instance`` does not satisfy the shipped schema."""
    _check(load_schema(kind), instance, kind)


def write_manifests(folder: Path, config: dict) -> dict:
    metadata = folder / "metadata"
    metadata.mkdir(parents=True, exist_ok=True)
    asset_data = asset_manifest(folder, config)
    map_data = playfield_map(folder, config)
    validate_instance("asset-manifest", asset_data)
    validate_instance("playfield-map", map_data)
    outputs = {}
    for kind, data in (("asset-manifest", asset_data), ("playfield-map", map_data)):
        target = metadata / f"{kind}.v{data['schema_version']}.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(target)
        outputs[kind] = target
    return outputs
