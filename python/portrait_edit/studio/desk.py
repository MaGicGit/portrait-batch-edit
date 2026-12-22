"""Create a static, offline light table. File identities never leave its local map."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from .. import adobe_run, frame_geometry as geo, photoshop_run
from ..formats import digest
from . import audit, color
from .packages import mark
from .versions import LOOKS, Project, identity

ASSETS = Path(__file__).parent


def html(template, data, script=""):
    doc = (ASSETS / template).read_text("utf-8")
    css = (ASSETS / "studio.css").read_text("utf-8")
    js = (ASSETS / script).read_text("utf-8") if script else ""
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return doc.replace("/*css*/", css).replace("/*js*/", js).replace("/*data*/", encoded)


def _thumbnail(src, target, limit, *, frame=None, size=None, watermark=None):
    with Image.open(src) as source:
        image = color.srgb(source)
    if frame:
        spec = dict(frame)
        w, h = image.size
        if abs(size[0]*h - size[1]*w) > max(size)*1.5:
            raise ValueError("画面对照比例不同，无法联动定位")
        spec["box"] = [v*n/orig for v, n, orig in zip(frame["box"], (w,h,w,h), size*2)]
        if not spec["angle"]:
            spec["box"] = list(map(round, spec["box"]))
        l, t, r, b = spec["box"]
        spec["size"] = [max(1, round(r-l)), max(1, round(b-t))]
        image = geo.render(image, spec)
    image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    if watermark:
        image = mark(image, watermark)
    # Re-encode in sRGB without paths, EXIF, comments, profiles or private metadata.
    image.info.clear()
    with target.open("xb") as stream:
        image.save(stream, "JPEG", quality=90, subsampling=0)
    return list(image.size)


def _renders(project, run):
    with adobe_run.render_session(project.job, run, require_batch=False) as (steps, folder, renders, _):
        if project.steps != steps:
            raise ValueError("打样版本不一致")
        rows = {r["uuid"]: r for r in renders}
        desktop = {}
        if photoshop_run.enabled_for(folder):
            data = photoshop_run._load(folder)
            tasks = photoshop_run._tasks(steps, rows, folder, data)
            desktop = photoshop_run._entries(folder, tasks, data)
        result = {}
        for uuid, r in rows.items():
            adobe_run._check_image(r)
            p = desktop.get(uuid, {})
            stages = [("显影", r["render_path"])]
            if p.get("state") == "accepted":
                stages.append(("精修", p["output"]))
            result[identity(r)] = dict(stages=stages, label=p.get("label", ""), size=r["size"],
                                       pending=p.get("state") not in (None, "accepted", "keep"))
        return result


def _others(project, compare):
    alternatives = {}
    for path, run in compare:
        version = Project(path)
        if version.sources != project.sources:
            raise ValueError("对照版本的清单或基线不同")
        info = version.raw.get("studio_version", {})
        title = info.get("title", version.job.name)
        weights = info.get("evidence", {}).get("weights", {})
        look = None
        if (info.get("kind") == "look" and info.get("revision") == project.revision and len(weights) == 1
                and next(iter(weights)) in LOOKS):
            look = next(iter(weights))
        for key, row in _renders(version, run).items():
            if not version.photos[key]["preview"]:
                continue
            alternatives.setdefault(key, []).append((title, row["stages"][-1][1],
                                                       look if key in info.get("applied", {}) else None))
    return alternatives


def _internal(project, entries, run, compare):
    alternatives = _others(project, compare)
    if entries is not None:
        for e in entries:
            key = e["project_key"]
            p = project.photos[key]
            stages = [("输入", p["preview_path"]), ("显影", e["lr"]["render_path"])]
            if e["lr"]["render_path"] != e["render"]["render_path"]:
                stages.append(("精修", e["render"]["render_path"]))
            stages.append(("成片", str(e["file"])))
            yield key, stages, e["row"]["input_size"], e["frame"], e.get("issues", []), e.get("metrics", {}), []
        return
    renders = _renders(project, run) if run else {}
    for k, p in project.photos.items():
        if (run or compare) and k not in renders and k not in alternatives:
            continue
        actual = renders.get(k, {})
        stages = [("输入", p["preview_path"]), *actual.get("stages", [])]
        options = []
        for title, url, look in alternatives.get(k, []):
            stages.append((title, url))
            if look:
                options.append(look)
        issues = []
        if actual.get("pending"):
            issues.append(actual["label"])
        if any(c["at_limit"] for c in p["setting_changes"].values()):
            issues.append("滑块触及限幅")
        if p.get("photoshop_review"):
            issues.append("预览阶段有精修候选")
        yield k, stages, actual.get("size"), None, issues, {}, options


def board(job, *, run=None, delivery=None, compare=(), client=False, watermark=None):
    project = Project(job)
    if (delivery and (run or compare)) or (client and not delivery):
        raise ValueError("成片或客户审片请单独指定已完成的 delivery.json")
    entries = list(audit.delivery_rows(project, delivery)) if delivery else None
    if delivery and not client:
        audit.inspect_rows(project, entries)
    folder = adobe_run._allocate(project.job / "studio", "gallery" if client else "board")
    public = folder / "share" if client else folder
    assets = public / "images"
    assets.mkdir(parents=True)
    mapping = dict(schema_version="studio-map/1", job=str(project.job), revision=project.revision,
                   photos={}, client=client, mix={}, run=run, comparisons=[[str(p), r] for p, r in compare])
    if delivery:
        mapping.update(delivery=str(Path(delivery).resolve()), delivery_sha256=adobe_run._hash_file(Path(delivery)))
    photos, findings = [], []
    for i, (key, stages, size, frame, issues, metrics, options) in enumerate(
            _internal(project, entries, run, compare), 1):
        p = project.photos[key]
        ratio = frame["ratio"] if frame else "full"
        if not size:
            with Image.open(p["preview_path"]) as img:
                size = list(img.size)
        token = digest([project.revision, key, ratio, i])
        record = dict(source_path=p["source_path"], key=key, uuid=p["uuid"], ratio=ratio, frame=frame, size=size,
                      preview_sha256=adobe_run._hash_file(Path(p["preview_path"])))
        if not delivery:
            record["renders"] = [{"path": path, "sha256": adobe_run._hash_file(Path(path))}
                                 for _, path in stages[1:]]
        mapping["photos"][token] = record
        code = f"{i:03d}"
        if client:
            target = assets / (code + ".jpg")
            _thumbnail(stages[-1][1], target, 1600, watermark=watermark)
            url = "images/" + target.name
            photos.append(dict(id=token, code=code, thumb=url, stages=[dict(label="看样", url=url)]))
            continue
        views = []
        for j, (label, source) in enumerate(stages):
            path = Path(source)
            url = path.as_uri()
            crop = frame and (frame["angle"] or frame["size"] != size)
            if (crop and label != "成片") or path.suffix.lower() in (".tif", ".tiff"):
                target = assets / f"{code}-{j}.jpg"
                _thumbnail(path, target, 2560, frame=frame if label != "成片" else None, size=size)
                url = "images/" + target.name
            views.append(dict(label=label, url=url, original=path.as_uri()))
        group = p["style_group"]
        if options:
            mapping["mix"][group] = sorted(set(options))
        thumb = assets / (code + ".jpg")
        _thumbnail(stages[-1][1], thumb, 260)
        title = Path(p["source_path"]).name
        requests = []
        for note in p.get("studio_feedback", []):
            box = None
            if note["polygon"]:
                rect = geo.envelope(audit.coords(xy, size, frame) for xy in note["polygon"])
                if geo.intersects(rect, [0, 0, 1, 1]):
                    box = [max(0, min(1, v)) for v in rect]
            requests.append(dict(text=note["text"], box=box))
        row = dict(id=token, code=code, group=group, title=title, path=p["source_path"], ratio=ratio,
                   requests=requests,
                   representative=p["preview"], issues=issues, stages=views, thumb="images/" + thumb.name,
                   metrics=metrics, notes=p.get("notes", ""), options=options)
        photos.append(row)
        findings.append(dict(photo=key, source_path=p["source_path"], ratio=ratio, issues=issues, metrics=metrics))
    if not photos:
        raise ValueError("没有可查看的照片")
    project.check_inputs()
    adobe_run._write(folder / "map.json", mapping)
    data = dict(photos=photos, client=client, board=digest(mapping),
                title="照片看样" if client else "成片巡检" if delivery else "人像工作台")
    if not client:
        data["looks"] = {k: v[0] for k, v in LOOKS.items()}
        data["report"] = (project.job / "output" / "report.html").as_uri()
        data["version"] = project.revision[:10]
        adobe_run._write(folder / "inspection.json", dict(revision=project.revision, findings=findings))
    page = public / "index.html"
    adobe_run._write(page, html("desk.html", data, "desk.js"))
    return dict(status="client_gallery" if client else "inspection" if delivery else "board",
                page=str(page), mapping=str(folder / "map.json"), count=len(photos),
                **(dict(share=str(public)) if client else
                   dict(inspection=str(folder / "inspection.json"), flagged=sum(bool(p["issues"]) for p in photos))))
