"""Bounded Photoshop recipes for skin areas identified in the current conversation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from . import layers

STRENGTHS = {"natural": "自然轻修", "refined": "精致人像", "commercial": "商业精修"}
AREAS = {"cheek": "面颊", "forehead": "额头", "nose": "鼻部", "chin": "下巴",
         "under_eye": "眼下", "smile_line": "鼻唇沟", "neck": "颈部", "shoulder": "肩部", "arm": "手臂"}
ADJUSTMENTS = {"smooth": "保纹理柔肤", "light": "明暗", "red": "红色", "warmth": "冷暖",
               "tint": "洋红", "match": "同光肤色取样"}
# Three texture opacities, then per-grade curve shift and color balance, then
# sampled-color opacity. Small linear-light changes can round to zero on 8-bit PNGs.
PROFILES = {"natural": ((8, 10, 12), 2, 4, 16), "refined": ((11, 14, 17), 3, 6, 24),
            "commercial": ((14, 19, 24), 4, 8, 32)}


def describe(action):
    settings = action["adjustments"]
    values = [f"{label} {settings[key]:+g}" if key != "match" else f"{label} {settings[key]}"
              for key, label in ADJUSTMENTS.items() if key in settings]
    return " · ".join([STRENGTHS[action["strength"]], AREAS[action["area"]], *values])


def _edges(points):
    return zip(points, points[1:] + points[:1])


def _cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _outline(points):
    # Require every other vertex on the same side of each edge. A turn-only
    # check would also admit a self-intersecting star.
    area = sum(x * v - y * u for (x, y), (u, v) in _edges(points)) / 2
    if len(set(map(tuple, points))) != len(points) or not math.isfinite(area) or not area or any(
            _cross(a, b, p) * area <= 0 for a, b in _edges(points) for p in points if p not in (a, b)):
        raise ValueError("选区须沿边界依次标出凸多边形，不能交叉、折返或重合")
    return (points if area > 0 else points[::-1]), abs(area)


def _separate(first, second):
    # Separating axis test for two counter-clockwise convex polygons.
    return any(all(_cross(a, b, p) < 0 for p in other)
               for poly, other in ((first, second), (second, first)) for a, b in _edges(poly))


def validate_regions(actions):
    if len(actions) > 12:
        raise ValueError("每张最多指定 12 块皮肤选区")
    outlines, total = [], 0
    for action in actions:
        polygon, area = _outline(action["polygon"])
        total += area
        if area > 0.08 or total > 0.20:
            raise ValueError("皮肤选区过大，请缩到确有必要的局部")
        if any(not _separate(polygon, previous) for previous in outlines):
            raise ValueError("皮肤选区不能重叠，同一处的操作请合在一起")
        if action["area"] in ("under_eye", "smile_line") and "smooth" in action["adjustments"]:
            raise ValueError("眼下和鼻唇沟只做明暗或颜色修正，保留自然褶皱")
        outlines.append(polygon)
    for action in actions:
        point = action["adjustments"].get("match")
        if point and any(all(_cross(a, b, point) >= 0 for a, b in _edges(poly)) for poly in outlines):
            raise ValueError("请从选区外同一人物的同光皮肤取样")


@dataclass(frozen=True)
class Region:
    area: str
    strength: str
    polygon: list
    center: tuple
    feather: int
    radius: int
    smooth: int
    light: int
    balance: tuple
    match: int
    sample: tuple
    index: int
    light_opacity: int
    color_opacity: int

    @property
    def layer_count(self):
        return bool(self.smooth) + bool(self.light) + bool(self.match or any(self.balance))

    def numbers(self):
        return (self.index, self.light_opacity, self.color_opacity,
                self.feather, self.radius, self.smooth, self.light, *self.balance, self.match,
                *self.sample, *(n for point in self.polygon for n in point))


def _sample(image, point, polygons, patches, center):
    x, y = (round(v * n) for v, n in zip(point, image.size))
    r = max(2, min(20, round(min(image.size) * 0.003)))
    square = [(x-r, y-r), (x+r, y-r), (x+r, y+r), (x-r, y+r)]
    if (min(x, y, image.width-x, image.height-y) <= r or
            any(not _separate(poly, square) for poly in polygons) or
            any(math.hypot(x-px, y-py) <= 2 * (r+pr) for px, py, _, _, pr in patches)):
        raise ValueError("肤色取样靠近图边或其他修补区域")

    def stats(cx, cy):
        return ImageStat.Stat(image.crop((cx-r, cy-r, cx+r+1, cy+r+1)).convert("RGB"))

    source, target = stats(x, y), stats(*center)
    if max(source.stddev) > 16 or max(abs(a-b) for a, b in zip(source.median, target.median)) > 48:
        raise ValueError("肤色取样不均匀或与目标相差过大，请复核光线和位置")
    return tuple(source.median)


def prepare(image, actions, patches):
    """Project individually reviewed areas to this exact render, never to another photo."""
    validate_regions(actions)
    polygons = []
    for item in actions:
        polygon, _ = _outline([tuple(round(n*v) for n, v in zip(image.size, p)) for p in item["polygon"]])
        if (any(min(x, y, image.width-x, image.height-y) < 3 for x, y in polygon) or
                any(not _separate(polygon, other) for other in polygons)):
            raise ValueError("显影图上的皮肤选区贴边或相互干扰")
        polygons.append(polygon)
    regions = []
    for item, polygon in zip(actions, polygons):
        settings = item["adjustments"]
        strength = item.get("strength", "natural")
        opacity, light, color, match = PROFILES[strength]
        center = tuple(round(sum(axis) / len(axis)) for axis in zip(*polygon))
        inset = min(_cross(a, b, center) / math.dist(a, b) for a, b in _edges(polygon))
        if inset < (12 if "smooth" in settings else 6):
            raise ValueError("皮肤选区太小或过窄，无法安全羽化，请保留或核对原片")
        sample = (_sample(image, settings["match"], polygons, patches, center)
                  if "match" in settings else (0, 0, 0))
        balance = tuple(int(settings.get(k, 0)) * scale for k, scale in
                        (("red", color), ("tint", -color), ("warmth", -color)))
        smooth = layers.opacity(item, "smooth", opacity[int(settings["smooth"]) - 1]) if "smooth" in settings else 0
        regions.append(Region(item["area"], strength, polygon, center, max(1, min(60, round(inset * 0.10))),
                              max(3, min(32, round(inset * 0.14))), smooth,
                              int(settings.get("light", 0)) * light, balance, match if "match" in settings else 0,
                              sample, layers.number(item, len(regions)+1), layers.opacity(item, "light"),
                              layers.opacity(item, "color", match if "match" in settings else 65)))
    return regions


def _detail(image, mask):
    fine = ImageChops.difference(image, image.filter(ImageFilter.GaussianBlur(1.2)))
    return ImageStat.Stat(fine, mask).mean[0]


def check_region(before, after, diff, region, patches):
    """Inspect the polygon, excluding intentional clone spots. Leave any stray pixels in diff."""
    def issue(part, message):
        return layers.LayerIssue(f"P{region.index}.{part}", message)

    xs, ys = zip(*region.polygon)
    left, top = min(xs)-1, min(ys)-1
    box = (left, top, max(xs)+2, max(ys)+2)
    original = before.crop(box).convert("YCbCr")
    result = after.crop(box).convert("YCbCr")
    mask = Image.new("L", original.size)
    draw = ImageDraw.Draw(mask)
    draw.polygon([(x-left, y-top) for x, y in region.polygon], fill=255)
    # The two polygon rasterizers can disagree by one edge pixel.
    allowed = mask.filter(ImageFilter.MaxFilter(3))
    for x, y, _, _, radius in patches:
        pad = 2 * radius + 2
        draw.rectangle((x-left-pad, y-top-pad, x-left+pad, y-top+pad), fill=0)
    changed = ImageStat.Stat(diff.crop(box), mask)
    if not changed.count[0] or max(changed.mean) < 0.01:
        part = "smooth" if region.smooth else "light" if region.light else "color"
        raise issue(part, "皮肤选区没有可核验的变化，请检查位置或保留显影图")
    old = ImageStat.Stat(original, mask).mean
    new = ImageStat.Stat(result, mask).mean
    light = new[0] - old[0]
    color = math.dist(old[1:], new[1:])
    if abs(light) > abs(region.light) + 2 or (region.light and light * region.light <= 0):
        raise issue("light" if region.light else "smooth" if region.smooth else "color", "皮肤亮度变化方向或幅度异常")
    if color > PROFILES[region.strength][3] * 0.6 or max(v[1] for v in changed.extrema) > 48:
        raise issue("color" if region.match or any(region.balance) else "smooth" if region.smooth else "light",
                    "皮肤偏色或局部变化过强，请减弱修色")
    if region.match:
        reference = Image.new("RGB", (1, 1), region.sample).convert("YCbCr").getpixel((0, 0))[1:]
        if math.dist(new[1:], reference) >= math.dist(old[1:], reference):
            raise issue("color", "肤色没有接近选定参照，请复核取样")
    baseline = _detail(original.getchannel(0), mask)
    detail = _detail(result.getchannel(0), mask)
    ratio = detail / baseline if baseline >= 0.5 else None
    if (ratio is None and region.smooth) or (ratio is not None and ratio < 0.8):
        raise issue("smooth" if region.smooth else "light" if region.light else "color",
                    "皮肤细节不足或纹理损失过多，不能采用柔肤结果")
    diff.paste((0, 0, 0), box, allowed)
    return {"area": region.area, "strength": region.strength, "light_delta": round(light, 2),
            "color_delta": round(color, 2), "detail_ratio": round(ratio, 3) if ratio is not None else None}
