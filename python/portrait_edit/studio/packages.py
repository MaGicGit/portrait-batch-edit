"""Publish verified, separate renditions together. No new composition is inferred on export."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .. import adobe_run, delivery
from ..formats import load_json
from .versions import Project


PRESETS = {
    "hd": ("高清", "original", None, "jpeg", 97, "full"),
    "moments": ("朋友圈", "social", 2048, "jpeg", 90, "full"),
    "redbook": ("小红书", "social", 1920, "jpeg", 92, "4:5"),
    "avatar": ("头像", "social", 1200, "jpeg", 93, "1:1"),
    "print": ("打印", "print", None, "tiff", None, "full"),
    "proof": ("水印看样", "social", 1600, "jpeg", 88, "full"),
}


def mark(image, text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 64 or not text.isprintable():
        raise ValueError("水印应为 1～64 个可打印字符")
    size = max(8, min(image.size)//22)
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    font = None
    for name in ("msyh.ttc", "NotoSansCJK-Regular.ttc", "DejaVuSans.ttf"):
        try:
            if name == "DejaVuSans.ttf" and not text.isascii():
                break
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            continue
    if font is None:
        if not text.isascii():
            raise ValueError("当前系统缺少中文水印字体，请安装微软雅黑或使用英文")
        font = ImageFont.load_default()
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    if r-l > image.width*.9 and hasattr(font, "font_variant"):
        font = font.font_variant(size=max(6, int(size*image.width*.9/(r-l))))
        l, t, r, b = draw.textbbox((0, 0), text, font=font)
    if r-l > image.width or b-t > image.height:
        raise ValueError("图片太小或水印过长")
    center = ((image.width-l-r)//2, (image.height-t-b)//2)
    draw.text(center, text, (255, 255, 255, 150), font=font, stroke_width=1, stroke_fill=(0, 0, 0, 85))
    output = Image.alpha_composite(image.convert("RGBA"), layer).convert(image.mode)
    output.info = image.info.copy()
    return output


def pack(job, run, *, preset=(), destination=None, watermark="PROOF", include_adobe=False, lightroom_only=False):
    project = Project(job)
    names = list(preset or PRESETS)
    if len(names) != len(set(names)) or set(names) - PRESETS.keys():
        raise ValueError("请指定不重复的交付用途")
    if "proof" in names and (not isinstance(watermark, str) or not watermark.strip()):
        raise ValueError("水印看样必须指定非空的水印文字")
    if lightroom_only and include_adobe:
        raise ValueError("请选择单一交付来源")
    root = Path(destination).expanduser().resolve() if destination else project.job / "final"
    with adobe_run.render_session(project.job, run, require_batch=True) as (steps, _, renders, _):
        rows = {r["uuid"]: r for r in renders}
        for name in names:
            label, profile, limit, fmt, quality, ratio = PRESETS[name]
            settings = delivery.output_settings(fmt, quality, profile=profile, long_edge=limit)
            try:
                list(delivery._outputs(steps, rows, settings, ratio=ratio))
            except ValueError as exc:
                raise ValueError(f"{label} 规格不可用 · {exc}") from exc
    folder = adobe_run._allocate(root, "package")
    staging = folder / "sets.partial"
    result, baseline = {}, None
    for name in names:
        label, profile, limit, fmt, quality, ratio = PRESETS[name]
        settings = delivery.output_settings(fmt, quality, staging / name, profile=profile, long_edge=limit)
        response = delivery.export_final(project.job, run, settings, include_adobe=include_adobe,
                                         lightroom_only=lightroom_only, ratio=ratio,
                                         watermark=watermark if name == "proof" else None)
        files = load_json(response["manifest"])["photos"]
        versions = {p["uuid"]: p["input_sha256"] for p in files}
        if response["review_revision"] != project.revision or (baseline and baseline != versions):
            raise ValueError("交付期间采用版本变化，未发布套装")
        baseline = versions
        result[name] = dict(label=label, ratio=ratio, count=len(files),
                            manifest=str(Path(response["manifest"]).relative_to(staging)))
    project.check_inputs()
    adobe_run._write(folder / "package.json.partial", dict(run=run, sets=result, revision=project.revision))
    ready = staging.rename(folder / "sets")
    (folder / "package.json.partial").rename(folder / "package.json")
    return dict(status="delivered", directory=str(ready), sets=result, file_count=sum(r["count"] for r in result.values()))
