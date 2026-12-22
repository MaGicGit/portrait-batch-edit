"""Freeze local visual inputs. Only the active conversation supplies visual judgements."""

from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from .formats import digest, load_json, path_key
from .scanner import RASTER_EXTS


def _tone(frame):
    """Whole-frame sRGB measurements for comparison only, never skin or subject estimates."""
    def percentile(histogram, percent):
        total = sum(histogram)
        count = 0
        for level, frequency in enumerate(histogram):
            count += frequency
            if count * 100 >= total * percent:
                return level

    luma = frame.convert("L").histogram()
    saturation = frame.convert("HSV").getchannel("S").histogram()
    return {"luma_p10_p50_p90": [percentile(luma, p) for p in (10, 50, 90)],
            "saturation_p50": percentile(saturation, 50)}


def _reference(path, folder):
    data = path.read_bytes()
    fingerprint = hashlib.sha256(data).hexdigest()
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in {"JPEG", "PNG", "TIFF", "WEBP"} or getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"请提供单张静态参考图 {path}")
        frame = ImageOps.exif_transpose(image)
        frame.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        if "A" in frame.getbands() or "transparency" in frame.info:
            frame = frame.convert("RGBA")
            if frame.getchannel("A").getextrema()[0] != 255:
                raise ValueError(f"请先确定透明区域的底色再提供参考图 {path}")
            frame = frame.convert("RGB")
        if profile := image.info.get("icc_profile"):
            try:
                frame = ImageCms.profileToProfile(frame, io.BytesIO(profile), ImageCms.createProfile("sRGB"),
                                                  outputMode="RGB")
            except ImageCms.PyCMSError as exc:
                raise ValueError(f"参考图颜色配置无法转换，请提供 sRGB 图 {path}") from exc
        else:
            frame = frame.convert("RGB")
        frame.info.clear()
        buffer = io.BytesIO()
        frame.save(buffer, format="PNG")
    preview = buffer.getvalue()
    stamp = hashlib.sha256(preview).hexdigest()
    target = folder / (stamp + ".png")
    if target.exists():
        if target.read_bytes() != preview:
            raise ValueError(f"参考预览已变化，请核对 {target}")
    else:
        with target.open("xb") as stream:
            stream.write(preview)
    return {"source_path": str(path), "sha256": fingerprint, "preview_path": str(target), "tone": _tone(frame),
            "preview_sha256": stamp, "size": list(frame.size)}


def resolve_inputs(reference, preferences):
    from .memory import profile_summary

    memory = profile_summary(preferences) if preferences else None
    paths = []
    for value in reference:
        path = Path(value).expanduser().absolute()
        if path.is_dir():
            files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in RASTER_EXTS)
            if not files:
                raise ValueError(f"参考图目录没有可读图片 {path}")
            paths.extend(files)
        elif path.is_file() and path.suffix.lower() in RASTER_EXTS:
            paths.append(path)
        else:
            raise ValueError(f"参考图缺失或格式不支持 {path}")
    if not paths and not memory:
        raise ValueError("请指定参考图或已有的偏好档案")
    if len({path_key(str(p.resolve())) for p in paths}) != len(paths):
        raise ValueError("同一张参考图被重复指定")
    return paths, memory


def prepare(job, *, reference=(), preferences=None):
    return freeze(Path(job).expanduser().resolve(), *resolve_inputs(reference, preferences))


def freeze(job, paths, memory):
    manifest = load_json(job / "manifest.json")
    folder = job / "style"
    folder.mkdir(exist_ok=True)
    refs = {f"R{i}": _reference(path, folder) for i, path in enumerate(paths, 1)}
    inputs = {"schema_version": "style/1", "manifest_digest": digest(manifest),
              "references": refs, "memory": memory}
    key = digest(inputs)
    target = folder / (key + ".json")
    if target.exists():
        if load_json(target) != inputs:
            raise ValueError("风格输入快照不一致")
    else:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(inputs, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    return {"status": "needs_visual_match", "input_key": key, "snapshot": str(target),
            "references": refs, "memory": memory, "photo_count": len(manifest["photos"])}


def load_inputs(job, manifest, plan):
    if "style" not in plan:
        if any("style_match" in p for p in plan["photos"]):
            raise ValueError("逐张匹配缺少 style 风格输入")
        return None
    style = plan["style"]
    key = style["input_key"]
    inputs = load_json(job / "style" / (key + ".json"))
    if (digest(inputs) != key or inputs.get("schema_version") != "style/1"
            or inputs["manifest_digest"] != digest(manifest)):
        raise ValueError("风格输入与批次不一致，请重新准备参考图和偏好")
    if set(style["observations"]) != set(inputs["references"]):
        raise ValueError("必须逐张查看全部参考图并按编号填写 observations")
    for ref in inputs["references"].values():
        if hashlib.sha256(Path(ref["preview_path"]).read_bytes()).hexdigest() != ref["preview_sha256"]:
            raise ValueError("参考图预览已变化，请重新核对")
    return inputs


def compatible(source, key, base=None):
    # Perspective depends on the individual viewpoint, never on a group or style sample.
    if key in {"PerspectiveHorizontal", "PerspectiveVertical"}:
        return False
    baseline = source.get("current_settings", base or {})
    rendered = source.get("file_format", "").upper() in {"JPEG", "JPG", "TIFF", "TIF", "PNG", "PSD", "WEBP"}
    if key in {"Temperature", "Tint"} and rendered:
        return False
    if key in {"IncrementalTemperature", "IncrementalTint"} and not rendered:
        return False
    value = baseline.get(key)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def transfer(delta, limits, weight):
    """Limit a borrowed correction independently of the absolute slider limits."""
    cap = limits.get("review_delta", (limits["max"] - limits["min"]) / 4)
    return round(max(-cap, min(cap, delta)) * weight, 8)


def match(inputs, source, item, base, bounds, warnings):
    decision = item.get("style_match")
    path = source["source_path"]
    if not decision:
        raise ValueError(f"请逐张看图并填写 style_match · {path}")
    refs = decision["references"]
    memory = inputs["memory"]
    weight = decision["memory_weight"]
    if set(refs) - inputs["references"].keys() or (weight and not memory):
        raise ValueError(f"未知的参考图或偏好档案 · {path}")
    explicit = decision["delta"]
    if any(explicit.values()) and not (refs or memory):
        raise ValueError(f"调整缺少参考图或偏好依据 · {path}")
    if set(explicit) - bounds.keys():
        raise ValueError(f"风格调整包含不支持的滑块 · {path}")
    borrowed = memory["deltas"] if memory and weight else {}
    requested, trace = dict(item["global_settings"]), {}
    for name in sorted(set(explicit) | set(borrowed)):
        if name not in bounds or not compatible(source, name, base):
            warnings.append(f"{path} · {name} 缺少可比基线或白平衡类型不同，跳过风格调整")
            continue
        initial = base[name] if name in base else source["current_settings"][name]
        if name in explicit:
            change = explicit[name]
            if not math.isfinite(change):
                raise ValueError(f"风格调整必须是有限值 · {path}")
            origin = "visual"
        else:
            change = transfer(borrowed[name], bounds[name], weight)
            origin = "memory"
        if change:
            requested[name] = round(initial + change, 8)
        trace[name] = {"origin": origin, "base": initial, "delta": change}
    return requested, trace
