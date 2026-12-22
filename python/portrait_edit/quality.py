"""Pixel checks on the exact Lightroom/Photoshop pair. Visual judgement stays with Codex."""

from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from . import skin
from .layers import LayerIssue


def _mask(poly):
    xs, ys = zip(*poly)
    box = min(xs)-1, min(ys)-1, max(xs)+2, max(ys)+2
    mask = Image.new("L", (box[2]-box[0], box[3]-box[1]))
    ImageDraw.Draw(mask).polygon([(x-box[0], y-box[1]) for x, y in poly], fill=255)
    return box, mask


def protected(diff, guards):
    for poly in guards:
        box, mask = _mask(poly)
        if max(v for _, v in ImageStat.Stat(diff.crop(box), mask).extrema):
            raise ValueError("保护区像素发生变化，须复查五官和边界")


def _edge_delta(diff, mask):
    # A hard seam inside the outer contour defeats the intended inward feather.
    ring = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(3)))
    return max(ImageStat.Stat(diff, ring).mean)


def _repeated(before, after, box, sample_box, mask):
    """Screen only highly textured copies. A clean wall and a tiny dot are poor evidence."""
    source = before.crop(sample_box).convert("L")
    if min(source.size) < 12 or skin._detail(source, mask) < 8:
        return False
    def difference(image):
        residual = ImageChops.difference(image.crop(box).convert("L"), source)
        return ImageStat.Stat(residual, mask).mean[0]
    return difference(before) > 12 and difference(after) < 2


def check_patch(before, after, diff, point, index):
    x, y, sx, sy, r = point
    key = f"P{index}.patch"
    if not diff.crop((x-r, y-r, x+r, y+r)).getbbox():
        raise LayerIssue(key, "修补未改变目标像素")
    half = max(1, int(r*.55))
    box = (x-half, y-half, x+half, y+half)
    src = (sx-half, sy-half, sx+half, sy+half)
    if _repeated(before, after, box, src, None):
        raise LayerIssue(key, "点修疑似复制高对比纹理")
    pad = 2*r + 2
    box = (x-pad, y-pad, x+pad+1, y+pad+1)
    # The surrounding ring should not acquire a bright or dark halo.
    mask = Image.new("L", (2*pad+1, 2*pad+1))
    draw = ImageDraw.Draw(mask)
    for radius, color in ((pad, 255), (round(r*1.3), 0)):
        draw.ellipse((pad-radius, pad-radius, pad+radius, pad+radius), fill=color)
    if max(ImageStat.Stat(diff.crop(box), mask).mean) > 3:
        raise LayerIssue(key, "点修边缘可能出现光晕或接缝")


def check_detail(before, after, diff, region):
    box, mask = _mask(region.polygon)
    change = diff.crop(box)
    stats = ImageStat.Stat(change, mask)
    effects = region.effects

    def fail(message, *choices):
        key = next((k for k in choices if k in effects), next(iter(effects)))
        raise LayerIssue(f"P{region.index}.{key}", message)

    if max(stats.mean) < .005:
        fail("细节区域没有可核验的变化")
    old, new = (im.crop(box).convert("YCbCr") for im in (before, after))
    a, b = (ImageStat.Stat(im, mask).mean for im in (old, new))
    light, chroma = b[0]-a[0], math.dist(a[1:], b[1:])
    baseline, result = (skin._detail(im.getchannel(0), mask) for im in (old, new))
    ratio = result / baseline if baseline >= .5 else None
    edge = _edge_delta(change, mask)
    if edge > 3:
        fail("选区边缘变化过强，疑似接缝", "blur", "sharpen", "clone")
    if "clone" in effects:
        dx, dy, _, _ = effects["clone"]
        source = tuple(v-d for v, d in zip(box, (dx, dy, dx, dy)))
        core = mask.filter(ImageFilter.MinFilter(7))
        if abs(light) > 16 or chroma > 12 or (core.getbbox() and _repeated(before, after, box, source, core)):
            fail("仿制亮度、色差过大或疑似重复纹理")
    else:
        fine = region.area in ("iris", "sclera", "teeth", "lips")
        if abs(light) > (6 if fine else 12) or ("light" in effects and light * effects["light"][0] <= 0):
            fail("局部明暗方向异常或过亮", "light", "contrast")
        if chroma > (8 if fine else 14):
            fail("局部色度变化过大", "color", "desaturate")
        if max(v for _, v in stats.extrema) > (84 if region.area == "background" else 48):
            fail("局部峰值过强，检查光晕", "sharpen", "blur", "contrast")
        if ratio is None and effects.keys() & {"denoise", "sharpen", "frequency_high", "frequency_low"}:
            fail("缺少可判断的细节", "denoise", "sharpen", "frequency_high", "frequency_low")
        if ratio is not None:
            if ratio > 1.45:
                fail("过度锐化或光晕风险", "sharpen", "contrast")
            if ratio < (.42 if "blur" in effects else .8):
                fail("局部纹理损失或模糊过强", "frequency_high", "denoise", "blur", "frequency_low")
    diff.paste((0, 0, 0), box, mask.filter(ImageFilter.MaxFilter(3)))
    return {"id": f"P{region.index}", "area": region.area, "light_delta": round(light, 2),
            "color_delta": round(chroma, 2), "edge_delta": round(edge, 2),
            "detail_ratio": round(ratio, 3) if ratio is not None else None}


def compare_skin(before, after, references, regions):
    """Compare changes in a person's face/body difference, never an absolute skin target."""
    results = []
    radius = max(2, min(16, round(min(before.size) * .002)))
    for pair in references:
        changes = []
        for label in ("face", "body"):
            x, y = (round(v*n) for v, n in zip(pair[label], before.size))
            if min(x, y, before.width-x, before.height-y) <= radius:
                raise ValueError("脸颈参照点过于靠边")
            box = (x-radius, y-radius, x+radius+1, y+radius+1)
            old, new = (ImageStat.Stat(im.crop(box).convert("YCbCr")).median for im in (before, after))
            changes.append((new[0]-old[0], x, y, new[0]-math.dist(new[1:], (128, 128)),
                            old[0]-math.dist(old[1:], (128, 128))))
        delta = changes[0][0] - changes[1][0]
        white = changes[0][3] - changes[0][4] - changes[1][3] + changes[1][4]
        if delta > 5 or white > 9:
            for _, x, y, *_ in sorted(changes, key=lambda c: -abs(c[0])):
                for r in regions:
                    if all(skin._cross(a, b, (x, y)) >= 0 for a, b in skin._edges(r.polygon)):
                        keys = r.effects if hasattr(r, "effects") else {
                            k for k, v in (("light", r.light), ("color", r.match or any(r.balance))) if v}
                        for key in ("light", "desaturate", "color"):
                            if key in keys:
                                raise LayerIssue(f"P{r.index}.{key}", "脸相对颈肩或手臂变白过多")
            raise ValueError("脸与身体的亮度差异扩大，需复查取样和边界")
        results.append({"face_body_light_change": delta, "whitening_change": round(white, 2)})
    return results
