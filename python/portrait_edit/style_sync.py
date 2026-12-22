"""Read a Lightroom preview edit and propose a new, independent review job."""

from __future__ import annotations

import math
from pathlib import Path

from . import adobe_run, style
from .formats import digest, load_json, path_key
from .lightroom_export import request_copies
from .plan import BOUNDS, _review_settings, validate_and_export, verified_steps


def _readback(row, source, photo, sliders, warnings):
    path = source["source_path"]
    if (row["basis"] not in ("estimated", "readback") or row["unsupported"] not in ("yes", "no", "unknown")
            or not row["original_stamp"]):
        raise ValueError(f"代表照缺少有效的初始读数 · {path}")
    if row["basis"] == "estimated":
        warnings.append(f"{path} · 旧插件未记录实际读数，按原片和已核验显影目标估算，忽略滑块舍入误差")
    if row["unsupported"] != "no":
        warnings.append(f"{path} · 可能含裁切、配置文件、局部调整等变化，仅同步支持的全局滑块")
    changes = {}
    if row["original_stamp"] == row["copy_stamp"]:
        return changes
    for key in sorted(BOUNDS):
        first, last = row.get("before_" + key), row.get("after_" + key)
        if not first or not last:
            if first != last:
                warnings.append(f"{path} · {key} 缺少前后可比读数，跳过")
            continue
        before, hand = float(first), float(last)
        if not math.isfinite(before) or not math.isfinite(hand):
            raise ValueError(f"手调读数无效 · {path} · {key}")
        tolerance = {"Exposure2012": .00501, "SharpenRadius": .05001}.get(key, .50001)
        expected = photo["global_settings"].get(key)
        if expected is not None and abs(before - expected) > tolerance:
            raise ValueError(f"手调前读数与代表照初稿不符 · {path} · {key}")
        if abs(hand - before) <= (tolerance if row["basis"] == "estimated" else 1e-8):
            continue
        if sliders and key not in sliders:
            continue
        if not style.compatible(source, key):
            warnings.append(f"{path} · {key} 无可用基线，未同步")
            continue
        # An out-of-range inherited value must never be forced back across the intended change.
        current = {**source["current_settings"], key: before}
        safe, _ = _review_settings({**source, "current_settings": current}, {key: hand}, warnings)
        if key in safe and safe[key] != before:
            changes[key] = {"before": before, "hand": hand, "target": safe[key],
                            "delta": round(safe[key] - before, 8)}
    if not changes:
        warnings.append(f"{path} · 未发现选定范围内可同步的滑块变化")
    return changes


def _adjust(item, source, photo, sample, strength, warnings):
    changes = {}
    for key, change in sample["changes"].items():
        if not style.compatible(source, key):
            warnings.append(f"{source['source_path']} · {key} 缺少可比读数，未同步")
            continue
        old = photo["global_settings"].get(key, source["current_settings"][key])
        if photo["preview"]:
            target = change["target"]
        else:
            correction = style.transfer(change["delta"], BOUNDS[key], strength)
            if not correction:
                continue
            if correction != round(change["delta"] * strength, 8):
                warnings.append(f"{source['source_path']} · {key} 同组变化量限制为 {correction:+g}")
            request = round(old + correction, 8)
            current = {**source["current_settings"], key: old}
            safe, _ = _review_settings({**source, "current_settings": current}, {key: request}, warnings)
            target = safe.get(key, old)
        if target == old:
            continue
        changes[key] = {"previous": old, "hand": change["hand"], "target": target}
        item["global_settings"][key] = target
        # A synced absolute value supersedes both the reference offset and the profile hint.
        if "style_match" in item:
            item["style_match"]["delta"][key] = 0
    if changes:
        item["manual_sync"] = {"representative": sample["source_path"], "changes": changes}
    return bool(changes)


def sync(job, *, run=None, group=(), slider=(), strength=1.0, framing=False):
    job = Path(job).expanduser().resolve()
    if not math.isfinite(strength) or not 0 <= strength <= 1:
        raise ValueError("同组同步力度必须在 0～1 之间")
    steps, stamp = verified_steps(job)
    if not adobe_run._has_identity(steps):
        raise ValueError("同步需要完整的 Lightroom 原片身份和显影指纹")
    if set(group) - {p["style_group"] for p in steps["photos"]} or set(slider) - BOUNDS.keys():
        raise ValueError("指定了不存在的风格组或滑块")
    previous = {}
    if run is not None:
        folder = adobe_run._run_path(job, run)
        for row in adobe_run._load_phase(folder, "preview", steps, stamp):
            adobe_run._check_image(row)
            previous[row["uuid"]] = row
    raw = load_json(job / "ai-edit-plan.json")
    manifest = load_json(job / "manifest.json")
    normalized = load_json(job / "output" / "normalized-plan.json")
    by_path = {path_key(p["source_path"]): p for p in normalized["photos"]}
    sources = {p["uuid"]: p for p in manifest["photos"]}
    folder = adobe_run._allocate(job / "style", "sync")
    try:
        request_copies(job / "output", folder, "sync", stamp, steps["csv_revision"], [])
    except RuntimeError as exc:
        if "无效副本请求" in str(exc):
            raise RuntimeError("请安装并重新载入 0.6 或更新版 Lightroom 插件后再同步") from exc
        raise
    if (verified_steps(job) != (steps, stamp) or digest(load_json(job / "manifest.json")) != digest(manifest)
            or digest(load_json(job / "ai-edit-plan.json")) != digest(raw)):
        raise ValueError("读取手调期间原方案或清单已改变，请重新核对")
    rows = adobe_run._read_manifest(folder, "preview", steps, stamp, sync=True)
    warnings, samples = [], {}
    for row in rows:
        old = previous.get(row["uuid"])
        if old and (row["copy_uuid"] != old["copy_uuid"] or row["original_stamp"] != old["copy_stamp"]):
            raise ValueError("手调代表照与指定执行编号的原始副本不符")
        photo = by_path[path_key(row["source_path"])]
        name = photo["style_group"]
        if group and name not in group:
            continue
        # Crop-only requests must not propagate unrelated Develop changes.
        changes = {} if framing and not slider else _readback(row, sources[row["uuid"]], photo, slider, warnings)
        samples[name] = {"source_path": photo["source_path"], "uuid": row["uuid"],
                         "copy_uuid": row["copy_uuid"], "stamp": row["copy_stamp"], "basis": row["basis"],
                         "before_path": old["render_path"] if old else None, "render_path": row["render_path"],
                         **adobe_run._image(Path(row["render_path"])), "changes": changes}
    updated = 0
    for item in raw["photos"]:
        photo = by_path[path_key(item["source_path"])]
        sample = samples.get(photo["style_group"])
        if sample and sample["changes"]:
            updated += _adjust(item, sources[photo["uuid"]], photo, sample, strength, warnings)
    info = {"schema_version": "style-sync/1", "parent": str(job), "parent_run": run, "samples": samples,
            "parent_revision": steps["develop_revision"], "strength": strength, "changed_photos": updated,
            "manifest_digest": digest(manifest), "warnings": warnings}
    if framing:
        info["framing"] = True
    adobe_run._write(folder / "sync.json", info)
    if not updated and not framing:
        return {**info, "status": "no_supported_changes", "directory": str(folder)}

    # Keep the entire former job addressable, including its reviewed CSVs, PSDs and exports.
    # The original manifest uses absolute paths. The new job has no inherited runs or approvals.
    for name in ("manifest.json", "auto.json", "selection.json"):
        path = job / name
        if path.is_file():
            (folder / name).write_bytes(path.read_bytes())
    if "style" in raw:
        name = raw["style"]["input_key"] + ".json"
        (folder / "style").mkdir()
        (folder / "style" / name).write_bytes((job / "style" / name).read_bytes())
    raw["sync_key"] = digest(info)
    for item in raw["photos"]:
        obs = item.get("framing", {})
        previous_targets = obs.pop("hand_target", {})
        if not previous_targets or (framing and item["style_group"] in samples):
            continue
        # A later slider sync has its own receipt. Carry the earlier representative's
        # solved framing forward, without requiring a fresh crop observation.
        previous = by_path[path_key(item["source_path"])]["frame_plan"]["variants"]
        for ratio in previous_targets:
            chosen = previous[ratio]["selected"]["edit"]
            obs.setdefault("overrides", {}).setdefault(ratio, dict(chosen, sync=True))
    plan = folder / "ai-edit-plan.json"
    adobe_run._write(plan, raw)
    if framing:
        return {**info, "status": "needs_framing_observation", "job": str(folder), "plan": str(plan)}
    paths = validate_and_export(folder / "manifest.json", plan, folder / "output")
    new = load_json(paths["normalized_plan"])
    if new["develop_revision"] == steps["develop_revision"]:
        raise ValueError("同步没有产生新的有效显影目标，请核对手调幅度与限幅")
    return {**info, "status": "needs_visual_review", "job": str(folder), "plan": str(plan),
            "develop_revision": new["develop_revision"],
            "report": str(paths["report"])}
