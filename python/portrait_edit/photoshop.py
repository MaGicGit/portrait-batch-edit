"""Local Photoshop worker. Coordinates are chosen by the active visual conversation."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, PngImagePlugin

from . import layers, portrait, quality, skin
from .adobe_run import _check_image, _hash_file, _image


def geometry(size, actions):
    """Map normalized model coordinates to a small, isolated sample on the same render."""
    w, h = size
    short = min(size)
    patches = []
    for item in actions:
        x, y = (round(v * n) for v, n in zip(item["target"], size))
        sx, sy = (round(v * n) for v, n in zip(item["sample"], size))
        r = round(short * item["radius"])
        if (r < 2 or min(x, sx, w - x, w - sx, y, sy, h - y, h - sy) < 2 * r + 2
                or not 2.5 * r <= math.hypot(x - sx, y - sy) <= short * 0.1):
            raise ValueError("点修半径过小、靠近边缘或取样距离不合适，请核对显影图")
        for tx, ty, ax, ay, radius in patches:
            if min(math.hypot(x - tx, y - ty), math.hypot(sx - tx, sy - ty),
                   math.hypot(x - ax, y - ay)) < 1.5 * (r + radius):
                raise ValueError("点修范围彼此重叠或干扰了取样")
        patches.append((x, y, sx, sy, r))
    return patches


def _invoke(source, folder, size, patches, regions=(), details=()):
    if os.name != "nt":
        raise RuntimeError("本机精修需要 Windows 和 Photoshop 桌面版")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # Only pass numbers and verified paths as data. Never execute plan text or a user-supplied script.
    args = [str(shell), "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_suffix(".ps1")),
            "-SourceUri", source.as_uri(), "-FolderUri", folder.as_uri(),
            "-Width", str(size[0]), "-Height", str(size[1]),
            "-Patches", "|".join(",".join(map(str, p)) for p in patches) or "0",
            "-Regions", "|".join(",".join(map(str, r.numbers())) for r in regions) or "0",
            "-Details", "|".join(",".join(map(str, values)) for r in details for values in r.numbers()) or "0"]
    try:
        result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Photoshop 响应超时，请检查主机和本次输出目录") from exc
    if result.returncode or result.stdout.strip() != "retouched":
        raise RuntimeError(f"Photoshop 未完成精修 {result.stderr.strip()[:400]}")


def _overview(before, regions, width, guards, references):
    """Show selection placement on the unedited render, separate from the clean 1:1 crops."""
    scale = min(1, width / before.width, 960 / before.height)
    preview = before.resize((round(before.width * scale), round(before.height * scale)), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(preview)
    for poly in guards:
        outline = [(round(x*scale), round(y*scale)) for x, y in poly]
        draw.line(outline + outline[:1], width=2, fill=(102, 224, 255))
    markers = [(role[0].upper()+str(i), *(round(v*n*scale) for v, n in zip(pair[role], before.size)))
               for i, pair in enumerate(references, 1) for role in ("face", "body")]
    for region in regions:
        outline = [(round(x * scale), round(y * scale)) for x, y in region.polygon]
        draw.line(outline + outline[:1], width=4, fill=(25, 24, 33))
        draw.line(outline + outline[:1], width=2, fill=(255, 219, 103))
        cx, cy = (round(n * scale) for n in region.center)
        if any(abs(x-cx) < 30 and abs(y-cy) < 14 for _, x, y in markers):
            cy = cy-18 if cy > 26 else cy+18
        draw.text((cx, cy), f"P{region.index}", anchor="mm", fill="white", stroke_width=2, stroke_fill="black")
    for label, x, y in markers:
        draw.ellipse((x-3, y-3, x+3, y+3), fill=(255, 162, 194), outline="black")
        draw.text((x+5,y), label, anchor="lm", fill="white", stroke_width=2, stroke_fill="black")
    return preview


def _proof(before, after, patches, path, regions=(), *, details=(), guards=(), references=(),
           patch_ids=(), metrics=None):
    """Reject global changes and build a 1:1 before/after contact sheet for visual review."""
    if (before.mode == "RGBA" and before.getextrema()[3][0] != 255 or
            after.mode == "RGBA" and after.getextrema()[3][0] != 255):
        raise ValueError("透明图不适用本机精修")
    if before.mode != "RGB":
        before = before.convert("RGB")
    if after.mode != "RGB":
        after = after.convert("RGB")
    diff = ImageChops.difference(before, after)
    quality.protected(diff, guards)
    ids = patch_ids or list(range(1, len(patches)+1))
    for i, point in zip(ids, patches):
        quality.check_patch(before, after, diff, point, i)
    selections = [*regions, *details]
    comparisons = quality.compare_skin(before, after, references, selections)
    checks = [skin.check_region(before, after, diff, r, patches) for r in regions]
    local = [quality.check_detail(before, after, diff, r) for r in details]
    if metrics is not None:
        metrics.update(detail_checks=local, reference_checks=comparisons, protected_regions=len(guards))
    for x, y, _, _, r in patches:
        pad = 2 * r + 2  # Include the soft edge and pixel rounding.
        diff.paste((0, 0, 0), (x - pad, y - pad, x + pad, y + pad))
    if diff.getbbox():
        raise ValueError("Photoshop 改变了修补范围外的像素，请检查色彩设置和图层")

    side = min(320, *before.size)
    centers = [(x, y, f"P{i} Patch") for i, (x, y, *_) in zip(ids, patches)]
    centers.extend((*r.center, f"P{r.index} {r.area}") for r in selections)
    width = side * 2 + 8
    overview = _overview(before, selections, width, guards, references) if selections or guards or references else None
    offset = overview.height + 24 if overview else 0
    sheet = Image.new("RGB", (width, offset + (side + 24) * len(centers)), (32, 34, 38))
    draw = ImageDraw.Draw(sheet)
    if overview:
        draw.text((4, 4), "Lightroom    P = selection    Cyan = protected    F / B = face / body", fill="white")
        sheet.paste(overview, ((width - overview.width) // 2, 24))
    for i, (x, y, title) in enumerate(centers):
        left = max(0, min(x - side // 2, before.width - side))
        top = max(0, min(y - side // 2, before.height - side))
        box = (left, top, left + side, top + side)
        for column, (image, label) in enumerate(((before, "Lightroom"), (after, "Photoshop"))):
            ox, oy = column * (side + 8), offset + i * (side + 24)
            draw.text((ox + 4, oy + 4), f"{title}   {label}   ({x}, {y})", fill="white")
            sheet.paste(image.crop(box), (ox, oy + 24))
    with path.open("xb") as stream:
        sheet.save(stream, "PNG", icc_profile=before.info.get("icc_profile"))
    return checks


def _embed_profile(png, profile):
    """Photoshop may omit the PNG profile even when the layered file preserves it."""
    raw = png.with_name("untagged.png")
    if raw.exists():
        raise ValueError("精修输出目录已被占用")
    png.rename(raw)
    with raw.open("rb") as source, png.open("xb") as dest:
        # The verified PNG starts with the signature and the fixed-length IHDR chunk.
        # Copy all compressed pixel data unchanged, including the original bit depth.
        dest.write(source.read(33))
        PngImagePlugin.putchunk(dest, b"iCCP", b"ICC Profile\0\0", zlib.compress(profile))
        shutil.copyfileobj(source, dest)
    with Image.open(png) as check:
        if check.info.get("icc_profile") != profile:
            raise ValueError("PNG 色彩配置校验失败")
        check.verify()


def render(row, preview, actions, folder):
    source = Path(row["render_path"])
    _check_image(row)
    with Image.open(preview) as thumb:
        pw, ph = thumb.size
        if thumb.getexif().get(274) in (5, 6, 7, 8):
            pw, ph = ph, pw
    w, h = row["size"]
    if abs(w * ph - h * pw) > 2 * max(w, h):
        raise ValueError("输入预览与显影图构图比例不同，不能沿用精修坐标")
    patch_steps = [s for s in actions if s["action"] == "clone_patch"]
    skin_steps = [s for s in actions if s["action"] == "skin_retouch"]
    if not actions or any(s["action"] not in ("clone_patch", "skin_retouch", "portrait_detail", "clone_region")
                          for s in actions):
        raise ValueError("缺少可执行的本机精修动作或动作不受支持")
    patches = geometry(row["size"], patch_steps)
    with Image.open(source) as original:
        regions = skin.prepare(original, skin_steps, patches)
    details, guards = portrait.prepare(row["size"], actions, regions, patches, row.get("protect", []))
    points = [(*patch, layers.number(step, i), layers.opacity(step, "patch"))
              for i, (patch, step) in enumerate(zip(patches, patch_steps), 1)]
    _invoke(source, folder, row["size"], points, regions, details)
    _check_image(row)
    png, psd, proof = folder / "retouch.png", folder / "retouch.psd", folder / "proof.png"
    if png.resolve() != png or psd.resolve() != psd or _image(png)["size"] != row["size"]:
        raise ValueError("Photoshop 输出路径或像素尺寸异常")
    with Image.open(psd) as document:
        expected = 1 + len(patches) + sum(r.layer_count for r in regions + details)
        if document.format != "PSD" or document.size != (w, h) or document.n_frames != expected:
            raise ValueError("PSD 图层与本次精修操作不一致")
        if all("id" in step for step in actions):
            names = {layer[0].split(" ")[0] for layer in document.layers[1:]}
            if names != layers.initial(actions).keys():
                raise ValueError("PSD 图层编号与精修操作不一致")
        layered_profile = document.info.get("icc_profile")
    with Image.open(source) as before, Image.open(png) as after:
        profile, result_profile = before.info.get("icc_profile"), after.info.get("icc_profile")
        if profile and (profile != layered_profile or result_profile and profile != result_profile):
            raise ValueError("Photoshop 更改了显影图的色彩配置")
        untagged = not result_profile and "srgb" not in after.info
        metrics = {}
        checks = _proof(before, after, patches, proof, regions, details=details, guards=guards,
                        references=row.get("references", []), patch_ids=[p[5] for p in points], metrics=metrics)
    if profile and untagged:
        _embed_profile(png, profile)
    return {"sha256": _hash_file(png), "psd_sha256": _hash_file(psd), "proof_sha256": _hash_file(proof),
            "skin_checks": checks, **metrics}
