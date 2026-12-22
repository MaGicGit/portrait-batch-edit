"""Measurements on explicitly indicated points, never face detection or identity matching."""
from __future__ import annotations

import colorsys
import io
import math
from statistics import median

from PIL import Image, ImageCms, ImageOps, ImageStat

from .versions import finite


def srgb(image):
    frame = ImageOps.exif_transpose(image)
    if icc := frame.info.get("icc_profile"):
        try:
            return ImageCms.profileToProfile(frame, io.BytesIO(icc), ImageCms.createProfile("sRGB"), outputMode="RGB")
        except ImageCms.PyCMSError as exc:
            raise ValueError("无法读取颜色配置，请检查嵌入的 ICC") from exc
    return frame.convert("RGB")


def point(xy):
    if not isinstance(xy, list) or len(xy) != 2 or not all(finite(v) and 0 < v < 1 for v in xy):
        raise ValueError("请给出画面内归一化的点坐标")
    return xy


def probe(frame, xy):
    x, y = (min(n-1, int(v*n)) for v, n in zip(point(xy), frame.size))
    r = max(1, min(24, round(min(frame.size) * .006)))
    sample = frame.crop((max(0, x-r), max(0, y-r), min(frame.width, x+r+1), min(frame.height, y+r+1)))
    return list(ImageStat.Stat(sample).median)


def luma(rgb):
    return round(sum(v*w for v, w in zip(rgb, (.299, .587, .114))), 2)


def chroma(rgb):
    r, g, b = rgb
    return (r - b, (r+b)/2 - g)


def hsv(rgb):
    h, s, v = colorsys.rgb_to_hsv(*(v/255 for v in rgb))
    return round(h*360) % 360, round(s*100), round(v*100)


def hue_band(rgb):
    h, s, v = hsv(rgb)
    if s < 12 or v < 10:
        return None
    return "Orange" if 12 <= h < 45 else "Yellow" if 45 <= h < 75 else "Green" if 75 <= h < 165 else None


PALETTES = {"keep": "保持原色", "complement": "互补色", "adjacent": "邻近色", "muted": "低饱和灰调"}


def palette(samples, mode):
    if mode not in PALETTES:
        raise ValueError("配色策略无效")
    offsets, notes = {}, []
    protected = {hue_band(rgb) for key, rgb in samples.items() if key in ("skin", "outfit", "jewelry")}
    # Avoid changing any sampled skin or garment, including orange when skin was not marked.
    protected.add("Orange")
    foreground = samples.get("outfit", samples.get("skin"))
    background = samples.get("background")
    if background and foreground:
        h, s, _ = hsv(foreground)
        bh = hsv(background)[0]
        if mode in ("complement", "adjacent") and s >= 12:
            goal = (h + (180 if mode == "complement" else (30 if (bh-h) % 360 < 180 else -30))) % 360
            notes.append(f"主体 {h}°，背景 {bh}°，目标参考 {goal}°")
            band = hue_band(background)
            distance = (goal - bh + 180) % 360 - 180
            if band not in protected and band and abs(distance) >= 3:
                offsets["HueAdjustment"+band] = max(-4, min(4, round(distance/3)))
            elif abs(distance) >= 3:
                notes.append("背景与保护色重合或无可用通道，单独复核背景")
    for role in ("distraction", "background"):
        if role not in samples or mode == "keep" or (role == "background" and mode != "muted"):
            continue
        band = hue_band(samples[role])
        if band and band not in protected:
            offsets["SaturationAdjustment"+band] = -6
        else:
            notes.append("干扰色与保护色重合或无可用通道，保留全局色相")
    if mode == "muted" and not background:
        notes.append("未标出背景取样点，保留全局饱和度")
    return offsets, notes, protected


def calibration(rows, reference):
    """Fit camera residuals from comparable gray patches in one light group only."""
    if not reference:
        return {}
    cameras = {}
    for row in rows:
        if (rgb := row["rgb"].get("neutral")) and row["camera"]:
            if min(rgb) < 24 or max(rgb) > 235 or max(rgb) - min(rgb) > 48:
                raise ValueError("中性取样偏色过强、受压暗或高光影响，请重新选择同光灰卡")
            cameras.setdefault(row["camera"], []).append([luma(rgb), *chroma(rgb)])
    if reference not in cameras or len(cameras) < 2:
        raise ValueError("请为基准机位和其他机位分别标明同光下同一灰卡的取样点")
    centers = {k: [median(c) for c in zip(*values)] for k, values in cameras.items()}
    y, temp, tint = centers[reference]
    def cap(v, limit):
        return max(-limit, min(limit, v))
    return {name: dict(ev=round(cap(2.2*math.log2(y/brightness), .25), 2),
                       warmth=round(cap(temp-warmth, 20), 2), tint=round(cap(tint-hue, 10), 2))
            for name, (brightness, warmth, hue) in centers.items() if name != reference}


def shifts(correction, source):
    if not correction:
        return {}
    relative = "IncrementalTemperature" in (source.get("current_settings") or {})
    return {"Exposure2012": correction["ev"],
            ("IncrementalTemperature" if relative else "Temperature"):
                round(correction["warmth"] * (.25 if relative else 12)),
            ("IncrementalTint" if relative else "Tint"): round(correction["tint"] * .4)}
