"""Local Photoshop worker. Coordinates are chosen by the active visual conversation."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, PngImagePlugin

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


def _invoke(source, folder, size, patches):
    if os.name != "nt":
        raise RuntimeError("本机点修需要 Windows 和 Photoshop 桌面版")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # Only pass numbers and verified paths as data. Never execute plan text or a user-supplied script.
    args = [str(shell), "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_suffix(".ps1")),
            "-SourceUri", source.as_uri(), "-FolderUri", folder.as_uri(),
            "-Width", str(size[0]), "-Height", str(size[1]),
            "-Patches", "|".join(",".join(map(str, p)) for p in patches)]
    try:
        result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Photoshop 响应超时，请检查主机和本次输出目录") from exc
    if result.returncode or result.stdout.strip() != "retouched":
        raise RuntimeError(f"Photoshop 未完成点修 {result.stderr.strip()[:400]}")


def _proof(before, after, patches, path):
    """Reject global changes and build a 1:1 before/after contact sheet for visual review."""
    if (before.mode == "RGBA" and before.getextrema()[3][0] != 255 or
            after.mode == "RGBA" and after.getextrema()[3][0] != 255):
        raise ValueError("透明图不适用本机点修")
    if before.mode != "RGB":
        before = before.convert("RGB")
    if after.mode != "RGB":
        after = after.convert("RGB")
    diff = ImageChops.difference(before, after)
    side = min(320, *before.size)
    sheet = Image.new("RGB", (side * 2 + 8, (side + 24) * len(patches)), (32, 34, 38))
    draw = ImageDraw.Draw(sheet)
    for i, (x, y, _, _, r) in enumerate(patches):
        if not diff.crop((x - r, y - r, x + r, y + r)).getbbox():
            raise ValueError(f"第 {i + 1} 处修补未改变目标像素")
        left = max(0, min(x - side // 2, before.width - side))
        top = max(0, min(y - side // 2, before.height - side))
        box = (left, top, left + side, top + side)
        for column, (image, label) in enumerate(((before, "Lightroom"), (after, "Photoshop"))):
            ox, oy = column * (side + 8), i * (side + 24)
            draw.text((ox + 4, oy + 4), f"{i + 1}   {label}   ({x}, {y})", fill="white")
            sheet.paste(image.crop(box), (ox, oy + 24))
    for x, y, _, _, r in patches:
        pad = 2 * r + 2  # Include the soft edge and pixel rounding.
        diff.paste((0, 0, 0), (x - pad, y - pad, x + pad, y + pad))
    if diff.getbbox():
        raise ValueError("Photoshop 改变了修补范围外的像素，请检查色彩设置和图层")
    with path.open("xb") as stream:
        sheet.save(stream, "PNG")


def _embed_profile(png, profile):
    """Photoshop may omit the PNG profile even when the layered file preserves it."""
    raw = png.with_name("untagged.png")
    if raw.exists():
        raise ValueError("点修输出目录已被占用")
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
        raise ValueError("输入预览与显影图构图比例不同，不能沿用点修坐标")
    patches = geometry(row["size"], actions)
    _invoke(source, folder, row["size"], patches)
    _check_image(row)
    png, psd, proof = folder / "retouch.png", folder / "retouch.psd", folder / "proof.png"
    if png.resolve() != png or psd.resolve() != psd or _image(png)["size"] != row["size"]:
        raise ValueError("Photoshop 输出路径或像素尺寸异常")
    with Image.open(psd) as layers:
        if layers.format != "PSD" or layers.size != (w, h) or layers.n_frames < len(patches) + 1:
            raise ValueError("缺少与修补点对应的 PSD 图层")
        layered_profile = layers.info.get("icc_profile")
    with Image.open(source) as before, Image.open(png) as after:
        profile, result_profile = before.info.get("icc_profile"), after.info.get("icc_profile")
        if profile and (profile != layered_profile or result_profile and profile != result_profile):
            raise ValueError("Photoshop 更改了显影图的色彩配置")
        untagged = not result_profile and "srgb" not in after.info
        _proof(before, after, patches, proof)
    if profile and untagged:
        _embed_profile(png, profile)
    return {"sha256": _hash_file(png), "psd_sha256": _hash_file(psd), "proof_sha256": _hash_file(proof)}
