"""Track local Photoshop results independently of the optional Adobe cloud queue."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import photoshop
from .adobe_run import _allocate, _check_image, _comparison, _hash_file, _write, render_session
from .formats import digest, load_json

LABELS = {"keep": "无需精修", "manual": "保留显影图，待人工复核", "pending": "待本机精修",
          "inspect": "待 Codex 对照", "accepted": "已通过精修对照", "rejected": "未采用，保留显影图",
          "failed": "精修失败，未采用"}
READY = {"keep", "manual", "accepted", "rejected"}


def enabled_for(folder):
    # A missing record must not silently turn a retouched delivery into a Lightroom-only one.
    return (folder / "photoshop.json").exists() or (folder / "photoshop.html").exists()


def _load(folder):
    path = folder / "photoshop.json"
    if not path.is_file() or path.resolve() != path:
        raise ValueError("本机精修记录不存在或路径异常，请核对执行编号和代表照")
    data = load_json(path)
    if (data.get("schema_version") != "photoshop/1" or not isinstance(data.get("records"), dict)
            or type(data.get("batch")) is not bool):
        raise ValueError("本机精修记录异常")
    return data


def _tasks(steps, rows):
    tasks = {}
    for photo in steps["photos"]:
        if photo["photoshop_assessment"] == "missing":
            raise ValueError(f'请在当前对话逐张补齐 Photoshop 评估 {photo["source_path"]}')
        uuid = photo["uuid"]
        if uuid not in rows:
            continue
        row = rows[uuid]
        actions = [s for s in photo["photoshop"] if s["executor"] == "photoshop"]
        manual = [s["id"] for s in photo["photoshop"] if s["executor"] != "photoshop"]
        identity = [steps["develop_revision"], row["catalog_id"], uuid, row["source_path"], row["copy_uuid"],
                    row["copy_stamp"], row["sha256"], row["size"], photo["photoshop"]]
        tasks[uuid] = dict(uuid=uuid, source_path=row["source_path"], preview=photo["preview"],
                           style_group=photo["style_group"],
                           input=row["render_path"], preview_path=photo["preview_path"],
                           steps=actions, remaining=manual, key=digest(identity))
    return tasks


def _entries(folder, tasks, data):
    entries = {}
    for uuid, task in tasks.items():
        record = data["records"].get(task["key"])
        entry = dict(task)
        if not task["steps"]:
            state = "manual" if task["remaining"] else "keep"
        elif not record:
            state = "pending"
        else:
            state = record["state"]
            name = record["folder"]
            if not re.fullmatch(r"photoshop-\d+", name) or (folder / name).resolve() != folder / name:
                raise ValueError("精修结果目录异常")
            if state in ("inspect", "accepted", "rejected") and "sha256" in record:
                for label, filename, field in (("output", "retouch.png", "sha256"),
                                               ("psd", "retouch.psd", "psd_sha256"),
                                               ("proof", "proof.png", "proof_sha256")):
                    path = folder / name / filename
                    if path.resolve() != path or not path.is_file() or _hash_file(path) != record[field]:
                        kind = "精修" if record.get("skin_checks") else "点修"
                        raise ValueError(f'{kind}结果缺失或已更改 {path}')
                    entry[label] = str(path)
                entry["output_sha256"] = record["sha256"]
                if record.get("skin_checks"):
                    entry["skin_checks"] = record["skin_checks"]
            elif state in ("failed", "rejected") and record.get("error"):
                entry["error"] = record["error"]
            else:
                raise ValueError("精修结果状态异常")
            # A decision covers this exact attempt, even when the same recipe is retried.
            entry["check_key"] = digest([str(folder), task["key"], name, record.get("sha256")])
        entries[uuid] = dict(entry, state=state, label=LABELS[state])
    return entries


def _preview_version(tasks):
    return digest(sorted(t["key"] for t in tasks.values() if t["preview"]))


def _require_ready(entries):
    for entry in entries.values():
        if entry["state"] not in READY:
            raise ValueError(f'本机精修尚未完成对照 {entry["source_path"]} · {entry["label"]}')


def before_batch(job, run, enabled):
    """Check representative results before even requesting another Lightroom copy."""
    with render_session(job, run, require_batch=False) as (steps, folder, renders, _):
        if not enabled:
            if enabled_for(folder):
                raise ValueError("本次代表照启用了本机精修，确认批量时请保留 --photoshop")
            return
        data = _load(folder)
        rows = {r["uuid"]: r for r in renders}
        tasks = _tasks(steps, rows)
        if data["preview"] != _preview_version(tasks):
            raise ValueError("代表照精修方案已改变，请重新试修和审片")
        _require_ready(_entries(folder, {k: t for k, t in tasks.items() if t["preview"]}, data))


def execute(job, run, *, apply=False, accept=(), reject=(), batch=False):
    """Apply a validated recipe or record visual checks. Never infer approval from the plan."""
    job = Path(job).expanduser().resolve()
    with render_session(job, run, require_batch=batch) as (steps, folder, renders, complete):
        path = folder / "photoshop.json"
        if enabled_for(folder):
            data = _load(folder)
        elif apply and not batch:
            data = {"schema_version": "photoshop/1", "records": {}, "preview": None, "batch": False}
        else:
            raise ValueError("本次执行尚未启用本机精修，请先使用 auto photoshop --apply 处理代表照")
        rows = {r["uuid"]: r for r in renders}
        tasks = _tasks(steps, rows)
        version = _preview_version(tasks)
        if data["preview"] != version:
            if not apply or batch:
                raise ValueError("代表照精修方案已改变，请重新试修和审片")
            data.update(preview=version, batch=False)
        if batch:
            data["batch"] = True
        if not data["batch"]:
            tasks = {k: t for k, t in tasks.items() if t["preview"]}
        elif not complete:
            raise ValueError("找不到本次批量显影记录")
        entries = _entries(folder, tasks, data)
        if data["batch"]:
            _require_ready({k: e for k, e in entries.items() if e["preview"]})
        if apply:
            _write(path, data)
            for uuid, entry in entries.items():
                if entry["state"] not in ("pending", "failed"):
                    continue
                out = _allocate(folder, "photoshop")
                try:
                    result = photoshop.render(rows[uuid], entry["preview_path"], entry["steps"], out)
                    record = dict(result, state="inspect")
                except (OSError, ValueError, RuntimeError) as exc:
                    record = {"state": "failed", "error": str(exc)}
                data["records"][entry["key"]] = dict(record, folder=out.name)
                _write(path, data)
        elif accept or reject:
            by_key = {v["check_key"]: v for v in entries.values() if "check_key" in v}
            for key in [*accept, *reject]:
                entry = by_key.pop(key, None)
                if not entry or (entry["state"] != "inspect" and
                                 not (key in reject and entry["state"] == "failed")):
                    raise ValueError("精修对照编号已失效或尚无可采用的结果")
                _check_image(rows[entry["uuid"]])
                data["records"][entry["key"]]["state"] = "accepted" if key in accept else "rejected"
            _write(path, data)
        if apply or accept or reject:
            entries = _entries(folder, tasks, data)
        report = _comparison(folder, steps, [r for r in renders if r["uuid"] in tasks], [], desktop=entries)
        counts = Counter(e["state"] for e in entries.values())
        status = "ready_for_export" if data["batch"] else "awaiting_review"
        if counts["inspect"]:
            status = "needs_photoshop_check"
        if counts["failed"] or counts["pending"]:
            status = "photoshop_incomplete"
        return {"status": status, "run": run, "comparison": report,
                "photoshop": list(entries.values()), "counts": dict(counts)}


def use_results(folder, steps, sources):
    """Use only inspected Photoshop PNGs, retaining the Lightroom render on rejection."""
    data = _load(folder)
    tasks = _tasks(steps, sources)
    if not data["batch"] or data["preview"] != _preview_version(tasks):
        raise ValueError("请审阅本版精修代表照并确认批量")
    entries = _entries(folder, tasks, data)
    _require_ready(entries)
    for uuid, entry in entries.items():
        row = sources[uuid]
        row["photoshop"] = {"state": entry["state"], "remaining": entry["remaining"]}
        if entry["state"] == "accepted":
            _check_image(row)
            row["photoshop"].update(psd=entry["psd"], render_sha256=row["sha256"])
            if entry.get("skin_checks"):
                row["photoshop"]["skin_checks"] = entry["skin_checks"]
            actions = list(dict.fromkeys(s["action"] for s in entry["steps"]))
            row.update(render_path=entry["output"], sha256=entry["output_sha256"], actions=actions)
