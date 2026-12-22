"""Conservative local portrait adjustments on explicitly reviewed polygons."""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import layers, skin

AREAS = {"iris": "虹膜", "sclera": "眼白", "lashes": "睫毛", "brow": "眉毛", "lips": "嘴唇",
         "teeth": "牙齿", "hair": "发束", "clothing": "衣物", "background": "背景", "face": "面部光影",
         "makeup": "妆面", "reflection": "环境反色", "skin": "皮肤细节", "flyaway": "碎发"}
LABELS = {**skin.ADJUSTMENTS, "contrast": "对比", "desaturate": "减饱和", "denoise": "降噪",
          "sharpen": "锐化", "blur": "弱化背景细节", "frequency_low": "低频均匀", "frequency_high": "高频修饰"}
ALLOWED = {
    "iris": {"light", "contrast", "sharpen"}, "sclera": {"light", "red", "warmth", "desaturate"},
    "lashes": {"sharpen"}, "brow": {"sharpen"},
    "lips": {"light", "red", "warmth", "tint", "desaturate"},
    "teeth": {"light", "warmth", "desaturate"},
    "hair": {"light", "contrast", "sharpen", "denoise"},
    "clothing": {"light", "contrast", "sharpen", "denoise", "desaturate"},
    "background": {"light", "desaturate", "denoise", "blur"},
    "face": {"light"}, "makeup": {"light", "red", "warmth", "tint", "desaturate", "denoise"},
    "reflection": {"red", "warmth", "tint", "desaturate"},
    "skin": {"denoise", "frequency_low", "frequency_high"},
}
FREQUENCY = {"frequency_low", "frequency_high"}
# Maximum fraction of image area per polygon, with tighter limits on small features.
MAX_AREA = {"iris": .004, "sclera": .004, "lashes": .004, "brow": .012, "teeth": .018,
            "lips": .025, "face": .035, "hair": .12, "clothing": .12, "background": .25}


def describe(step):
    fields = [skin.STRENGTHS[step["strength"]], AREAS[step["area"]]]
    if step["action"] == "clone_region":
        fields.append(f'邻近取样 {step["sample"]}')
    else:
        fields += [f"{label} {step['adjustments'][k]:+g}" for k, label in LABELS.items()
                   if k in step["adjustments"]]
    return " · ".join(fields)


def validate(steps):
    """Reject incompatible operations before creating any virtual copies or starting Photoshop."""
    selected = [s for s in steps if s["action"] in ("portrait_detail", "clone_region")]
    if len(selected) > 24:
        raise ValueError("每张最多 24 块人像细节选区")
    outlines = [skin._outline(s["polygon"])[0] for s in steps if s["action"] == "skin_retouch"]
    total = 0
    for step in selected:
        polygon, fraction = skin._outline(step["polygon"])
        area = step["area"]
        clone = step["action"] == "clone_region"
        limit = min(MAX_AREA.get(area, .08), .01 if clone else 1)
        total += fraction
        if fraction > limit or total > .50:
            raise ValueError("人像细节选区过大，请缩小到可确认的部位")
        if any(not skin._separate(polygon, other) for other in outlines):
            raise ValueError("人像选区不能互相重叠或与皮肤选区重叠")
        outlines.append(polygon)
        if clone:
            continue
        adj = step["adjustments"]
        if adj.keys() - ALLOWED[area]:
            raise ValueError(f"{AREAS[area]}不支持该项精修")
        if (area in ("teeth", "sclera") and
                (adj.get("warmth", 0) > 0 or adj.get("red", 0) > 0 or adj.get("light", 0) < 0)):
            raise ValueError("眼白、牙齿仅允许轻微减色和提亮")
        if area == "background" and adj.get("light", 0) > 0:
            raise ValueError("背景只允许轻压亮度")
        if "denoise" in adj and ({"sharpen", "blur", *FREQUENCY} & adj.keys()):
            raise ValueError("同一区域不能叠加降噪和锐化、模糊或分频")
        if FREQUENCY & adj.keys():
            if step["strength"] == "natural" or "face_width" not in step:
                raise ValueError("分频只用于精致或商业近景，须按短边标注 face_width")
            if "frequency_high" in adj and fraction > .006:
                raise ValueError("高频修饰只适用于很小的局部纹理瑕疵")
        elif "face_width" in step:
            raise ValueError("仅分频使用 face_width")


def pixels(points, size):
    poly, _ = skin._outline([tuple(round(v * n) for v, n in zip(p, size)) for p in points])
    if any(min(x, y, size[0]-x, size[1]-y) < 3 for x, y in poly):
        raise ValueError("人像选区贴边，请核对全尺寸显影图")
    return poly


def _square(x, y, r):
    return [(x-r, y-r), (x+r, y-r), (x+r, y+r), (x-r, y+r)]


@dataclass(frozen=True)
class Detail:
    index: int
    area: str
    polygon: list
    center: tuple
    feather: int
    effects: dict

    @property
    def layer_count(self):
        return len(self.effects)

    def numbers(self):
        for key, values in self.effects.items():
            yield (self.index, self.feather, layers.EFFECTS.index(key) + 1,
                   *values, *(n for p in self.polygon for n in p))


def _effects(step, size, inset, center):
    # Three integer arguments and one opacity per effect. Blend with the untouched base.
    strength = step["strength"]
    _, curve, color, _ = skin.PROFILES[strength]
    if step["action"] == "clone_region":
        dx, dy = (c - round(v*n) for c, v, n in zip(center, step["sample"], size))
        return {"clone": (dx, dy, 0, layers.opacity(step, "clone", 92 + 2*curve))}
    a = step["adjustments"]
    fine = step["area"] in ("iris", "sclera", "lashes", "teeth", "brow", "lips")
    result = {}
    for key in layers.parts(step):
        grade = int(a.get(key, 1))
        x, y, z, opacity = grade * curve, 0, 0, 100
        if key == "color":
            x, y, z = (int(a.get(k, 0))*factor for k, factor in
                       (("red", color), ("tint", -color), ("warmth", -color)))
            opacity = 45 if fine else 60
        elif key in ("light", "contrast"):
            opacity = 65 if fine else 90
        elif key == "desaturate":
            opacity = grade * curve * 2
        elif key == "sharpen":
            # Radius in tenths of a pixel. Do not enhance noise in flat regions.
            x = max(8, min(10 if fine else 16, round(min(size) / 500)))
            y = 14 + 3 * curve * grade
        elif key == "denoise":
            x, opacity = min(3, max(1, round(min(size) / 1800))), 6 + 2 * grade * curve
        elif key == "blur":
            x = min(12, max(1, round(min(size) * .0007 * grade)))
            if inset < 4*x:
                raise ValueError("背景选区太窄，容易在轮廓处产生光晕")
            opacity = 12 + 3 * grade * curve
        elif key in FREQUENCY:
            face = round(step["face_width"] * min(size))
            if face < 480:
                raise ValueError("面部像素不足，跳过高低频分离")
            x = min(24, max(4, round(face * .008)))
            if inset < (x * 2 if key == "frequency_low" else 5):
                raise ValueError("分频选区小于安全处理尺度")
            opacity = 4 + grade * curve if key == "frequency_low" else 2 + grade * curve // 2
        result[key] = (x, y, z, layers.opacity(step, key, opacity))
    return result


def prepare(size, actions, skin_regions, patches, protect=()):
    """Validate in pixels too. Sources and protected features must stay clear of target masks."""
    validate(actions)
    guards = [pixels(p, size) for p in protect]
    skin_polys = [r.polygon for r in skin_regions]
    patch_bounds = [_square(x, y, r*2+2) for x, y, _, _, r in patches]
    samples = [_square(sx, sy, r*2+2) for _, _, sx, sy, r in patches]
    for step in actions:
        if step["action"] == "skin_retouch" and "match" in step["adjustments"]:
            center = [round(v*n) for v, n in zip(step["adjustments"]["match"], size)]
            samples.append(_square(*center, max(2, min(20, round(min(size)*.003)))))
    if any(not skin._separate(g, p) for g in guards for p in skin_polys + patch_bounds + samples):
        raise ValueError("皮肤选区或点修与保护区相交")
    targets = skin_polys + patch_bounds
    details = []
    for i, step in enumerate(actions, 1):
        if step["action"] not in ("clone_region", "portrait_detail"):
            continue
        poly = pixels(step["polygon"], size)
        if any(not skin._separate(poly, other) for other in targets + guards + samples):
            raise ValueError("精修与邻近选区、保护区或取样相交")
        targets.append(poly)
        center = tuple(round(sum(axis)/len(axis)) for axis in zip(*poly))
        inset = min(skin._cross(a, b, center) / math.dist(a, b) for a, b in skin._edges(poly))
        if inset < 3:
            raise ValueError("选区太窄，不能安全羽化")
        effects = _effects(step, size, inset, center)
        if "clone" in effects:
            dx, dy, _, _ = effects["clone"]
            source = [(x-dx, y-dy) for x, y in poly]
            if (math.hypot(dx, dy) > min(size) * .12 or
                    any(min(x, y, size[0]-x, size[1]-y) < 3 for x, y in source) or
                    any(not skin._separate(source, p) for p in targets + guards + samples)):
                raise ValueError("仿制取样越界、太远或与其他区域相交")
            samples.append(source)
        details.append(Detail(layers.number(step, i), step["area"], poly, center,
                              min(60, max(1, round(.10 * inset))), effects))
    return details, guards
