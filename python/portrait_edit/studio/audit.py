"""Reopen an actual delivery, verify the handoff and flag differences worth looking at."""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from statistics import median

from PIL import Image, ImageFilter, ImageStat

from .. import adobe_run, delivery, frame_geometry as geo, photoshop_run, skin
from ..formats import load_json
from . import color
from .versions import identity


def delivery_rows(project, manifest):
    path = Path(manifest).expanduser().resolve()
    doc = load_json(path)
    if (path.name != "delivery.json" or doc.get("schema_version") != "delivery/1"
            or doc.get("review_revision") != project.revision
            or doc.get("develop_revision") != project.steps["develop_revision"]):
        raise ValueError("请指定本版实际交付的 delivery.json")
    settings = delivery.output_settings(doc["format"], doc["quality"], profile=doc["profile"], long_edge=doc["long_edge"])
    with adobe_run.delivery_sources(project.job, doc["run"], include_adobe=bool(doc["adobe_count"])) as (steps, sources):
        if steps != project.steps:
            raise ValueError("交付版本已变化")
        folder = project.job / "runs" / doc["run"]
        originals = {u: dict(r) for u, r in sources.items()}
        if doc["adobe_count"]:
            # The original Lightroom render is the first stage in the verified Adobe chain.
            originals = {r["uuid"]: r for stage in ("preview", "batch")
                         for r in adobe_run._load_phase(folder, stage, steps, project.stamp)}
        if "photoshop_count" in doc:
            if doc["adobe_count"]:
                raise ValueError("交付来源冲突")
            photoshop_run.use_results(folder, steps, sources)
        for row in originals.values():
            adobe_run._check_image(row)
        expected = list(delivery._outputs(steps, sources, settings, ratio=doc.get("ratio")))
        if len(doc["photos"]) != len(expected) or doc["photo_count"] != len(sources):
            raise ValueError("交付文件数量与显影记录不一致")
        by_id = {(p["uuid"], p.get("framing", {}).get("ratio")): p for p in doc["photos"]}
        for number, photo, row, frame in expected:
            uuid = row["uuid"]
            item = by_id.pop((uuid, frame["ratio"] if frame else None), None)
            name = delivery._filename(number, row, frame, settings["format"])
            size = delivery._output_size(frame["size"] if frame else row["size"], settings["long_edge"])
            if (not item or item["file_name"] != name or item.get("framing") != frame or item["size"] != size
                    or item["representative"] != photo["preview"] or item["actions"] != row["actions"]
                    or any(item.get(k) != row.get(k) for k in ("lens_status", "lens_detail"))
                    or any(item[k] != row[k] for k in ("source_path", "copy_uuid", "catalog_id", "copy_stamp"))
                    or item["input_sha256"] != row["sha256"] or item["input_size"] != row["size"]
                    or item["style_group"] != photo["style_group"] or item.get("photoshop") != row.get("photoshop")):
                raise ValueError("交付文件与原片、画幅或显影版本不匹配")
            target = path.parent / "photos" / name
            if (target.resolve() != target or adobe_run._hash_file(target) != item["sha256"]
                    or adobe_run._hash_file(Path(row["render_path"])) != row["sha256"]):
                raise ValueError("成片或精修结果已变化，请重新核对")
            with Image.open(target) as image:
                if image.format != settings["format"].upper() or list(image.size) != size:
                    raise ValueError("成片格式或像素尺寸发生变化")
                image.load()
            yield dict(project_key=identity(photo), file=target, row=item, lr=originals[uuid],
                       render=row, frame=frame, number=number)


def coords(xy, size, frame, *, inverse=False):
    if frame is None:
        return list(xy)
    w, h = size
    left, top, right, bottom = frame["box"]
    if inverse:
        point = ((left + xy[0]*(right-left))/w, (top + xy[1]*(bottom-top))/h)
        return list(geo.rotate(point, size, -frame["angle"]))
    x, y = geo.rotate(xy, size, frame["angle"])
    return [(x*w-left)/(right-left), (y*h-top)/(bottom-top)]


def _signals(entry, photo):
    row, frame, issues = entry["row"], entry["frame"], []
    if row.get("lens_status") == "review":
        issues.append("镜头校正 · " + row["lens_detail"])
    ps = row.get("photoshop", {})
    for event in ps.get("history", []):
        issues.append("精修曾回退 · " + event["reason"])
    if ps.get("remaining") or ps.get("state") in ("rejected", "manual"):
        issues.append("有未采用的精修或人工复核项")
    if frame and frame["area"] < .65:
        issues.append("裁剪后保留面积较少")
    if frame:
        l, t, r, b = frame["box"]
        w, h = row["input_size"]
        for kind, label, (x, y, u, v) in geo.regions(photo["framing"], (w, h), frame["angle"]):
            if kind == "protect" and min((x*w-l)/(r-l), (r-u*w)/(r-l), (y*h-t)/(b-t), (b-v*h)/(b-t)) < .015:
                issues.append("保护区域贴边 · " + label)
    details = [s["detail_ratio"] for s in ps.get("skin_checks", []) if s.get("detail_ratio") is not None]
    if details and min(details) < .88:
        issues.append("皮肤纹理减弱，检查柔肤力度")
    for check in ps.get("detail_checks", []):
        if check.get("edge_delta", 0) > 2 or (check.get("detail_ratio") or 0) > 1.3:
            issues.append("检查局部锐化、光晕或修补接缝")
    if any(c["whitening_change"] > 6 for c in ps.get("reference_checks", [])):
        issues.append("检查脸颈亮度和假白")
    direction = photo.get("studio_direction", {})
    samples = dict(direction.get("samples", {}))
    for person in direction.get("people", {}).values():
        for field in ("face", "body"):
            if field in person:
                samples[person["person"] + "/" + field] = person[field]
    probes = {}
    with Image.open(entry["file"]) as source:
        image = color.srgb(source)
        for name, point in samples.items():
            xy = coords(point, row["input_size"], frame)
            if all(0 < v < 1 for v in xy):
                probes[name] = color.probe(image, xy)
        image.thumbnail((1024, 1024))
        gray = image.convert("L")
        hist = gray.histogram()
        clipped = [round(sum(chunk)/sum(hist), 5) for chunk in (hist[:3], hist[-3:])]
        if clipped[0] > .10 or clipped[1] > .06:
            issues.append("高光或暗部大面积接近截断")
        detail = skin._detail(gray, None)
        # Always exclude the artificial boundary created by the high-pass filter.
        edge = gray.filter(ImageFilter.FIND_EDGES)
        if min(gray.size) > 2:
            edge = edge.crop((1, 1, gray.width-1, gray.height-1))
        edges = edge.histogram()
        metrics = dict(luma=ImageStat.Stat(gray).median[0], detail=round(detail, 3), clipping=clipped,
                       strong_edges=round(sum(edges[230:])/sum(edges), 5), samples=probes,
                       skin_texture=round(median(details), 3) if details else None)
    for name, rgb in probes.items():
        if name.endswith("/face") and (body := probes.get(name[:-4]+"body")):
            if color.luma(rgb) - color.luma(body) > 32:
                issues.append(name[:-5] + " · 脸颈亮度差较大")
    return metrics, issues


def _outliers(group):
    if len(group) < 2:
        return
    def center(values):
        if len(values) == 2:
            return next((v for row, v in values if row["row"]["representative"]), values[0][1])
        return median(v for _, v in values)

    def warn(field, label, test):
        pairs = [(r, r["metrics"][field]) for r in group if r["metrics"][field] is not None]
        if len(pairs) >= 2:
            ref = center(pairs)
            for entry, value in pairs:
                if test(value, ref):
                    entry["issues"].append(label)
    warn("luma", "同组明暗跳变", lambda v, ref: abs(v-ref) > 24)
    warn("detail", "检查细节损失或失焦", lambda v, ref: ref > 1 and v < .55*ref)
    warn("strong_edges", "检查过度锐化和边缘光晕", lambda v, ref: v > max(.02, ref*2.5))
    warn("skin_texture", "同组柔肤力度差异", lambda v, ref: abs(v-ref) > .12)
    names = sorted({n for r in group for n in r["metrics"]["samples"]})
    for name in names:
        # Compare skin only for a user-mapped subject. No identity inference from frame position.
        if name != "background" and not name.endswith("/face"):
            continue
        pairs = [(r, r["metrics"]["samples"][name]) for r in group if name in r["metrics"]["samples"]]
        if len(pairs) < 2:
            continue
        ref = [center([(r, rgb[c]) for r, rgb in pairs]) for c in range(3)]
        label = "背景" if name == "background" else name[:-5] + "肤色"
        for r, rgb in pairs:
            if math.dist(color.chroma(rgb), color.chroma(ref)) > 15:
                r["issues"].append(label + "与同组偏色")
            if abs(color.luma(rgb)-color.luma(ref)) > 20:
                r["issues"].append(label + "与同组明暗差异")


def inspect_rows(project, rows):
    groups = defaultdict(list)
    for entry in rows:
        photo = project.photos[entry["project_key"]]
        entry["metrics"], entry["issues"] = _signals(entry, photo)
        group = photo.get("studio_origin_group", photo["style_group"])
        groups[group, (entry["frame"] or {}).get("ratio", "full")].append(entry)
    for group in groups.values():
        _outliers(group)
    for entry in rows:
        entry["issues"] = list(dict.fromkeys(entry["issues"]))
