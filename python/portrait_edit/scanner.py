from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from .formats import digest, load_json, path_key

RASTER_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}
RAW_EXTS = {".arw", ".cr2", ".cr3", ".nef", ".nrw", ".raf", ".orf", ".rw2", ".dng", ".pef", ".srw"}


def _image_info(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "width": None, "height": None, "format": path.suffix.lower().lstrip("."),
        "captured_at": None
    }
    try:
        from PIL import Image, ExifTags
        with Image.open(path) as im:
            info["width"], info["height"] = im.size
            info["format"] = (im.format or path.suffix.lstrip(".")).lower()
            exif = im.getexif()
            if exif:
                if exif.get(0x0110):
                    info["camera_model"] = str(exif[0x0110]).strip()
                # Cameras normally store DateTimeOriginal and its fractions in the Exif sub-IFD.
                capture = exif.get_ifd(ExifTags.IFD.Exif)
                if lens := capture.get(0xA434) or exif.get(0xA434):
                    info["lens"] = str(lens).strip()
                dt = capture.get(0x9003) or exif.get(0x9003)
                if dt:
                    stamp = str(dt).strip()
                    fraction = str(capture.get(0x9291) or exif.get(0x9291) or "").strip()
                    if fraction.isdigit():
                        stamp += "." + fraction
                    offset = str(capture.get(0x9011) or exif.get(0x9011) or "").strip()
                    info["captured_at"] = stamp + offset
    except Exception:
        pass
    return info


def scan_folder(input_dir: str | Path, workdir: str | Path) -> Path:
    root = Path(input_dir).expanduser().resolve()
    out_dir = Path(workdir).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Input folder does not exist: {root}")
    out_dir.mkdir(parents=True, exist_ok=True)

    items = []
    nested_workdir = out_dir != root and out_dir.is_relative_to(root)
    for p in sorted(root.rglob("*")):
        if not p.is_file() or (nested_workdir and p.is_relative_to(out_dir)):
            continue
        ext = p.suffix.lower()
        if ext not in RASTER_EXTS and ext not in RAW_EXTS:
            continue
        info = _image_info(p) if ext in RASTER_EXTS else {
            "width": None, "height": None, "format": ext.lstrip("."), "captured_at": None
        }
        items.append({
            "id": str(len(items) + 1).zfill(5),
            "file_name": p.name,
            "source_path": str(p),
            "preview_path": str(p) if ext in RASTER_EXTS else None,
            "extension": ext,
            "file_format": ext[1:].upper(),
            "size_bytes": p.stat().st_size,
            **info,
            "preview_status": "ready" if ext in RASTER_EXTS else "needs_lightroom_preview"
        })

    manifest = {
        "schema_version": "1.0",
        "input_root": str(root),
        "photo_count": len(items),
        "photos": items
    }
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _match_selection(src: Path, rows: list[dict], selection: dict, expected: str | None) -> dict:
    stamp = digest(selection)
    targets = selection.get("photos")
    if (selection.get("schema_version") != "selection/1" or not isinstance(targets, list) or not targets
            or (expected is not None and stamp != expected)):
        raise ValueError("星级筛选名单已变化或无效")
    if any(not isinstance(p, dict) or not isinstance(p.get("id"), str)
           or not isinstance(p.get("source_path"), str) or not Path(p["source_path"]).is_absolute()
           for p in targets):
        raise ValueError("星级筛选名单缺少编号或原片完整路径")
    remaining = {path_key(p["source_path"]): p for p in targets}
    if len(remaining) != len(targets) or len({p["id"] for p in targets}) != len(targets):
        raise ValueError("星级筛选名单中有重复路径或编号")
    uuids, identifiers, catalogs = set(), set(), set()
    for row in rows:
        if row.pop("selection_digest", None) != stamp:
            raise ValueError("Lightroom 清单与星级筛选版本不一致，请检查插件版本和工作目录")
        selected = remaining.pop(path_key(row["source_path"]), None)
        if not selected or row.get("selection_id") != selected["id"]:
            raise ValueError(f"Lightroom 返回了范围外、重复或编号不匹配的原片 {row['source_path']}")
        uuid, local_id = row.get("uuid"), row.get("local_identifier")
        catalogs.add(row.get("catalog_id"))
        if (not uuid or not re.fullmatch(r"[A-Za-z0-9_-]+", uuid) or uuid in uuids
                or not local_id or local_id in identifiers or not row.get("catalog_id") or len(catalogs) != 1
                or not row.get("develop_stamp")):
            raise ValueError(f"Lightroom 返回的原片身份重复、不完整或目录不一致 {row['source_path']}")
        uuids.add(uuid)
        identifiers.add(local_id)
        preview = src.parent / "previews" / f"photo_{uuid}.jpg"
        if not preview.is_file() or path_key(row.get("preview_path") or "") != path_key(str(preview)):
            raise ValueError(f"Lightroom 预览缺失或与原片不匹配 {row['source_path']}")
        row["culling"] = {k: v for k, v in selected.items() if k != "source_path"}
    if remaining:
        raise ValueError("Lightroom 未返回部分原片\n" + "\n".join(p["source_path"] for p in remaining.values()))
    return {k: v for k, v in selection.items() if k != "photos"}


def read_lightroom_manifest(src: Path, expected_selection: str | None = None) -> dict:
    """Check the handoff both on export and on later scan/resume."""
    with src.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        header = reader.fieldnames or []
        if len(set(header)) != len(header) or not {"source_path", "preview_path"} <= set(header):
            raise ValueError(f"Invalid Lightroom manifest header: {src}")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"Lightroom 清单字段数量不符 {src}")
    manifest = {"schema_version": "1.0", "source_manifest": str(src), "photo_count": len(rows), "photos": []}
    selection_file = src.with_name("selection.json")
    if expected_selection or "selection_digest" in header or "selection_id" in header or selection_file.exists():
        if not selection_file.is_file() or "selection_digest" not in header:
            raise ValueError("按星级导出的清单缺少配套 selection.json 或版本列，请检查插件版本和工作目录")
        manifest["selection"] = _match_selection(src, rows, load_json(selection_file), expected_selection)

    seen = set()
    items = manifest["photos"]
    for row in rows:
        source_path = row["source_path"]
        if not source_path or source_path.casefold() in seen:
            raise ValueError(f"Empty or duplicate Lightroom source: {source_path!r}")
        seen.add(source_path.casefold())
        preview = Path(row.get("preview_path") or "").expanduser()
        if not preview.is_absolute():
            preview = src.parent / preview
        exists = bool(row.get("preview_path")) and preview.is_file()
        items.append({
            "id": row.get("uuid") or row.get("local_identifier") or str(len(items) + 1).zfill(5),
            "local_identifier": row.get("local_identifier"),
            "uuid": row.get("uuid"),
            "catalog_id": row.get("catalog_id"),
            "develop_stamp": row.get("develop_stamp"),
            "file_format": row.get("file_format") or Path(source_path).suffix[1:].upper(),
            "file_name": row.get("file_name") or Path(source_path).name,
            "source_path": source_path,
            "preview_path": str(preview.resolve()) if exists else None,
            "extension": Path(source_path).suffix.lower(),
            "width": _safe_int(row.get("width")),
            "height": _safe_int(row.get("height")),
            "captured_at": row.get("captured_at"),
            "preview_status": "ready" if exists else "missing_preview"
        })
        if "selection" in manifest:
            items[-1]["culling"] = row["culling"]
        for name in ("camera_model", "lens"):
            if row.get(name):
                items[-1][name] = row[name]
        if "develop_stamp" in row:
            items[-1]["current_settings"] = {
                key[5:]: float(value) for key, value in row.items()
                if key.startswith("base_") and value
            }
    return manifest


def scan_lightroom_manifest(lr_manifest: str | Path, workdir: str | Path) -> Path:
    manifest = read_lightroom_manifest(Path(lr_manifest).expanduser().resolve())
    out_dir = Path(workdir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _safe_int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
