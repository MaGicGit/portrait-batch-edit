"""Index known local jobs without treating a large run number as approval."""
from __future__ import annotations

import html
import math
from pathlib import Path

from .. import adobe_run, photoshop_run
from ..formats import load_json
from .desk import html as document
from .versions import Project, identity


def estimate(project, *, done=0, ps_done=0, seconds=20, ps_seconds=45):
    if not all(type(n) is int and 1 <= n <= 7200 for n in (seconds, ps_seconds)):
        raise ValueError("每张预计秒数应为 1～7200 的整数")
    total = len(project.photos)
    pixels, missing, psd, disk = 0, 0, 0, 0
    for p in project.steps["photos"]:
        source = project.sources[identity(p)]
        actions = [s for s in p["photoshop"] if s["executor"] == "photoshop"]
        if actions:
            psd += 1
        if not source.get("width") or not source.get("height"):
            missing += 1
            continue
        count = source["width"] * source["height"]
        pixels += count
        if actions:
            disk += count * (6 + 4*sum(max(1, len(s.get("adjustments", {}))) for s in actions))
        disk += count * (3 + (len(p["frame_plan"]["variants"]) if
                               project.steps.get("framing", {}).get("mode") == "deliver" else 1))
    remaining = max(0, total-done)
    time = remaining*seconds + max(0, psd-ps_done)*ps_seconds
    return dict(photos=total, remaining=remaining, psd=psd, unknown_sizes=missing, minutes=math.ceil(time/60),
                working_mib=math.ceil(disk/1048576), megapixels=round(pixels/1000000, 1))


def _stage(project, run):
    with adobe_run.render_session(project.job, run, require_batch=False) as (steps, folder, rows, batch):
        status = "已批量显影" if batch else "代表照待审"
        done, processed, pending = len(rows), 0, []
        if photoshop_run.enabled_for(folder):
            data = photoshop_run._load(folder)
            tasks = photoshop_run._tasks(steps, {r["uuid"]:r for r in rows}, folder, data)
            entries = photoshop_run._entries(folder, tasks, data, verify=set())
            pending = [p["source_path"] for p in entries.values() if p["state"] not in photoshop_run.READY]
            processed = sum(p["state"] in ("accepted", "rejected") for p in entries.values())
            done -= len(pending)
            if pending:
                status = "待精修复核"
            elif batch and data["batch"]:
                status = "待导出"
        return status, done, processed, pending


def _link(path, label):
    return f'<a href="{html.escape(path.as_uri())}">{html.escape(label)}</a>' if path.is_file() else ""


def describe(job, *, run=None, seconds=20, ps_seconds=45):
    project = Project(job)
    status, done, processed, pending = _stage(project, run) if run else ("方案待审", 0, 0, [])
    guess = estimate(project, done=done, ps_done=processed, seconds=seconds, ps_seconds=ps_seconds)
    return dict(job=str(project.job), status=status, run=run, pending=pending, done=done, estimate=guess)


def _row(job, seconds, ps_seconds):
    esc = html.escape
    plan = load_json(job / "output" / "normalized-plan.json")
    version = plan.get("studio_version", {})
    title = version.get("title", job.name)
    parent = version.get("parent", "")
    runs = sorted(p for p in (job / "runs").glob("run-*/preview.json") if p.is_file())
    links = [_link(job / "output" / "report.html", "方案详情")]
    for path in sorted((job / "studio").glob("*/map.json")):
        info = load_json(path)
        if info.get("schema_version") != "studio-map/1" or info.get("revision") != plan["review_revision"]:
            continue
        name = path.parent.name.rsplit("-", 1)[-1]
        if info["client"]:
            links.append(_link(path.parent / "share" / "index.html", "客户看样 " + name))
        else:
            label = ("成片巡检" if info.get("delivery") else "风格对照" if info.get("comparisons")
                     else "显影对照" if info.get("run") else "圈选审片")
            links.append(_link(path.parent / "index.html", label + " " + name))
    deliveries = {}
    for manifest in sorted((job / "final").rglob("delivery.json")):
        if any(p.endswith(".partial") for p in manifest.relative_to(job).parts):
            continue
        delivery = load_json(manifest)
        if delivery.get("review_revision") == plan["review_revision"]:
            deliveries.setdefault(delivery.get("run"), []).append(manifest)
    progress = []
    for path in runs or [None]:
        name = path.parent.name if path else None
        try:
            row = describe(job, run=name, seconds=seconds, ps_seconds=ps_seconds)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            progress.append(f'<p>{esc(name or "")} · {esc(str(exc))}</p>')
            continue
        guess = row["estimate"]
        stage = esc(row["status"])
        if name:
            for file, label in (("photoshop.html", "精修"), ("comparison.html", "显影")):
                links.append(_link(path.parent / file, name + " " + label))
            for manifest in deliveries.get(name, []):
                stage = "已生成交付清单"
                links.append(_link(manifest, "交付清单 " + str(manifest.parent.relative_to(job / "final"))))
        unknown = f'，另有 {guess["unknown_sizes"]} 张尺寸未知' if guess["unknown_sizes"] else ""
        progress.append(f'<p>{esc(name or "")} {stage}　{row["done"]}/{guess["photos"]} 张'
                        f'<progress value="{row["done"]}" max="{guess["photos"]}"></progress></p>'
                        f'<small>余 {guess["remaining"]} 张 · 约 {guess["minutes"]} 分钟　'
                        f'整批约 {guess["working_mib"]} MiB / {guess["psd"]} 份 PSD{unknown}</small>')
    if parent:
        links.append(_link(Path(parent) / "output" / "report.html", "父版方案"))
    preview = next(p["preview_path"] for p in plan["photos"] if p["preview"])
    return (f'<article><img loading="lazy" src="{esc(Path(preview).as_uri())}" alt=""><div><h2>{esc(title)}</h2>'
            f'<small>{esc(str(job))}</small>{"".join(progress)}<nav>{"".join(links)}</nav></div></article>')


def index(root, *, seconds=20, ps_seconds=45):
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("请指定项目或批次父目录")
    jobs = sorted({m.parent.parent for m in root.rglob("output/normalized-plan.json")
                   if m.resolve() == m and (m.parent.parent / "manifest.json").is_file()})
    rows = []
    for job in jobs:
        try:
            rows.append(_row(job, seconds, ps_seconds))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            rows.append(f"<p>{html.escape(str(job))} · {html.escape(str(exc))}</p>")
    folder = adobe_run._allocate(root / "studio", "library")
    page = folder / "index.html"
    advice = (f"含 {len(jobs)} 个已校验方案。按每张 {seconds} 秒、每份精修另计 {ps_seconds} 秒估算，"
              "不含等待审片、重试和额外副本。空间按像素与候选图层估计。")
    adobe_run._write(page, document("library.html", {}).replace("<!--rows-->", advice + "".join(rows)))
    return dict(page=str(page), count=len(jobs))
