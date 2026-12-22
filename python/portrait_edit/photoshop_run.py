"""Track local Photoshop results independently of the optional Adobe cloud queue."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import frame_proofs, framing, full_size, layers, optics, photoshop
from .adobe_run import _allocate, _check_image, _comparison, _hash_file, _write, render_session
from .formats import digest, load_json

LABELS = {"full_size": "待逐张查看全尺寸显影图", "keep": "无需精修", "manual": "保留显影图，待人工复核", "pending": "待本机精修",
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
    if (data.get("schema_version") not in ("photoshop/1", "photoshop/2") or not isinstance(data.get("records"), dict)
            or data["schema_version"] == "photoshop/2" and not isinstance(data.get("assessments"), dict)
            or type(data.get("batch")) is not bool):
        raise ValueError("本机精修记录异常")
    return data


def _tasks(steps, rows, folder, data):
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
        if photo.get("studio_protect"):
            if data["schema_version"] != "photoshop/2":
                raise ValueError("请重新启用全尺寸复核，确保逐人保护区生效")
            identity.append(photo["studio_protect"])
        tasks[uuid] = dict(uuid=uuid, source_path=row["source_path"], preview=photo["preview"],
                           style_group=photo["style_group"],
                           input=row["render_path"], preview_path=photo["preview_path"],
                           steps=actions, remaining=manual, key=digest(identity))
        if data["schema_version"] == "photoshop/2":
            if photo.get("studio_protect"):
                tasks[uuid]["studio_protect"] = photo["studio_protect"]
            full_size.bind(tasks[uuid], folder, data, row, steps.get("retouch_strength", "natural"))
    return tasks


def _history(folder, events):
    """Link the untouched older PSDs, without ever treating them as delivery inputs."""
    for event in events:
        name = event["folder"]
        if not re.fullmatch(r"photoshop-\d+", name):
            raise ValueError("历史精修目录异常")
        path = folder / name / "retouch.psd"
        item = {k: event[k] for k in ("folder", "changes", "reason")}
        if path.resolve() == path and path.is_file():
            item["psd"] = str(path)
        yield item


def _entries(folder, tasks, data, *, verify=None):
    """Hash the relevant attempts on per-photo operations and the entire set at approval/export."""
    entries = {}
    for uuid, task in tasks.items():
        record = data["records"].get(task["key"])
        entry = dict(task)
        if "review_key" in task and "assessment" not in task:
            state = "full_size"
        elif not task["steps"]:
            state = "manual" if task["remaining"] else "keep"
        elif not record:
            state = "pending"
        else:
            state = record["state"]
            if "assessment" in task:
                active = layers.enabled(task["steps"], record["layers"])
                if not active and state != "rejected":
                    raise ValueError("精修图层已全部回退")
                entry.update(layers=record["layers"], history=list(_history(folder, record["history"])))
            name = record["folder"]
            if not re.fullmatch(r"photoshop-\d+", name) or (folder / name).resolve() != folder / name:
                raise ValueError("精修结果目录异常")
            # A decision covers this exact attempt, even when the same recipe is retried.
            entry["check_key"] = digest([str(folder), task["key"], name, record.get("sha256"), record.get("layers")])
            check_files = verify is None or entry["check_key"] in verify or task.get("review_key") in verify
            if state in ("inspect", "accepted", "rejected") and "sha256" in record:
                for label, filename, field in (("output", "retouch.png", "sha256"),
                                               ("psd", "retouch.psd", "psd_sha256"),
                                               ("proof", "proof.png", "proof_sha256")):
                    path = folder / name / filename
                    if path.resolve() != path or not path.is_file() or check_files and _hash_file(path) != record[field]:
                        kind = "精修" if record.get("skin_checks") or record.get("detail_checks") else "点修"
                        raise ValueError(f'{kind}结果缺失或已更改 {path}')
                    entry[label] = str(path)
                entry["output_sha256"] = record["sha256"]
                for field in ("skin_checks", "detail_checks", "reference_checks", "protected_regions"):
                    if record.get(field):
                        entry[field] = record[field]
            elif state in ("failed", "rejected") and record.get("error"):
                entry["error"] = record["error"]
            else:
                raise ValueError("精修结果状态异常")
        entries[uuid] = dict(entry, state=state, label=LABELS[state])
    return entries


def _preview_version(tasks):
    return digest(sorted(t.get("review_key", t["key"]) for t in tasks.values() if t["preview"]))


def _require_ready(entries):
    for entry in entries.values():
        if entry["state"] not in READY:
            raise ValueError(f'本机精修尚未完成对照 {entry["source_path"]} · {entry["label"]}')


def _reviewed_version(entries):
    """Bind the batch to the actually shown versions, including keep and manual decisions."""
    representatives = {k: e for k, e in entries.items() if e["preview"]}
    _require_ready(representatives)
    return digest(sorted((e["key"], e["state"], e.get("check_key")) for e in representatives.values()))


def before_batch(job, run, enabled):
    """Check representative results before even requesting another Lightroom copy."""
    with render_session(job, run, require_batch=False) as (steps, folder, renders, _):
        if not enabled:
            if enabled_for(folder):
                raise ValueError("本次代表照启用了本机精修，确认批量时请保留 --photoshop")
            return
        data = _load(folder)
        if data["schema_version"] == "photoshop/1":
            raise ValueError("请先用 auto photoshop --apply 启用全尺寸复核并重新审片")
        rows = {r["uuid"]: r for r in renders}
        tasks = _tasks(steps, rows, folder, data)
        if data["preview"] != _preview_version(tasks):
            raise ValueError("代表照精修方案已改变，请重新试修和审片")
        representatives = {k: t for k, t in tasks.items() if t["preview"]}
        entries = _entries(folder, representatives, data)
        version = _reviewed_version(entries)
        photos = {p["uuid"]: p for p in steps["photos"]}
        for uuid in representatives:
            _check_image(rows[uuid])
            item = entries[uuid]
            if framing.delivery_enabled(steps) and item["state"] == "accepted":
                frame_proofs.make(folder, photos[uuid], rows[uuid], item["output"], item["output_sha256"])
        return version


def _attenuate(levels, names, *, rollback=False):
    if not names or len(set(names)) != len(names) or not all(levels.get(n) for n in names):
        raise ValueError("请指定当前版本可见且不重复的图层编号")
    for name in names:
        levels[name] = 0 if rollback or levels[name] == 50 else 50


def _render(folder, row, task, previous, adjust=(), rollback=False, reason=""):
    """Decrease only the implicated layer. Every iteration strictly decreases a finite scale."""
    _check_image(row)
    levels = dict(previous.get("layers", layers.initial(task["steps"])))
    history = list(previous.get("history", []))
    if adjust:
        _attenuate(levels, adjust, rollback=rollback)
        history.append(dict(folder=previous["folder"], reason=reason or "逐张对照发现不自然",
                            changes={k: levels[k] for k in adjust}))
    recipe = task["assessment"]
    source = dict(row, protect=recipe.get("protect", []), references=recipe.get("references", []))
    last = previous.get("folder")
    while any(levels.values()):
        active = layers.enabled(task["steps"], levels)
        out = _allocate(folder, "photoshop")
        last = out.name
        try:
            result = photoshop.render(source, task["preview_path"], active, out)
            return dict(result, state="inspect", folder=last, layers=levels, history=history)
        except layers.LayerIssue as exc:
            _attenuate(levels, [exc.layer])
            history.append(dict(folder=last, reason=str(exc), changes={exc.layer: levels[exc.layer]}))
        except (OSError, ValueError, RuntimeError) as exc:
            return dict(state="failed", folder=last, error=str(exc), layers=levels, history=history)
    return dict(state="rejected", folder=last, error="全部图层已回退，保留显影图", layers=levels, history=history)


def execute(job, run, *, apply=False, accept=(), reject=(), batch=False, assess=None, reduce=(),
            rollback=(), reason="", crop=(), reviewed_version=None):
    """Apply a validated recipe or record visual checks. Never infer approval from the plan."""
    job = Path(job).expanduser().resolve()
    with render_session(job, run, require_batch=batch) as (steps, folder, renders, complete):
        path = folder / "photoshop.json"
        if enabled_for(folder):
            data = _load(folder)
            if apply and data["schema_version"] == "photoshop/1":
                data.update(schema_version="photoshop/2", assessments={}, preview=None, batch=False)
        elif apply and not batch:
            data = {"schema_version": "photoshop/2", "assessments": {}, "records": {}, "preview": None, "batch": False}
        else:
            raise ValueError("本次执行尚未启用本机精修，请先使用 auto photoshop --apply 处理代表照")
        rows = {r["uuid"]: r for r in renders}
        if data["schema_version"] == "photoshop/1" and (assess or reduce or rollback or accept or reject):
            raise ValueError("请先用 --apply 启用全尺寸复核")
        tasks = _tasks(steps, rows, folder, data)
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
        keys = [*accept, *reject, *crop[:1], *reduce[:1], *rollback[:1]]
        verify = set(keys) if keys or assess else None
        entries = _entries(folder, tasks, data, verify=verify)
        if data["batch"]:
            reviewed = _reviewed_version(entries)
            if batch:
                if reviewed != reviewed_version:
                    raise ValueError("代表照结果已改变，请重新审片")
                data["approved"] = reviewed
            elif data["schema_version"] == "photoshop/2" and data.get("approved") != reviewed:
                raise ValueError("批量记录与已审代表照不匹配，请重新审片")
        if crop:
            return full_size.crop(folder, entries, rows, crop)
        if assess or apply:
            selected = set(entries)
            if assess:
                selected = full_size.record(assess, data, entries, rows)
                tasks = _tasks(steps, {k: rows[k] for k in tasks}, folder, data)
                entries = _entries(folder, tasks, data, verify=set())
            _write(path, data)
            for uuid, entry in entries.items():
                if uuid not in selected or entry["state"] not in ("pending", "failed"):
                    continue
                key = entry["key"]
                data["records"][key] = _render(folder, rows[uuid], entry, data["records"].get(key, {}))
                _write(path, data)
        elif reduce or rollback:
            check, *names = reduce or rollback
            entry = next((e for e in entries.values() if e.get("check_key") == check), None)
            if not entry or entry["state"] not in ("inspect", "accepted"):
                raise ValueError("图层对照编号已失效或尚无可复核的结果")
            if entry["preview"] and data["batch"]:
                data.update(batch=False, approved=None)
                tasks = {k: t for k, t in tasks.items() if t["preview"]}
            key = entry["key"]
            data["records"][key] = _render(folder, rows[entry["uuid"]], entry, data["records"][key],
                                           names, bool(rollback), reason)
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
        if apply or assess or accept or reject or reduce or rollback:
            entries = _entries(folder, tasks, data, verify=set() if verify is not None else None)
        proofs = {}
        report = _comparison(folder, steps, [r for r in renders if r["uuid"] in tasks], [], desktop=entries,
                             proofs=proofs)
        counts = Counter(e["state"] for e in entries.values())
        status = "ready_for_export" if data["batch"] else "awaiting_review"
        if counts["inspect"]:
            status = "needs_photoshop_check"
        if counts["failed"] or counts["pending"]:
            status = "photoshop_incomplete"
        if counts["full_size"]:
            status = "needs_full_size_review"
        return {"status": status, "run": run, "comparison": report,
                "lens_review": optics.review(rows[k] for k in tasks),
                **({"framing_proofs": proofs} if proofs else {}),
                "photoshop": list(entries.values()), "counts": dict(counts)}


def use_results(folder, steps, sources):
    """Use only inspected Photoshop PNGs, retaining the Lightroom render on rejection."""
    data = _load(folder)
    tasks = _tasks(steps, sources, folder, data)
    if not data["batch"] or data["preview"] != _preview_version(tasks):
        raise ValueError("请审阅本版精修代表照并确认批量")
    entries = _entries(folder, tasks, data)
    _require_ready(entries)
    if data["schema_version"] == "photoshop/2" and data.get("approved") != _reviewed_version(entries):
        raise ValueError("精修结果与已审代表照不匹配，请重新审片")
    for uuid, entry in entries.items():
        row = sources[uuid]
        row["photoshop"] = {"state": entry["state"], "remaining": entry["remaining"]}
        for field in ("assessment", "layers", "history", "detail_checks", "reference_checks", "protected_regions"):
            if field in entry:
                row["photoshop"][field] = entry[field]
        if entry["state"] == "accepted":
            _check_image(row)
            row["photoshop"].update(psd=entry["psd"], render_sha256=row["sha256"])
            if entry.get("skin_checks"):
                row["photoshop"]["skin_checks"] = entry["skin_checks"]
            active = (layers.enabled(entry["steps"], entry["layers"]) if "layers" in entry else entry["steps"])
            actions = list(dict.fromkeys(s["action"] for s in active))
            if "layers" in entry:
                row["photoshop"]["applied"] = [{k: v for k, v in step.items() if k != "_opacity"} for step in active]
            row.update(render_path=entry["output"], sha256=entry["output_sha256"], actions=actions)
