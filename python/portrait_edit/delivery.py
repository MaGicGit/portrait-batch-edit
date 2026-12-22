"""Encode verified Lightroom or reviewed Adobe renders without touching the source photos."""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from pathlib import Path

from PIL import Image, ImageFilter, features

from . import frame_geometry, framing, optics
from .adobe_run import _allocate, _hash_file, delivery_sources
from .photoshop_run import enabled_for, use_results

EXTENSIONS = {"jpeg": "jpg", "png": "png", "tiff": "tif", "webp": "webp"}
ALIASES = {"jpg": "jpeg", "tif": "tiff"}


def output_settings(file_format=None, quality=None, destination=None, *, defaults=None, profile=None, long_edge=None):
    saved = {} if defaults is None else defaults
    if profile is None:
        profile = saved.get("profile", "original")
        if long_edge is None:
            long_edge = saved.get("long_edge")
    if profile not in ("original", "social", "print"):
        raise ValueError("未知输出用途")
    if long_edge is None and profile == "social":
        long_edge = 2048
    if long_edge is not None and (type(long_edge) is not int or not 256 <= long_edge <= 30000):
        raise ValueError("输出长边须为 256～30000 像素")
    if file_format is None:
        file_format = saved.get("format", "jpeg")
    if not isinstance(file_format, str):
        raise ValueError("成片格式无效")
    fmt = file_format.lower()
    fmt = ALIASES.get(fmt, fmt)
    if fmt not in EXTENSIONS:
        raise ValueError("请选择 JPEG、PNG、TIFF 或 WebP")
    if quality is None and fmt == saved.get("format") and profile == saved.get("profile", "original"):
        quality = saved["quality"]
    if fmt in ("jpeg", "webp"):
        if quality is None:
            quality = {"social": 90, "print": 97, "original": 92}[profile]
        if type(quality) is not int or not 1 <= quality <= 100:
            raise ValueError("JPEG 和 WebP 质量须为 1～100 的整数")
    elif quality is not None:
        raise ValueError("PNG 和 TIFF 使用无损压缩，请省略 --quality")
    codec = {"jpeg": "jpg", "webp": "webp", "tiff": "libtiff"}.get(fmt)
    if codec and not features.check(codec):
        raise ValueError(f"当前 Pillow 缺少 {fmt.upper()} 编码支持")
    if destination is None:
        destination = saved.get("destination")
    if destination is not None:
        if not str(destination).strip():
            raise ValueError("请指定有效的成片目录")
        parent = Path(destination).expanduser().resolve()
        if parent.exists() and not parent.is_dir():
            raise ValueError(f"成片目录已被文件占用 {parent}")
        destination = str(parent)
    return {"format": fmt, "quality": quality, "destination": destination, "profile": profile, "long_edge": long_edge}


def _transcode(photo, out, fmt, quality, profile):
    options = {}
    if photo.info.get("icc_profile"):
        options["icc_profile"] = photo.info["icc_profile"]
    if profile == "print" and fmt != "webp":
        options["dpi"] = (300, 300)
    if fmt == "jpeg":
        if photo.mode == "RGBA":
            if photo.getextrema()[3][0] != 255:
                raise ValueError("成片含透明区域，请选择 PNG、TIFF 或 WebP")
            photo = photo.convert("RGB")
        options.update(quality=quality, subsampling=0)
    elif fmt == "webp":
        options.update(quality=quality)
    elif fmt == "tiff":
        options.update(compression="tiff_lzw")
    photo.save(out, format=fmt.upper(), **options)


def _output_size(original_size, limit):
    scale = min(1, limit / max(original_size)) if limit else 1
    return [max(1, round(v*scale)) for v in original_size]


def _encode(row, target, settings, frame=None, *, watermark=None):
    fmt, quality = settings["format"], settings["quality"]
    profile, limit = settings["profile"], settings["long_edge"]
    original_size = frame["size"] if frame else row["size"]
    size = _output_size(original_size, limit)
    identity = not frame or (frame["angle"] == 0 and row["size"] == original_size)
    copy = not watermark and identity and fmt == "png" and profile == "original" and size == original_size
    source = Path(row["render_path"])
    with source.open("rb") as stream, target.open("xb") as out:
        if copy:
            shutil.copyfileobj(stream, out)
        else:
            with Image.open(stream) as photo:
                if (photo.format != "PNG" or photo.mode not in ("RGB", "RGBA")
                        or getattr(photo, "is_animated", False) or list(photo.size) != row["size"]):
                    raise ValueError(f"显影图格式或尺寸异常 {source}")
                output = photo if identity else frame_geometry.render(photo, frame)
                if size != original_size:
                    output = output.resize(tuple(size), Image.Resampling.LANCZOS)
                if profile != "original":
                    radius, amount = (.6, 24) if profile == "social" else (1.1, 32)
                    sharpened = output.convert("RGB").filter(ImageFilter.UnsharpMask(radius, amount, 4))
                    if output.mode == "RGBA":
                        sharpened.putalpha(output.getchannel("A"))
                    sharpened.info.update(output.info)
                    output = sharpened
                if watermark:
                    from .studio.packages import mark
                    output = mark(output, watermark)
                _transcode(output, out, fmt, quality, profile)
    with Image.open(target) as check:
        if check.format != fmt.upper() or list(check.size) != size:
            raise ValueError(f"成片格式或尺寸与请求不符 {target}")
        check.load()
    checksum = _hash_file(target)
    if copy and checksum != row["sha256"]:
        raise ValueError(f"PNG 复制校验失败 {target}")
    return checksum, size


def _outputs(steps, sources, settings, *, ratio=None):
    for i, photo in enumerate(steps["photos"], 1):
        row = sources[photo["uuid"]]
        if not framing.delivery_enabled(steps):
            if ratio not in (None, "full"):
                raise ValueError(f"{ratio} 需要先打样并认可交付画幅")
            yield i, photo, row, None
            continue
        frames = dict(framing.selected_frames(photo))
        if ratio is not None and ratio not in frames:
            raise ValueError(f'{photo["source_path"]} · {ratio} 不在已审交付画幅中')
        for name in ([ratio] if ratio else frames):
            frame = frame_geometry.resolve(photo, name, row["size"])
            size = _output_size(frame["size"], settings["long_edge"])
            issues = frame_geometry.quality(size, photo["frame_plan"]["limits"])
            if issues:
                raise ValueError(f'{photo["source_path"]} · {name} · 输出缩放后' + "、".join(issues))
            yield i, photo, row, frame


def _filename(index, row, frame, fmt):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(row["source_path"]).stem)[:64]
    suffix = "_" + frame["ratio"].replace(":", "x") if frame else ""
    return f"{index:05d}_{stem}{suffix}.{EXTENSIONS[fmt]}"


def export_final(job: Path, run: str, settings: dict, *, include_adobe=False, lightroom_only=False,
                 ratio=None, watermark=None):
    """Publish only after every image, including each representative, has passed verification."""
    job = Path(job).expanduser().resolve()
    fmt, quality = settings["format"], settings["quality"]
    parent = Path(settings["destination"]) if settings["destination"] else job / "final"
    with delivery_sources(job, run, include_adobe=include_adobe) as (steps, sources):
        session = job / "runs" / run
        desktop = not include_adobe and not lightroom_only and enabled_for(session)
        if desktop:
            use_results(session, steps, sources)
        for row in sources.values():
            if _hash_file(Path(row["render_path"])) != row["sha256"]:
                raise ValueError(f'显影图或 Adobe 结果已更改 {row["source_path"]}')

        outputs = list(_outputs(steps, sources, settings, ratio=ratio))
        folder = _allocate(parent, "export")
        partial = folder / "photos.partial"
        partial.mkdir()
        photos = []
        for i, photo, row, frame in outputs:
            filename = _filename(i, row, frame, fmt)
            checksum, size = (_encode(row, partial / filename, settings, frame, watermark=watermark)
                              if watermark else _encode(row, partial / filename, settings, frame))
            photos.append({**{k: row[k] for k in ("source_path", "catalog_id", "uuid", "copy_uuid",
                                                   "copy_stamp", "actions")},
                           "size": size, "input_size": row["size"],
                           **{k: row[k] for k in ("lens_status", "lens_detail") if k in row},
                           **({"framing": frame} if frame else {}),
                           **({"photoshop": row["photoshop"]} if desktop else {}),
                           "representative": photo["preview"], "style_group": photo["style_group"],
                           "input_sha256": row["sha256"], "file_name": filename, "sha256": checksum})

    summary = {"schema_version": "delivery/1", "run": run, "format": fmt, "quality": quality,
               "profile": settings["profile"], "long_edge": settings["long_edge"],
               "develop_revision": steps["develop_revision"], "review_revision": steps["review_revision"],
               "photo_count": len(sources),
               "lens_review": optics.review(sources.values()),
               "lightroom_review": [dict(source_path=p["source_path"], uuid=p["uuid"], **s)
                                    for p in steps["photos"] for s in p["lightroom"] if s["action"] == "panel_review"],
               "adobe_count": sum(bool(p["actions"]) for p in sources.values()) if include_adobe else 0}
    if framing.delivery_enabled(steps):
        summary.update(file_count=len(photos), framing_revision=steps["framing_revision"],
                       omitted=framing.summary(steps)["omitted"], sequence=steps["frame_sequence"])
    if desktop:
        counts = Counter(p["photoshop"]["state"] for p in sources.values())
        summary.update(photoshop_count=counts["accepted"], photoshop_states=dict(counts))
        summary["skin_count"] = sum("skin_retouch" in p["actions"] for p in sources.values())
        summary["full_size_count"] = sum("assessment" in p["photoshop"] for p in sources.values())
        summary["revised_count"] = sum(bool(p["photoshop"].get("history")) for p in sources.values())
    if ratio:
        summary["ratio"] = ratio
    if watermark:
        summary["watermark"] = watermark
    pending = folder / "delivery.json.partial"
    with pending.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump({**summary, "photos": photos}, stream, ensure_ascii=False, sort_keys=True, indent=2)
    # Keep diagnostic files on failure. Only the final directory contains shareable photos.
    ready = partial.rename(folder / "photos")
    manifest = pending.rename(folder / "delivery.json")
    return {**summary, "status": "delivered", "directory": str(ready), "manifest": str(manifest)}
