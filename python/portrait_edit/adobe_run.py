"""Local handoff and review gates for Adobe tools called by the active Codex session."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from itertools import count
from pathlib import Path

from PIL import Image

from . import frame_proofs, framing, optics, portrait, skin
from .adobe_steps import LABELS
from .lightroom_export import request_copies
from .plan import _digest, _publication_lock, load_json, verified_steps

ACTIONS = ("masked_tone", "remove_blemishes")


def _allocate(parent, prefix):
    for i in count(1):
        path = parent / f"{prefix}-{i:03d}"
        try:
            path.mkdir(parents=True)
        except FileExistsError:
            continue
        return path


def _write(path, obj):
    data = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        src = Path(stage) / path.name
        src.write_text(data, encoding="utf-8", newline="\n")
        os.replace(src, path)


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _image(path):
    with Image.open(path) as photo:
        if photo.format != "PNG" or photo.mode not in ("RGB", "RGBA") or getattr(photo, "is_animated", False):
            raise ValueError(f"需要静态 RGB PNG 显影图或处理结果 {path}")
        size = list(photo.size)
        photo.verify()
    return {"sha256": _hash_file(path), "size": size}


def _require_confirmed(confirmed):
    if not confirmed:
        raise ValueError("需用户明确确认当前操作与范围，禁止从步骤文件推定授权")


def _has_identity(steps):
    photos = steps["photos"]
    return (all(p["uuid"] and p["catalog_id"] and p["develop_stamp"] for p in photos)
            and len({p["uuid"] for p in photos}) == len(photos)
            and len({p["catalog_id"] for p in photos}) == 1)


def preflight(steps):
    return {"develop_revision": steps["develop_revision"], "review_revision": steps["review_revision"],
            **({"framing": framing.summary(steps)} if "framing" in steps else {}),
            "retouch_strength": steps.get("retouch_strength", "natural"),
            "lightroom_identity": _has_identity(steps),
            "photos": [{"source_path": p["source_path"], "uuid": p["uuid"], "preview": p["preview"],
                        **({"lens_correction": p["lightroom"][0]["lens_correction"]}
                           if "lens_correction" in p["lightroom"][0] else {}),
                        "lightroom_review": [s for s in p["lightroom"] if s["action"] == "panel_review"],
                        "style_group": p["style_group"], "assessment": p["photoshop_assessment"],
                        "desktop": [s for s in p["photoshop"] if s["executor"] == "photoshop"],
                        "adobe": [s for s in p["photoshop"] if s["executor"] == "adobe"],
                        "manual": [s["id"] for s in p["photoshop"] if s["executor"] == "manual"]}
                       for p in steps["photos"]]}


def _read_manifest(folder, phase, steps, digest, *, sync=False):
    expected = {p["uuid"]: p for p in steps["photos"] if p["preview"] == (phase == "preview")}
    with (folder / "copy-manifest.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = {p["uuid"] for p in steps["photos"]}
    paths = set()
    for row in rows:
        source = expected.pop(row["uuid"], None)
        path = Path(row["render_path"])
        if (not source or row["source_path"] != source["source_path"] or row["catalog_id"] != source["catalog_id"]
                or row["digest"] != digest or row["copy_uuid"] in ids or not row["copy_uuid"]
                or not row["copy_stamp"] or path.parent != folder / "rendered" or path.resolve() != path
                or not re.fullmatch(r"copy_\d{5,}\.png", path.name) or path in paths or not path.is_file()):
            raise ValueError("显影文件、版本或虚拟副本身份与本批次不符")
        if (not sync and "lens_correction" in source["lightroom"][0] and
                (row.get("lens_status") not in {"profile", "embedded", "review"} or not row.get("lens_detail"))):
            raise ValueError(f'{row["source_path"]} · 缺少镜头校正回读，请检查插件版本')
        ids.add(row["copy_uuid"])
        paths.add(path)
    if expected:
        raise ValueError("显影图清单不完整")
    return rows


def _load_phase(run, phase, steps, digest):
    saved = load_json(run / (phase + ".json"))
    if saved.get("framing_revision") != (steps.get("framing_revision") if framing.delivery_enabled(steps) else None):
        raise ValueError("交付构图已改变，请重新打样和审片")
    if (saved["develop_revision"] != steps["develop_revision"] or saved["digest"] != digest
            or not re.fullmatch(phase + r"-\d+", saved["folder"])):
        raise ValueError("显影版本已改变，请重新生成代表照")
    folder = run / saved["folder"]
    if folder.resolve() != folder:
        raise ValueError("显影目录异常")
    rows = _read_manifest(folder, phase, steps, digest)
    photos = saved["photos"]
    if rows != [{k: p[k] for k in p if k not in ("sha256", "size")} for p in photos]:
        raise ValueError("副本交接清单已更改")
    if phase == "preview" and framing.delivery_enabled(steps):
        if saved.get("framing_proofs") != _proofs(run, steps, photos):
            raise ValueError("代表照裁剪样片已改变，请重新打样")
    return photos


def _proofs(folder, steps, rows):
    by_id = {p["uuid"]: p for p in steps["photos"]}
    return {r["uuid"]: frame_proofs.make(folder, by_id[r["uuid"]], r, r["render_path"], r["sha256"])
            for r in rows}


def _check_image(row):
    if _image(Path(row["render_path"])) != {k: row[k] for k in ("sha256", "size")}:
        raise ValueError("显影图已更改，请重新导出")


def _render(job, run, phase, steps, digest, reviewed):
    folder = _allocate(run, phase)
    request_copies(job / "output", folder, phase, digest, steps["csv_revision"], reviewed)
    if verified_steps(job) != (steps, digest):
        raise ValueError("导出期间方案发生变化，请重新检查")
    rows = _read_manifest(folder, phase, steps, digest)
    for row in rows:
        row.update(_image(Path(row["render_path"])))
    extra = {}
    if framing.delivery_enabled(steps):
        extra.update(framing_revision=steps["framing_revision"], framing_proofs=_proofs(run, steps, rows))
    _write(run / (phase + ".json"), {"folder": folder.name, "develop_revision": steps["develop_revision"],
                                     "digest": digest, "photos": rows, **extra})
    return rows


def _run_path(job, name):
    root = job / "runs"
    if root.resolve() != root:
        raise ValueError("执行目录不能重定向")
    if name is None:
        return _allocate(root, "run")
    if not re.fullmatch(r"run-\d+", name):
        raise ValueError("请指定 run-001 形式的执行编号")
    path = root / name
    if path.resolve() != path or not path.is_dir():
        raise ValueError("找不到当前批次的执行目录")
    return path


def _actions(p):
    return [s for s in p["photoshop"] if s["executor"] == "adobe"]


def _recipe(p, step):
    # Step numbers can move when a manual suggestion is added. Keep the actual protection criteria.
    action = {k: v for k, v in step.items() if k not in ("id", "alternative_to")}
    if "alternative_to" in step:
        local = next(s for s in p["lightroom"] if s["id"] == step["alternative_to"])
        action["local"] = {k: v for k, v in local.items() if k != "id"}
    return action


def _queue(run, steps, renders, records, actions):
    # A sample may cover only the same action and group. Include all group recipes so a
    # changed batch target cannot silently inherit approval of a previous review.
    profiles = {}
    for p in steps["photos"]:
        for step in _actions(p):
            key = (p["style_group"], step["action"])
            profiles.setdefault(key, []).append((p["uuid"], _recipe(p, step)))
    profiles = {k: _digest([k, v]) for k, v in profiles.items()}
    by_id = {r["uuid"]: r for r in renders}
    samples, rows = {}, []
    for p in sorted(steps["photos"], key=lambda p: not p["preview"]):
        row = by_id.get(p["uuid"])
        if not row:
            continue
        current = Path(row["render_path"])
        digest, pending = row["sha256"], False
        for step in _actions(p):
            action = step["action"]
            profile = profiles[p["style_group"], action]
            key = _digest([steps["develop_revision"], p["source_path"], row["copy_uuid"],
                           row["copy_stamp"], digest, _recipe(p, step)])
            rec = records.get(key, {})
            state = rec.get("state")
            output = run / (key + ".png")
            sample = samples.get(profile)
            approved = sample and sample.get("approved", False)
            if state is None:
                if action not in actions:
                    state = "unauthorized"
                elif pending:
                    state = "waiting_input"
                elif sample and not approved:
                    state = "waiting_review"
                else:
                    state = "ready"
            attempt = rec.get("attempt", 1)
            entry = dict(key=key, attempt=attempt, session_key=_digest([str(run), key, attempt]),
                         uuid=p["uuid"], source_path=p["source_path"], style_group=p["style_group"],
                         step=step, state=state, input=str(current), sha256=digest, size=row["size"],
                         profile=profile, sample=False, approved=False, reason=rec.get("reason", ""))
            rows.append(entry)
            if state in ("ready", "running", "done") and not sample:
                samples[profile] = entry
                entry.update(sample=True, approved=state == "done" and rec.get("approval") == profile)
            if state == "done":
                if output.resolve() != output or not output.is_file():
                    raise ValueError("已记录的 Adobe 成片缺失或路径异常")
                current, digest = output, rec["sha256"]
                if entry["sample"] and _hash_file(output) != digest:
                    raise ValueError("试修图已更改，暂停使用原有认可记录")
                entry.update(output=str(output), output_sha256=digest)
            elif state not in ("skipped", "unauthorized"):
                pending = True
    return rows


def _verify_input(entry):
    if _image(Path(entry["input"])) != {"sha256": entry["sha256"], "size": entry["size"]}:
        raise ValueError("步骤输入的内容或尺寸已改变")


@contextmanager
def render_session(job: Path, run: str, *, require_batch: bool):
    """Lock and verify the same Lightroom handoff for local edits and final encoding."""
    steps, digest = verified_steps(job)
    if not run or not _has_identity(steps):
        raise ValueError("请指定具有完整 Lightroom 身份的执行批次")
    folder = _run_path(job, run)
    with _publication_lock(folder):
        complete = (folder / "batch.json").is_file()
        if require_batch and not complete:
            raise ValueError("请先审阅代表照并确认批量显影，不能从预览直接出片")
        renders = _load_phase(folder, "preview", steps, digest)
        if complete:
            renders += _load_phase(folder, "batch", steps, digest)
        if len({r["copy_uuid"] for r in renders}) != len(renders):
            raise ValueError("代表照与批量清单重复引用同一虚拟副本")
        yield steps, folder, renders, complete
        if verified_steps(job) != (steps, digest):
            raise ValueError("处理期间方案发生变化，请重新核对")


@contextmanager
def delivery_sources(job: Path, run: str, *, include_adobe: bool):
    """Hold the run lock while encoding a complete, reviewed set of full-size images."""
    with render_session(job, run, require_batch=True) as (steps, folder, renders, _):
        by_id = {r["uuid"]: dict(r, actions=[]) for r in renders}
        if include_adobe:
            path = folder / "results.json"
            records = load_json(path) if path.exists() else {}
            queue = _queue(folder, steps, renders, records, ACTIONS)
            approved = {e["profile"] for e in queue if e["approved"]}
            for entry in queue:
                if entry["state"] == "skipped":
                    continue
                if entry["state"] != "done" or entry["profile"] not in approved:
                    raise ValueError(f'Adobe 步骤未完成或试修尚未认可 {entry["source_path"]} · {entry["step"]["id"]}')
                _verify_input(entry)
                row = by_id[entry["uuid"]]
                row.update(render_path=entry["output"], sha256=entry["output_sha256"])
                row["actions"].append(entry["step"]["action"])
        yield steps, by_id


def _accept_result(run, entry, result, records):
    if not result:
        raise ValueError("缺少经对照检查的本地 Adobe 输出")
    source = Path(result).resolve()
    info = _image(source)
    if info["size"] != entry["size"] or info["sha256"] == entry["sha256"]:
        raise ValueError("输出尺寸改变或与输入完全相同，请复核")
    if any(r.get("sha256") == info["sha256"] for r in records.values()):
        raise ValueError("此结果已用于其他步骤，请核对 Adobe 输出对应关系")
    dest = run / (entry["key"] + ".png")
    if not dest.exists():
        with source.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    if dest.resolve() != dest or _image(dest) != info:
        raise ValueError("输出冲突或写入不完整，已保留原文件")
    return {"state": "done", "sha256": info["sha256"]}


def _transition(run, command, entry, result, reason, confirmed, records):
    state = entry["state"]
    _verify_input(entry)
    if command == "approve":
        _require_confirmed(confirmed)
        if not entry["sample"] or state != "done":
            raise ValueError("仅可认可已完成并检查的同组试修图")
        return dict(state="done", sha256=entry["output_sha256"], approval=entry["profile"])
    if command == "start":
        _require_confirmed(confirmed)
        if state != "ready":
            raise ValueError("未获授权、尚待审阅或已提交，禁止重复执行")
        return {"state": "running"}
    if command == "done" and state == "running":
        return _accept_result(run, entry, result, records)
    if command in ("review", "failed", "skipped") and state in ("ready", "running"):
        if reason not in REASONS:
            raise ValueError("需要指定复核、跳过或失败原因")
        return {"state": command, "reason": reason}
    if command == "retry" and state in ("review", "failed"):
        _require_confirmed(confirmed)
        return {}
    raise ValueError(f"不能从 {state} 执行 {command}")


REASONS = {"manual": "已手工处理或需人工介入", "unnecessary": "效果已合适", "mask": "选区未通过",
           "quality": "纹理或边界需复核", "unavailable": "连接器不可用", "remote": "远端处理失败",
           "download": "结果未落盘", "identity": "照片身份不确定"}
STATES = {"ready": "待执行", "running": "处理中，请勿重发", "waiting_input": "等待上一步",
          "waiting_review": "等待试修认可", "unauthorized": "未在授权范围", "failed": "失败",
          "review": "需复核", "skipped": "已跳过", "done": "已完成"}


def _skin_groups(photos, desktop):
    """Compare the same lighting group, including untouched and rejected frames."""
    groups = {}
    for photo in photos:
        if photo["uuid"] in desktop:
            groups.setdefault(photo["style_group"], []).append(desktop[photo["uuid"]])
    for group, items in groups.items():
        if len(items) < 2:
            continue
        yield f'<h2>同组肤色对照 · {html.escape(group)}</h2>'
        yield '<p>以代表照对照肤色、曝光、白平衡与反差。未采用或未处理的照片显示显影图。</p><div>'
        for item in sorted(items, key=lambda p: not p["preview"]):
            path = item["output"] if item["state"] in ("accepted", "inspect") else item["input"]
            url = html.escape(Path(path).as_uri())
            label = ("代表照 · " if item["preview"] else "") + item["label"]
            yield (f'<a href="{url}" title="{html.escape(item["source_path"])}"><img loading="lazy" '
                   f'src="{url}" alt="{label}">{label}<br>{html.escape(Path(item["source_path"]).name)}</a>')
        yield "</div>"


def _comparison(run, steps, renders, queue, *, desktop=None, proofs=None):
    escape = html.escape
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>显影与试修对照</title>',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<style>body{max-width:1200px;margin:auto;padding:2rem;color:#1c2333;font:16px/1.6 system-ui}'
             'section{border-top:1px solid #dae0e9;margin:2rem 0;overflow-wrap:anywhere}'
             'div{display:flex;gap:1rem;overflow:auto}a{flex:1;min-width:240px;color:#4943bd}'
             'img{display:block;width:100%;height:min(55vh,580px);object-fit:contain;background:#f0f2f6}</style>',
             '<h1>显影与试修对照</h1><p>点击图片查看原尺寸。仅显示已落盘的结果。</p>']
    by_uuid = {p["uuid"]: p for p in steps["photos"]}
    if desktop is not None:
        parts.extend(_skin_groups(steps["photos"], desktop))
    tasks = {}
    for entry in queue:
        tasks.setdefault(entry["uuid"], []).append(entry)
    for r in renders:
        p = by_uuid[r["uuid"]]
        parts.append(f'<section><h2>{escape(p["style_group"])} · {"代表照" if p["preview"] else "批量"}</h2>'
                     f'<p>{escape(p["source_path"])}</p><div>')
        captions = [("输入预览", p["preview_path"]), ("Lightroom 显影", r["render_path"])]
        notes = []
        if r.get("lens_detail") and "lens_correction" in p["lightroom"][0]:
            lens = p["lightroom"][0]["lens_correction"]
            notes.append(f'镜头校正 · {lens["lens"] or "镜头未记录"} · {r["lens_detail"]}')
        notes.extend(f'{s["location"]} · 待手工复核，未应用 · {s["instruction"]}　{s["stop_when"]}'
                     for s in p["lightroom"] if s["action"] == "panel_review")
        proof_path, proof_stamp = r["render_path"], r["sha256"]
        if "hand_reference" in p:
            captions.insert(1, ("手调代表照", p["hand_reference"]))
        if comparison := p.get("style_comparison"):
            notes.append("风格匹配 · " + comparison["reason"])
            captions[:0] = [("参考图 " + escape(k), v) for k, v in comparison["references"].items()]
        if desktop is not None:
            item = desktop[p["uuid"]]
            notes.append(item["label"])
            if "assessment" in item:
                review = item["assessment"]
                notes.extend([f'全尺寸复核 · {skin.STRENGTHS[item["strength"]]} · {review["observation"]}',
                              f'构图 · {review["composition"]}', f'同组色调 · {review["tone"]}'])
            elif item["state"] == "full_size":
                notes.append("下列为预览候选，须逐张复核显影图后决定。")
            if item.get("output"):
                captions.append(("Photoshop · " + item["label"], item["output"]))
                if item["state"] in ("inspect", "accepted"):
                    proof_path, proof_stamp = item["output"], item["output_sha256"]
                label = "皮肤选区及局部对照" if item.get("skin_checks") else "局部对照"
                captions.append((label + " · 左为显影", item["proof"]))
            for step in item["steps"]:
                name = ("点修" if step["action"] == "clone_patch" else skin.describe(step)
                        if step["action"] == "skin_retouch" else portrait.describe(step))
                notes.append(f'{step["id"]} {name} · {step["location"]} · {step["observation"]} · {step["stop_when"]}')
            for event in item.get("history", []):
                changes = "、".join(f"{k} → {v}%" for k, v in event["changes"].items())
                notes.append(f'{event["folder"]} · {changes} · {event["reason"]}')
            if item.get("layers"):
                notes.append("相对方案强度 · " + "、".join(f"{k} {v}%" for k, v in item["layers"].items()))
            for check in item.get("detail_checks", []):
                notes.append(f'{check["id"]} · {portrait.AREAS[check["area"]]} · 亮度变化 {check["light_delta"]:+g}'
                             f' · 色度变化 {check["color_delta"]:g} · 边缘变化 {check["edge_delta"]:g}')
            for check in item.get("reference_checks", []):
                notes.append(f'脸与颈肩或手臂的亮度差变化 {check["face_body_light_change"]:+g}')
            for check in item.get("skin_checks", []):
                ratio = check["detail_ratio"]
                value = f"{ratio:.2f}" if ratio is not None else "原有细节不足，需看图"
                notes.append(f'{skin.AREAS[check["area"]]} · 平均亮度变化 {check["light_delta"]:+g} · '
                             f'色度变化 {check["color_delta"]:g} · 修后与修前细节强度比 {value}')
            if item.get("error"):
                notes.append(item["error"])
        for e in tasks.get(p["uuid"], []):
            step = e["step"]
            if e.get("output"):
                captions.append(("Adobe " + step["id"], e["output"]))
                proof_path, proof_stamp = e["output"], e["output_sha256"]
            status = "试修已认可" if e["approved"] else STATES[e["state"]]
            notes.append(f'{step["id"]} {LABELS[step["action"]]} · {status} {REASONS.get(e["reason"], "")}')
        if framing.delivery_enabled(steps):
            frames = frame_proofs.make(run, p, r, proof_path, proof_stamp)
            if proofs is not None:
                proofs[p["uuid"]] = frames
            notes.append("裁剪打样 · " + p["framing"]["reason"])
            for frame in frames:
                spec = frame["spec"]
                ratio = {"full": "完整原图", "original": "原比例"}.get(spec["ratio"], spec["ratio"])
                label = (f'裁剪样片 · {ratio} · 保留 {spec["area"]:.1%} · '
                         f'{spec["size"][0]} × {spec["size"][1]} px')
                captions.append((escape(label), frame["path"]))
        for label, path in captions:
            url = escape(Path(path).as_uri())
            parts.append(f'<a href="{url}"><img loading="lazy" src="{url}" alt="{label}">{label}</a>')
        parts.append("</div>")
        if desktop is not None and item.get("psd"):
            parts.append(f'<p><a href="{escape(Path(item["psd"]).as_uri())}">打开分层 PSD</a></p>')
        if desktop is not None and item.get("history"):
            parts.append("<details><summary>减弱与回退前的版本 · 仅供对照</summary>")
            for event in item["history"]:
                if event.get("psd"):
                    url = escape(Path(event["psd"]).as_uri())
                    parts.append(f'<p><a href="{url}">{escape(event["folder"])} · 旧版 PSD</a>'
                                 f'　{escape(event["reason"])}</p>')
            parts.append("</details>")
        manual = desktop[p["uuid"]].get("manual", p["photoshop"]) if desktop is not None else p["photoshop"]
        notes.extend(f'{s["id"]} {LABELS[s["action"]]} · {s["location"]}　{s["instruction"]}'
                     for s in manual if s["executor"] == "manual")
        parts.extend(f"<p>{escape(n)}</p>" for n in notes)
        parts.append("</section>")
    parts.append("</html>")
    path = run / ("photoshop.html" if desktop is not None else "comparison.html")
    _write(path, "\n".join(parts))
    return str(path)


def execute(job, command, *, run=None, actions=(), key=None, confirmed=False, result=None, reason=None):
    job = Path(job).expanduser().resolve()
    steps, digest = verified_steps(job)
    if command == "check":
        return preflight(steps)
    if not _has_identity(steps):
        raise ValueError("缺少唯一的 Lightroom 照片身份或显影指纹，请重新从 Lightroom 导出")
    if command in ("preview", "batch"):
        _require_confirmed(confirmed)
        framing.check_ready(steps)
    if (command == "preview") != (run is None):
        raise ValueError("preview 生成新编号，后续操作须指定已有 --run")
    folder = _run_path(job, run)
    with _publication_lock(folder):
        if command == "preview":
            renders = _render(job, folder, "preview", steps, digest, [])
        else:
            renders = _load_phase(folder, "preview", steps, digest)
        if (folder / "batch.json").exists():
            renders += _load_phase(folder, "batch", steps, digest)
        elif command == "batch":
            for row in renders:
                _check_image(row)
            renders += _render(job, folder, "batch", steps, digest, renders)
        path = folder / "results.json"
        records = load_json(path) if path.exists() else {}
        queue = _queue(folder, steps, renders, records, actions)
        if command not in ("preview", "batch", "queue"):
            entry = next((e for e in queue if e["key"] == key), None)
            if not entry or entry["step"]["action"] not in actions:
                raise ValueError("步骤已失效或缺少 --actions 授权范围")
            record = _transition(folder, command, entry, result, reason, confirmed, records)
            records[key] = dict(record, uuid=entry["uuid"], action=entry["step"]["action"],
                                input_sha256=entry["sha256"], attempt=entry["attempt"] + int(command == "retry"))
            _write(path, records)
            queue = _queue(folder, steps, renders, records, actions)
        proofs = {}
        report = _comparison(folder, steps, renders, queue, proofs=proofs)
        return {"run": folder.name, "report": report, "rendered": len(renders), "queue": queue,
                "lens_review": optics.review(renders),
                **({"framing_proofs": proofs} if proofs else {})}
