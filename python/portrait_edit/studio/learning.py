"""Aggregate distinct reviewed choices, never scene corrections or previously borrowed sliders."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from .. import adobe_run, memory, photoshop_run
from ..formats import digest
from .versions import Project, identity


def _choice(job, run, group, scene):
    project = Project(job)
    with adobe_run.render_session(project.job, run, require_batch=True) as (steps, folder, renders, _):
        sample = next((p for p in steps["photos"] if p["preview"] and p["style_group"] == group), None)
        if not sample:
            raise ValueError("找不到该组已审代表照")
        photo = project.photos[identity(sample)]
        if photo.get("studio_direction", {}).get("scene", scene) not in ("keep", scene):
            raise ValueError("样例题材不同，请分开学习")
        row = next(r for r in renders if r["uuid"] == photo["uuid"])
        adobe_run._check_image(row)
        if photoshop_run.enabled_for(folder):
            photoshop_run.use_results(folder, steps, {r["uuid"]: dict(r) for r in renders})
    version = project.raw.get("studio_version", {})
    if version.get("kind") in ("look", "revise", "mix"):
        parent = Project(version["parent"])
        if parent.revision != version["revision"] or parent.sources != project.sources:
            raise ValueError("原版已变化，不能用作学习样例")
        old = parent.photos[identity(photo)]
        baseline = {**(parent.sources[identity(photo)].get("current_settings") or {}), **old["global_settings"]}
        values = {}
        for slider, amount in version["applied"].get(identity(photo), {}).items():
            change = photo["setting_changes"].get(slider)
            if (change and change["status"] == "planned" and not change["at_limit"] and slider in baseline
                    and amount == round(change["final"] - baseline[slider], 8)):
                values[slider] = amount
    else:
        values = memory._example(job, group, ())["deltas"]
    if not values:
        raise ValueError("样例缺少已采用的独立风格变化")
    return identity(photo), values


def learn(*, example, scene, profile=None, confirmed=False):
    if not example or not scene.strip() or (confirmed and (not profile or not profile.strip())):
        raise ValueError("请指定学习场景，保存时还需指定档案")
    readings = defaultdict(list)
    seen = set()
    for job, run, group in example:
        key, offsets = _choice(job, run, group, scene)
        if key in seen:
            raise ValueError("请使用不同原片的代表照，避免重复计数")
        seen.add(key)
        for slider, value in offsets.items():
            readings[slider].append(value)
    support = max(2, (len(seen)*2+2)//3)
    proposal, skipped = {}, {}
    for slider, values in sorted(readings.items()):
        if len(values) >= support and (min(values) > 0 or max(values) < 0):
            proposal[slider] = round(median(values), 8)
        else:
            skipped[slider] = "样本不足或变化方向冲突"
    result = dict(status="suggestion", scene=scene, examples=len(seen), deltas=proposal, skipped=skipped,
                  counts={k: len(v) for k, v in readings.items()})
    if not confirmed:
        return result
    if not proposal:
        raise ValueError("没有足够的同向样例，未更新偏好")
    item = dict(origin="studio", note=scene + " · 已审样片共同偏好", deltas=proposal,
                example=digest([scene, sorted(seen), proposal]))
    def save(entries):
        key = digest(item)
        status = "already_saved" if key in entries else "saved"
        entries[key] = item
        return dict(id=key, status=status)
    return {**result, **memory._edit(profile, confirmed, save)}
