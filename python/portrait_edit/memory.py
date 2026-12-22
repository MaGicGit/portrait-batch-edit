"""User-approved, local style examples. The library contains no image data or job paths."""

from __future__ import annotations

import math
from pathlib import Path
from statistics import median

from . import adobe_run
from .formats import digest, load_json
from .plan import BOUNDS, _publication_lock, verified_steps


def _library():
    return Path.home() / "PortraitBatchEdit" / "preferences.json"


def _read():
    path = _library()
    if not path.exists():
        return {}
    data = load_json(path)
    if data.get("schema_version") != "preferences/1" or not isinstance(data.get("profiles"), dict):
        raise ValueError("偏好档案版本或内容异常，请核对 preferences.json")
    for name, examples in data["profiles"].items():
        if not name.strip() or not isinstance(examples, dict) or not examples:
            raise ValueError("偏好档案缺少名称或记录")
        for key, entry in examples.items():
            if (not isinstance(entry, dict) or key != digest(entry)
                    or not isinstance(entry.get("note"), str) or not isinstance(entry.get("deltas"), dict)
                    or any(k not in BOUNDS or isinstance(v, bool) or not isinstance(v, (float, int))
                           or not math.isfinite(v) for k, v in entry["deltas"].items())):
                raise ValueError("偏好记录已更改或无效，请核对 preferences.json")
    return data["profiles"]


def _summary(profile, examples):
    if not examples:
        raise ValueError(f"找不到偏好档案 {profile}")
    notes, readings = [], {}
    for key in sorted(examples):
        entry = examples[key]
        if entry["note"] and entry["note"] not in notes:
            notes.append(entry["note"])
        for slider, value in entry["deltas"].items():
            readings.setdefault(slider, []).append(value)
    return {"profile": profile, "version": digest(examples), "count": len(examples),
            "notes": notes, "deltas": {k: round(median(v), 8) for k, v in readings.items()},
            "sample_counts": {k: len(v) for k, v in readings.items()}}


def profile_summary(profile):
    return _summary(profile, _read().get(profile))


def profiles(*, profile=None):
    records = _read()
    if profile is not None:
        return {**_summary(profile, records.get(profile)), "entries": records[profile]}
    return {"library": str(_library()), "profiles": {name: len(entries) for name, entries in records.items()}}


def _example(job, group, sliders):
    job = Path(job).expanduser().resolve()
    steps, _ = verified_steps(job)
    normalized = load_json(job / "output" / "normalized-plan.json")
    reps = [p for p in normalized["photos"] if p["preview"] and p["style_group"] == group]
    if len(reps) != 1:
        raise ValueError("请选择包含已认可代表照的风格组")
    rep = reps[0]
    evidence = {"group": group, "revision": steps["develop_revision"]}
    if "sync_input" in normalized:
        record = normalized["sync_input"]
        sample = record["samples"].get(group)
        if not sample or sample["sha256"] != adobe_run._hash_file(Path(sample["render_path"])):
            raise ValueError("手调记录已失效，请核对同步后的方案和代表照")
        changes = sample["changes"]
        values = {}
        for key, edit in rep.get("manual_sync", {}).get("changes", {}).items():
            if key not in changes:
                continue
            original = changes[key]
            if (original["target"] != rep["global_settings"].get(key) or original["hand"] != edit["hand"]
                    or original["target"] != edit["target"] or original["target"] != original["hand"]):
                continue  # Never learn an unsupported or clamped change.
            values[key] = round(original["target"] - original["before"], 8)
        origin = "manual"
    else:
        # Exclude scene correction and any offsets borrowed from an earlier profile.
        values = {key: change["delta"] for key, change in rep.get("style_trace", {}).items()
                  if change["origin"] == "visual" and change["delta"]
                  and rep["setting_changes"].get(key, {}).get("status") == "planned"}
        origin = "visual"
    if sliders:
        if set(sliders) - values.keys():
            raise ValueError("指定滑块没有可记忆的已采用变化")
        values = {k: values[k] for k in sliders}
    if not values:
        raise ValueError("该组没有可记忆的手调或看图增量，可仅用 --note 保存文字偏好")
    return {"origin": origin, "example": digest(evidence), "deltas": values}


def _edit(profile, confirmed, action):
    if not confirmed or not profile.strip():
        raise ValueError("修改个人偏好需要指定档案并取得用户明确同意")
    folder = _library().parent
    folder.mkdir(parents=True, exist_ok=True)
    with _publication_lock(folder):
        records = _read()
        entries = records.get(profile, {})
        result = action(entries)
        if entries:
            records[profile] = entries
        else:
            records.pop(profile, None)
        adobe_run._write(_library(), {"schema_version": "preferences/1", "profiles": records})
        return {"profile": profile, "count": len(entries), **result}


def remember(*, profile, note="", job=None, group=None, slider=(), replace=None, confirmed=False):
    if (job is None) != (group is None) or (not job and (slider or not note.strip())):
        raise ValueError("请给出文字偏好，或同时指定已认可的批次与风格组")
    data = _example(job, group, slider) if job else {"origin": "note", "deltas": {}}

    def add(entries):
        original = None
        if replace is not None:
            if replace not in entries:
                raise ValueError("找不到待修改的偏好记录")
            original = entries.pop(replace)
        entry = {**(original if original and not job else data), "note": note.strip()}
        key = digest(entry)
        if key in entries:
            return {"status": "already_saved", "id": key}
        entries[key] = entry
        return {"status": "updated" if original else "saved", "id": key}

    return _edit(profile, confirmed, add)


def forget(*, profile, entry=None, reset=False, confirmed=False):
    def remove(entries):
        if not entries or bool(entry) == reset:
            raise ValueError("请选择已有档案及一条偏好记录，或重置该档案")
        if reset:
            entries.clear()
        elif entry in entries:
            del entries[entry]
        else:
            raise ValueError("找不到对应的偏好记录")
        return {"status": "forgotten"}

    return _edit(profile, confirmed, remove)
