"""Compose from the active conversation's observations. No image inference or Develop writes."""

from __future__ import annotations

import hashlib
import math
from collections import Counter, deque
from pathlib import Path

from PIL import Image

from . import frame_geometry as geo
from .formats import digest

SHOTS = {"environment": "环境", "full": "全身", "half": "半身", "close": "特写",
         "interaction": "互动", "detail": "细节"}
# Preferred fraction of the available frame, eye height and off-centre displacement.
STYLES = {"natural": ("自然纪实", .985, .34, .08), "classic": ("经典人像", .94, .33, .12),
          "emotion": ("情绪特写", .83, .37, .09), "environment": ("环境叙事", 1., .44, .14),
          "cinema": ("电影感", .95, .39, .18), "minimal": ("极简构图", .91, .38, .06),
          "editorial": ("杂志大片", .87, .31, .17), "children": ("儿童写真", .97, .36, .15)}
AUTO = {"environment": "environment", "full": "classic", "half": "classic", "close": "natural",
        "interaction": "children", "detail": "natural"}
ORIGINAL = {"center": [.5, .5], "scale": 1., "angle": 0.}
BACKGROUND_MIN_AREA = .90


def _identity(photo, obs):
    if len({s["id"] for s in obs["subjects"]}) != len(obs["subjects"]):
        raise ValueError("同一张照片的人物编号不能重复")
    boxes = [s["box"] for s in obs["subjects"]] + [e["box"] for e in obs.get("edges", [])]
    boxes += [part["box"] for part in obs.get("background_protect", [])]
    boxes += [part["box"] for s in obs["subjects"] for k in ("protect", "caution") for part in s.get(k, [])]
    if any(r-l < 1e-6 or b-t < 1e-6 for l, t, r, b in boxes):
        raise ValueError("构图区域必须按左、上、右、下提供非空矩形")
    path = Path(photo["preview_path"])
    with Image.open(path) as image:
        size = list(image.size)
        if image.getexif().get(274) in (5, 6, 7, 8):
            size.reverse()
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return size, sha.hexdigest()


def _height(obs, size, angle):
    areas = [geo.rotated(s["box"], size, angle) for s in obs["subjects"]]
    return max(b[3] for b in areas) - min(b[1] for b in areas)


def _metrics(obs, size, angle, box):
    l, t, r, b = box
    x, y = geo.rotate(obs["anchor"], size, angle)
    return {"x": round((x-l)/(r-l), 6), "y": round((y-t)/(b-t), 6),
            "height": round(_height(obs, size, angle)/(b-t), 6)}


def _direction(obs):
    return {"left": (1, 0), "right": (-1, 0), "up": (0, 1), "down": (0, -1)}.get(obs.get("lead"), (0, 0))


def _blend(goal, target, weight):
    return {k: v + (target[k]-v)*weight for k, v in goal.items()}


def _goal(obs, style, size, ratio, angle):
    _, fraction, eye, space = STYLES[style]
    dx, dy = _direction(obs)
    x, y = geo.rotate(obs["anchor"], size, angle)
    if obs["shot"] == "full":
        eye = .17
    if style == "natural":
        eye = y
    if style == "editorial" and not dx:
        x = .65 if x > .5 else .35
    elif style != "natural":
        x = .5 if style in ("classic", "minimal") else max(.33, min(.67, x))
    return {"x": .5 + dx*space if dx else x, "y": eye + dy*space,
            "height": _height(obs, size, angle) / (geo.fit(ratio, size)[1]*fraction)}


def _clamp(x, low, high):
    return max(low, min(high, x))


def _solve(obs, ratio, size, angle, goal, min_area):
    """Search scales and edge-tangent positions inside a rotation-safe rectangle."""
    w, h = size
    fw, fh = geo.fit(ratio, size)
    c, s = math.cos(math.radians(angle)), abs(math.sin(math.radians(angle)))
    safe = min(1/(c+s*h/w), 1/(c+s*w/h))
    border = (1-safe)/2
    anchor = geo.rotate(obs["anchor"], size, angle)
    edges = [geo.rotated(e["box"], size, angle) for e in obs.get("edges", [])]
    preferred = _height(obs, size, angle) / (fh*goal["height"])
    required = math.sqrt(min_area / (fw*fh))
    if required <= safe:
        # Reserve pixels for angle rounding and small preview-to-render aspect differences.
        required = min(safe, required + min(.003, 2/min(size)))
    regions = list(geo.regions(obs, size, angle))
    for include_caution in (True, False):
        bounds = geo.envelope(point for kind, _, box in regions if include_caution or kind == "protect"
                              for point in geo.corners(box))
        left, top, right, bottom = bounds
        minimum = max((right-left)/fw, (bottom-top)/fh, required)
        if minimum > safe + 1e-8 or not geo.contains([border, border, 1-border, 1-border], bounds):
            continue
        # Leave a small buffer around fingers and feet even on downsampled previews.
        pad = min(.012, max(0., (safe-minimum) * min(fw, fh) / 2))
        left, top = max(border, left-pad), max(border, top-pad)
        right, bottom = min(1-border, right+pad), min(1-border, bottom+pad)
        wanted = _clamp(preferred, minimum, safe)
        scales = {safe, wanted, minimum, max((right-left)/fw, (bottom-top)/fh, minimum)}
        scales.update(minimum + (safe-minimum)*i/20 for i in range(1, 20))
        best = None
        for scale in sorted(scales, reverse=True):
            bw, bh = fw*scale, fh*scale
            xl, xr = max(border, right-bw), min(left, 1-border-bw)
            yt, yb = max(border, bottom-bh), min(top, 1-border-bh)
            if xr+1e-10 < xl or yb+1e-10 < yt:
                continue
            x = _clamp(anchor[0]-goal["x"]*bw, xl, xr)
            y = _clamp(anchor[1]-goal["y"]*bh, yt, yb)
            positions = [(x, y)]
            for l, t, r, b in edges:
                positions.extend([(_clamp(r+.002, xl, xr), y), (_clamp(l-bw-.002, xl, xr), y),
                                  (x, _clamp(b+.002, yt, yb)), (x, _clamp(t-bh-.002, yt, yb))])
            for x0, y0 in positions:
                box = [x0, y0, x0+bw, y0+bh]
                penalty = sum(geo.intersects(box, edge) for edge in edges)*.025
                cost = ((scale-wanted)**2 + .65*((anchor[0]-x0)/bw-goal["x"])**2
                        + .65*((anchor[1]-y0)/bh-goal["y"])**2 + penalty)
                if best is None or cost < best[0]:
                    best = cost, dict(center=[round(x0+bw/2, 9), round(y0+bh/2, 9)],
                                      scale=round(scale, 9), angle=angle)
        if best:
            return best[1]
    return None


def _evaluate(obs, ratio, size, name, edit, limits, messages):
    angle = edit["angle"]
    box = geo.rectangle(edit, ratio, size)
    area = (box[2]-box[0]) * (box[3]-box[1])
    issues = geo.violations(obs, size, angle, box)
    if area + 1e-8 < limits["min_area"]:
        issues.append(f'保留面积不足 {limits["min_area"]:.0%}')
    notes = list(messages)
    if area < .7-1e-8:
        notes.append("重点复核清晰度和颗粒")
    excluded = [item["label"] for item in obs.get("edges", [])
                if not geo.intersects(geo.rotated(item["box"], size, angle), box)]
    if excluded:
        notes.append("移出画面 · " + "、".join(excluded))
    return dict(name=name, edit=edit, area=round(area, 6), box=[round(v, 9) for v in box],
                metrics=_metrics(obs, size, angle, box), notes=notes, blocked=issues)


def _candidate(obs, ratio, size, style, angle, limits, goal, messages):
    edit = _solve(obs, ratio, size, angle, goal, limits["min_area"])
    if edit is None and angle:
        messages = [*messages, "校平会损失保护区域或过多像素，保留原角度"]
        if obs.get("background_protect") and ratio == "original":
            goal = _metrics(obs, size, 0., [0, 0, 1, 1])
        edit = _solve(obs, ratio, size, 0., goal, limits["min_area"])
    if edit is None:
        edit = ORIGINAL
    return _evaluate(obs, ratio, size, STYLES[style][0], edit, limits, messages)


def _variant(obs, ratio, size, config, limits, memory, source):
    manual = obs.get("overrides", {}).get(ratio)
    keep = manual.get("keep", False) if manual else obs.get("preserve", False)
    if ratio == "full" or keep:
        choice = _evaluate(obs, "original", size, "保留原图", ORIGINAL, limits, [])
        return dict(selected=choice, alternatives=[], ratio="full", omitted=ratio not in ("original", "full"))
    angle, notes = geo.straighten(obs.get("guide"), size)
    style = obs.get("style", config.get("style", "auto"))
    if obs.get("background_protect"):
        # Favour the widest view. A tighter reference or series may not displace the scenery.
        style = "environment"
    elif style == "auto":
        style = AUTO[obs["shot"]]
    goal = _goal(obs, style, size, ratio, angle)
    if key := obs.get("reference"):
        goal = config["references"][key]
        notes.append("参考图 " + key)
    if weight := obs.get("memory_weight"):
        target = memory.get(obs["shot"], {}).get(ratio)
        if target:
            goal = _blend(goal, target, weight)
            notes.append("采用同景别构图偏好")
        else:
            notes.append("没有同景别同画幅的偏好，沿用本片判断")
    if ratio in obs.get("hand_target", {}):
        goal = obs["hand_target"][ratio]
        notes.append("按 Lightroom 手调样片匹配视觉中心与人物高度")
    if source and not manual:
        leader, target = source
        dx, dy = _direction(obs)
        px, py = _direction(leader["framing"])
        if dx and px and dx != px:
            target = dict(target, x=1-target["x"])
        if dy and py and dy != py:
            target = dict(target, y=1-target["y"])
        goal = _blend(goal, target, config.get("sync_strength", .8))
        notes.append("同步同景别构图 · " + str(leader["manifest_order"]+1).zfill(3))
    if obs.get("background_protect"):
        goal = dict(goal, height=_height(obs, size, angle) / geo.fit(ratio, size)[1])
        if ratio == "original":
            goal["x"], goal["y"] = geo.rotate(obs["anchor"], size, angle)
    choices = [_candidate(obs, ratio, size, style, angle, limits, goal, notes)]
    for alternative in ("natural", "emotion", "editorial", "environment"):
        alt = _candidate(obs, ratio, size, alternative, angle, limits,
                         _goal(obs, alternative, size, ratio, angle), [])
        if all(alt["edit"] != v["edit"] for v in choices):
            choices.append(alt)
        if len(choices) >= 3:
            break
    if manual:
        choices.insert(0, _evaluate(obs, ratio, size, "手动调整", manual, limits, []))
    return dict(selected=choices[0], alternatives=choices[1:], ratio=ratio, omitted=False)


def _series(photo):
    obs = photo["framing"]
    return (photo["style_group"], obs.get("series"), obs["shot"])


def _sequence(photos, config):
    """Interleave available shots, keeping original order within each kind of shot."""
    order = sorted(photos, key=lambda p: p["manifest_order"])
    counts = Counter(p["framing"]["shot"] for p in order)
    desired = config.get("sequence", list(SHOTS))
    by_shot = {shot: deque() for shot in counts}
    for p in order:
        by_shot[p["framing"]["shot"]].append(p["source_path"])
    sequence = []
    while any(by_shot.get(shot) for shot in desired):
        for shot in desired:
            if by_shot.get(shot):
                sequence.append(by_shot[shot].popleft())
    sequence.extend(p["source_path"] for p in order if p["framing"]["shot"] not in desired)
    return {"counts": dict(counts), "order": sequence, "missing": list(dict.fromkeys(s for s in desired if not counts[s]))}


def compile_plan(plan, manifest):
    """Resolve one independent crop per photo and output aspect. Preserve old plans exactly."""
    config = plan.get("framing")
    if not config:
        if plan.get("sync_input", {}).get("framing") or any("framing" in photo for photo in plan["photos"]):
            raise ValueError("逐张构图缺少批次 framing 设置")
        return
    inputs = plan.get("style_input", {})
    memory = (inputs.get("memory") or {}).get("framing", {})
    if set(config.get("references", {})) - inputs.get("references", {}).keys():
        raise ValueError("构图参考图未绑定到已核验的风格快照")
    batch_limits = {"min_area": config.get("min_area", .5)}
    batch_limits.update({k: config[k] for k in ("min_short_edge", "min_long_edge") if k in config})
    photos = plan["photos"]
    leaders = {}
    for p in sorted(photos, key=lambda p: (not p["preview"], p["manifest_order"])):
        obs = p.get("framing")
        if not obs:
            raise ValueError(f'请逐张看图并填写构图观察 · {p["source_path"]}')
        if obs.get("reference") and obs["reference"] not in config.get("references", {}):
            raise ValueError("缺少对应参考图的构图测量")
        if obs.get("memory_weight") and not memory:
            raise ValueError("本批快照缺少已保存的构图偏好")
        overrides = obs.get("overrides", {})
        targets = obs.get("hand_target", {})
        receipt = plan.get("sync_input", {})
        sample = receipt.get("samples", {}).get(p["style_group"]) if p["preview"] else None
        if sample and receipt.get("framing"):
            if not targets or not obs.get("series") or obs.get("preserve"):
                raise ValueError("请查看 Lightroom 手调样片并填写代表照的 hand_target 与 series")
            if hashlib.sha256(Path(sample["render_path"]).read_bytes()).hexdigest() != sample["sha256"]:
                raise ValueError("手调构图样片已更改，请重新同步")
        elif targets:
            raise ValueError("手调构图目标缺少匹配的代表照样片")
        if set(targets) - set(config["ratios"]) or "full" in targets:
            raise ValueError("手调参考比例无效")
        if set(overrides) - set(config["ratios"]) or "full" in overrides:
            raise ValueError("手动裁剪比例不属于本批或试图修改完整原图")
        if any(v.get("sync") for v in overrides.values()) and not (p["preview"] and obs.get("series")):
            raise ValueError("只能从标明连拍组的代表照同步构图意图")
        size, stamp = _identity(p, obs)
        limits = batch_limits.copy()
        if obs.get("background_protect"):
            limits["min_area"] = max(limits["min_area"], BACKGROUND_MIN_AREA)
        source = manifest["photos"][p["manifest_order"]]
        estimate = [source.get("width"), source.get("height")]
        if not all(type(v) is int and v > 0 for v in estimate):
            estimate = size
        if (estimate[0] > estimate[1]) != (size[0] > size[1]):
            estimate = estimate[::-1]
        if abs(estimate[0]*size[1]-estimate[1]*size[0]) > max(estimate)*1.5:
            estimate = size
        variants = {}
        for ratio in config["ratios"]:
            geo.aspect(ratio, size)
            key = (_series(p), ratio)
            permit_sync = config.get("sync_strength", .8) and obs.get("series")
            leader = leaders.get(key) if permit_sync else None
            result = _variant(obs, ratio, size, config, limits, memory, leader)
            variants[ratio] = result
            choice = result["selected"]
            if choice["blocked"]:
                plan["warnings"].append(f'{p["source_path"]} · {ratio} · ' + "、".join(choice["blocked"]))
            elif not result["omitted"] and result["ratio"] != "full" and obs.get("series"):
                if key not in leaders and (ratio not in overrides or overrides[ratio].get("sync")):
                    leaders[key] = p, choice["metrics"]
        if all(v["omitted"] for v in variants.values()):
            variants["full"] = _variant(obs, "full", size, config, limits, memory, None)
        p["frame_plan"] = dict(preview_size=size, preview_sha256=stamp, estimate=estimate, limits=limits,
                               variants=variants)
    plan["frame_sequence"] = _sequence(photos, config)
    evidence = plan.get("sync_key") if plan.get("sync_input", {}).get("framing") else None
    plan["framing_revision"] = digest([config, evidence, sorted(
        (p["source_path"], p["framing"], p["frame_plan"]) for p in photos)])


def delivery_enabled(plan):
    return plan.get("framing", {}).get("mode") == "deliver"


def application_revision(plan):
    # A changed deliverable must not reuse an approved Lightroom CSV pair. Never write crop keys.
    if delivery_enabled(plan):
        return digest([plan["develop_revision"], plan["framing_revision"]])
    return plan.get("legacy_csv_revision", plan["develop_revision"])


def selected_frames(photo):
    return [(ratio, variant) for ratio, variant in photo["frame_plan"]["variants"].items() if not variant["omitted"]]


def background_note(photo):
    parts = photo["framing"].get("background_protect", [])
    if not parts:
        return ""
    labels = "、".join(part["label"] for part in parts)
    return f'保护特色背景 · {labels}，至少保留 {photo["frame_plan"]["limits"]["min_area"]:.0%}'


def summary(steps):
    blocked, review, omitted = [], [], []
    for photo in steps["photos"]:
        for ratio, variant in photo["frame_plan"]["variants"].items():
            choice = variant["selected"]
            info = dict(source_path=photo["source_path"], ratio=ratio, area=choice["area"])
            if variant["omitted"]:
                omitted.append(info)
            elif choice["blocked"]:
                blocked.append(dict(info, issues=choice["blocked"]))
            elif choice["area"] < .7:
                review.append(info)
    return dict(mode=steps["framing"]["mode"], revision=steps["framing_revision"],
                ratios=steps["framing"]["ratios"], blocked=blocked, review=review, omitted=omitted)


def check_ready(steps):
    if delivery_enabled(steps):
        for photo in steps["photos"]:
            for ratio, variant in selected_frames(photo):
                if problems := variant["selected"]["blocked"]:
                    raise ValueError(f'{photo["source_path"]} · {ratio} · 构图有风险，请调整或保留原图 · ' + "、".join(problems))
