"""Geometry in the oriented, full Lightroom render. Positive angles turn clockwise."""

from __future__ import annotations

import math

from PIL import Image


def aspect(ratio, size):
    if ratio in ("original", "full"):
        return size[0] / size[1]
    left, right = ratio.split(":")
    value = float(left) / float(right)
    if not .1 <= value <= 10 or not all(p.replace(".", "").isdigit() for p in (left, right)):
        raise ValueError("自定义宽高比须在 1:10 和 10:1 之间")
    return value


def fit(ratio, size):
    """Normalized dimensions of the largest unrotated rectangle of this aspect."""
    relative = aspect(ratio, size) * size[1] / size[0]
    return min(1., relative), min(1., 1 / relative)


def rotate(point, size, angle):
    w, h = size
    rad = math.radians(angle)
    c, s = math.cos(rad), math.sin(rad)
    x, y = (point[0] - .5) * w, (point[1] - .5) * h
    return (.5 + (x*c - y*s)/w, .5 + (x*s + y*c)/h)


def corners(box):
    l, t, r, b = box
    return ((l, t), (r, t), (r, b), (l, b))


def envelope(points):
    xs, ys = zip(*points)
    return [min(xs), min(ys), max(xs), max(ys)]


def rotated(box, size, angle):
    return envelope(rotate(point, size, angle) for point in corners(box))


def contains(outer, inner, tol=1e-8):
    return (outer[0] <= inner[0]+tol and outer[1] <= inner[1]+tol and
            outer[2] >= inner[2]-tol and outer[3] >= inner[3]-tol)


def intersects(box, other):
    return min(box[2], other[2]) > max(box[0], other[0]) and min(box[3], other[3]) > max(box[1], other[1])


def straighten(guide, size):
    if not guide or guide["axis"] == "intentional":
        return 0., []
    dx, dy = ((b-a)*d for a, b, d in zip(guide["start"], guide["end"], size))
    target = 90 if guide["axis"] == "vertical" else 0
    angle = (target - math.degrees(math.atan2(dy, dx)) + 90) % 180 - 90
    if math.hypot(dx, dy) < .1 * min(size) or abs(angle) > 5:
        return 0., ["参照线过短或偏角超过 5°，保留原倾角"]
    return (round(angle, 4) if abs(angle) >= .1 else 0.), []


def rectangle(edit, ratio, size):
    w, h = fit(ratio, size)
    x, y = edit["center"]
    dx, dy = w * edit["scale"] / 2, h * edit["scale"] / 2
    return [x-dx, y-dy, x+dx, y+dy]


def regions(observation, size, angle):
    for part in observation.get("background_protect", []):
        yield "protect", "特色背景 · " + part["label"], rotated(part["box"], size, angle)
    for person in observation["subjects"]:
        for kind in ("protect", "caution"):
            for part in person.get(kind, []):
                yield kind, person["id"] + " · " + part["label"], rotated(part["box"], size, angle)
    x, y = rotate(observation["anchor"], size, angle)
    yield "protect", "视觉中心", [x, y, x, y]


def violations(observation, size, angle, box):
    errors = []
    if not contains([0, 0, 1, 1], rotated(box, size, -angle)):
        errors.append("校平后画框超出原图")
    for kind, label, area in regions(observation, size, angle):
        if not contains(box, area) and (kind == "protect" or intersects(box, area)):
            errors.append(("切入保护区 · " if kind == "protect" else "裁边穿过关节等敏感区 · ") + label)
    return errors


def pixels(size, ratio, edit, min_area=0):
    """Choose an integer crop, preserving the requested aspect to within pixel rounding."""
    w, h = size
    x, y = edit["center"]
    fw, fh = fit(ratio, size)
    width = max(1, round(w * fw * edit["scale"]))
    height = max(1, round(h * fh * edit["scale"]))
    if width*height < min_area*w*h:
        # Round outwards if rounding to nearest would cross the minimum-area boundary.
        width = min(w, math.ceil(w * fw * edit["scale"]))
        height = min(h, math.ceil(h * fh * edit["scale"]))
    if edit["angle"] == 0:
        # A downsampled preview may be one pixel wider or narrower than the actual aspect.
        left = max(0, min(w-width, round(x*w - width/2)))
        top = max(0, min(h-height, round(y*h - height/2)))
        return [left, top, left + width, top + height]
    # Rounding outwards at an angled edge can introduce a black corner.
    rad = math.radians(edit["angle"])
    c, s = math.cos(rad), abs(math.sin(rad))
    u, v = rotate((x, y), size, -edit["angle"])
    while width > 0 and height > 0:
        if (width*c + height*s <= 2*min(u, 1-u)*w + 1e-7 and
                width*s + height*c <= 2*min(v, 1-v)*h + 1e-7):
            left, top = x*w-width/2, y*h-height/2
            return [left, top, left+width, top+height]
        if width / height >= aspect(ratio, size):
            width -= 1
        else:
            height -= 1
    raise ValueError("画幅过小或校平后越界")


def quality(size, config):
    issues = []
    for edge, value, label in (("short", min(size), "短"), ("long", max(size), "长")):
        limit = config.get("min_" + edge + "_edge", 1)
        if value < limit:
            issues.append(f"{label}边 {value} px 低于要求的 {limit} px")
    return issues


def resolve(photo, ratio, size):
    """Recheck all boundaries against actual pixels, even after an accepted desktop edit."""
    plan = photo["frame_plan"]
    selected = plan["variants"][ratio]["selected"]
    if selected["blocked"]:
        raise ValueError("构图待修改 · " + "、".join(selected["blocked"]))
    w, h = size
    pw, ph = plan["preview_size"]
    if abs(pw*h - ph*w) > max(w, h) * 1.5:
        raise ValueError(f'{photo["source_path"]} · 显影与预览画幅不一致，请重新定位构图')
    edit = selected["edit"]
    box = pixels(size, ratio, edit, plan["limits"]["min_area"])
    if not edit["angle"]:
        # Keep the integer crop inside the intersection of all strong-protection constraints.
        strong = [a for kind, _, a in regions(photo["framing"], size, 0) if kind == "protect"]
        for axis, total in enumerate(size):
            length = box[axis+2] - box[axis]
            low = max(0, math.ceil(max(a[axis+2] for a in strong)*total - 1e-8) - length)
            high = min(total-length, math.floor(min(a[axis] for a in strong)*total + 1e-8))
            if low <= high:
                box[axis] = max(low, min(box[axis], high))
                box[axis+2] = box[axis] + length
    l, t, r, b = box
    actual = [l/w, t/h, r/w, b/h]
    dims = [round(r-l), round(b-t)]
    errors = violations(photo["framing"], size, edit["angle"], actual)
    area = math.prod(dims) / (w*h)
    if area < plan["limits"]["min_area"] - 1e-9:
        errors.append("实际保留面积不足")
    errors.extend(quality(dims, plan["limits"]))
    if errors:
        raise ValueError(f'{photo["source_path"]} · {ratio} · ' + "、".join(errors))
    return dict(ratio=ratio, angle=edit["angle"], box=box, size=dims, area=round(area, 6),
                choice=selected["name"])


def render(image, spec):
    """Crop once, after all full-frame retouches and before any output resampling."""
    l, t, r, b = spec["box"]
    if not spec["angle"]:
        return image.crop((l, t, r, b))
    rad = math.radians(spec["angle"])
    c, s = math.cos(rad), math.sin(rad)
    x, y = image.width / 2, image.height / 2
    matrix = (c, s, x+c*(l-x)+s*(t-y), -s, c, y-s*(l-x)+c*(t-y))
    return image.transform(tuple(spec["size"]), Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)
