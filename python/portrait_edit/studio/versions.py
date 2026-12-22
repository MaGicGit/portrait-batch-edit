"""Create independent jobs from verified inputs. Never carry over renders or approvals."""
from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path
from statistics import median

from .. import adobe_run, style
from ..formats import digest, load_json, path_key
from ..plan import BOUNDS, _review_settings, validate_and_export, verified_steps


def identity(photo):
    return digest([photo["source_path"], photo.get("uuid") or "", photo.get("catalog_id") or ""])


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


class Project:
    def __init__(self, job):
        self.job = Path(job).expanduser().resolve()
        self.raw = load_json(self.job / "ai-edit-plan.json")
        self.manifest = load_json(self.job / "manifest.json")
        self.normal = load_json(self.job / "output" / "normalized-plan.json")
        self.steps, self.stamp = verified_steps(self.job)
        self.revision = self.steps["review_revision"]
        self.photos = {identity(p): p for p in self.normal["photos"]}
        self.sources = {identity(p): p for p in self.manifest["photos"]}
        self.keys = {path_key(p["source_path"]): k for k, p in self.photos.items()}
        self.groups = {g["id"]: g for g in self.normal["style_groups"]}
        self.check_inputs()

    def check_inputs(self):
        for name, obj in (("ai-edit-plan.json", self.raw), ("manifest.json", self.manifest),
                          ("output/normalized-plan.json", self.normal)):
            if digest(load_json(self.job / name)) != digest(obj):
                raise ValueError("批次内容变化，请重新打开工作台")
        if self.normal["review_revision"] != self.revision:
            raise ValueError("工作台版本已过期")

    def items(self, raw):
        return {self.keys[path_key(p["source_path"])]: p for p in raw["photos"]}

    def scope(self, group=(), photo=()):
        if group and photo:
            raise ValueError("请选择按组或按照片修改")
        if set(group) - self.groups.keys() or set(photo) - self.photos.keys():
            raise ValueError("未知的风格组或照片编号")
        return [k for k, p in self.photos.items()
                if (not group or p["style_group"] in group) and (not photo or k in photo)]

    def adjust(self, raw, changes):
        """Apply a single bounded offset per slider to the effective, already matched baseline."""
        applied, warnings = {}, []
        items = self.items(raw)
        for key, offsets in changes.items():
            item, source, old = items[key], self.sources[key], self.photos[key]
            current = dict(source.get("current_settings") or {})
            current.update(old["global_settings"])
            for name, amount in sorted(offsets.items()):
                if name not in BOUNDS or not finite(amount):
                    raise ValueError(f"不支持的滑块或增量 {name}")
                if not amount:
                    continue
                if not style.compatible(dict(source, current_settings=current), name):
                    warnings.append(f'{source["source_path"]} · {name} 无可比读数，保留原值')
                    continue
                delta = style.transfer(amount, BOUNDS[name], 1)
                if abs(delta - amount) > 1e-7:
                    warnings.append(f'{source["source_path"]} · {name} 增量限制为 {delta:+g}')
                target = round(current[name] + delta, 8)
                safe, _ = _review_settings(dict(source, current_settings=current), {name: target}, warnings)
                if name not in safe or safe[name] == current[name]:
                    continue
                item["global_settings"][name] = safe[name]
                if "style_match" in item:
                    item["style_match"]["delta"][name] = 0
                applied.setdefault(key, {})[name] = round(safe[name] - current[name], 8)
        return applied, warnings

    def fork(self, raw, kind, title, *, changes=None, warnings=(), evidence=None):
        self.check_inputs()
        if verified_steps(self.job) != (self.steps, self.stamp):
            raise ValueError("原方案发生变化，请重新检查")
        info = dict(kind=kind, title=title, parent=str(self.job), revision=self.revision,
                    applied=changes or {}, warnings=list(warnings), evidence=evidence or {})
        raw["studio_version"] = info
        folder = adobe_run._allocate(self.job / "studio", kind)
        for name in ("manifest.json", "selection.json", "sync.json", "auto.json"):
            src = self.job / name
            if src.is_file():
                (folder / name).write_bytes(src.read_bytes())
        if "style" in raw:
            name = raw["style"]["input_key"] + ".json"
            (folder / "style").mkdir()
            (folder / "style" / name).write_bytes((self.job / "style" / name).read_bytes())
        plan = folder / "ai-edit-plan.json"
        adobe_run._write(plan, raw)
        paths = validate_and_export(folder / "manifest.json", plan, folder / "output")
        new = load_json(paths["normalized_plan"])
        self.check_inputs()
        return dict(status="needs_visual_review", job=str(folder), plan=str(plan), title=title,
                    report=str(paths["report"]), review_revision=new["review_revision"],
                    changed_settings=len(info["applied"]), warnings=list(warnings) + new["warnings"])


LOOKS = {
    "natural": ("自然通透", {"Exposure2012": .08, "Shadows2012": 6, "Highlights2012": -6, "Vibrance": 3}),
    "airy": ("日系清新", {"Exposure2012": .16, "Shadows2012": 9, "Contrast2012": -6, "Blacks2012": 4,
                      "SaturationAdjustmentGreen": -8, "SaturationAdjustmentYellow": -4}),
    "cinema": ("电影质感", {"Exposure2012": -.08, "Contrast2012": 7, "Highlights2012": -12,
                        "ParametricDarks": -4, "Blacks2012": 3, "Saturation": -5}),
}


def pairs(values):
    result = {}
    for value in values:
        name, sep, number = value.partition("=")
        if not name or not sep or name in result or not finite(float(number)):
            raise ValueError("请按 名称=数值 填写，每项只写一次")
        result[name] = float(number)
    return result


def mix(weights):
    if not weights or set(weights) - LOOKS.keys() or any(not finite(w) or not 0 < w <= 100 for w in weights.values()):
        raise ValueError("请指定已知风格与正权重（不超过 100）")
    result = {}
    for name, weight in sorted(weights.items()):
        for slider, value in LOOKS[name][1].items():
            result[slider] = result.get(slider, 0) + weight * value / sum(weights.values())
    return {k: round(v, 6) if k == "Exposure2012" else round(v) for k, v in result.items()}


def revise(job, *, group=(), photo=(), look=(), delta=(), local=None, target="subject"):
    project = Project(job)
    keys = project.scope(group, photo)
    raw = deepcopy(project.raw)
    offsets = mix(pairs(look)) if look else {}
    for name, amount in pairs(delta).items():
        offsets[name] = offsets.get(name, 0) + amount
    applied, warnings = project.adjust(raw, {k: offsets for k in keys})
    if local and local.strip():
        items = project.items(raw)
        for key in keys:
            items[key].setdefault("local_adjustments", []).append(
                dict(target=target, status="proposed_not_applied", settings={}, intent="adjust",
                     instruction=local.strip(), location="逐张重新定位", observation="本批指定的局部修改",
                     stop_when="对照原图检查边界、肤色和纹理，未定位时保留"))
    elif not applied:
        raise ValueError("没有有效调整，请检查基线和滑块范围。" + "、".join(warnings[:3]))
    title = " / ".join(LOOKS[k][0] for k in pairs(look)) if look else "指定范围返修"
    return project.fork(raw, "look" if look and not delta and not local else "revise", title,
                        changes=applied, warnings=warnings,
                        evidence={"weights": pairs(look), "photos": keys})


def variants(job, *, group=(), confirmed=False):
    from ..automatic import preview
    from .desk import board
    results = [revise(job, group=group, look=[name + "=1"]) for name in LOOKS]
    response = {"status": "awaiting_review" if confirmed else "needs_visual_review", "versions": results}
    if confirmed:
        checks = [preview(result["job"]) for result in results]
        if any(c["status"] != "awaiting_preview_confirmation" for c in checks):
            return dict(response, status="needs_framing_changes", checks=checks)
        for result in results:
            result["preview"] = preview(result["job"], confirmed=True)
        response["comparison"] = board(job, compare=[(r["job"], r["preview"]["run"]) for r in results])
    return response


def samples_for(project):
    samples = []
    for group in project.groups:
        members = project.scope([group])
        stats = {}
        for k in members:
            p = project.photos[k]
            edits = p["setting_changes"]
            reasons = [name for name, v in edits.items() if v["large_change"] or v["at_limit"]]
            if p.get("photoshop_review"):
                reasons.append("局部待核实")
            if p.get("confidence", 1) < .6:
                reasons.append("判断置信度偏低")
            if any(v["selected"]["blocked"] or v["selected"]["area"] < .7
                   for v in p.get("frame_plan", {}).get("variants", {}).values() if not v["omitted"]):
                reasons.append("裁切风险")
            delta = abs(edits.get("Exposure2012", {}).get("delta") or 0)
            risk = len(reasons) + delta + .1 * len(p.get("photoshop_review", []))
            stats[k] = (risk, reasons, delta)
        center = median(v[2] for v in stats.values())
        def rank(k):
            p = project.photos[k]
            return (abs(stats[k][2] - center) + .25 * stats[k][0] - p.get("score", 0)/100
                    - p.get("confidence", .5), not p["preview"], p["manifest_order"])
        pinned = (group in project.normal.get("sync_input", {}).get("samples", {})
                  or any(v.get("sync") for k in members for v in
                         project.photos[k].get("framing", {}).get("overrides", {}).values()))
        normal = (next(k for k in members if project.photos[k]["preview"]) if pinned
                  else min(members, key=rank))
        candidate = max((k for k in members if k != normal), key=lambda k: stats[k][0], default=None)
        samples.append(dict(group=group, typical=normal, pinned=pinned, risk=candidate,
                            reasons=(stats[candidate][1] or ["相对调整幅度"]) if candidate else []))
    return samples


def samples(job, *, extra=False):
    project = Project(job)
    raw = deepcopy(project.raw)
    items = project.items(raw)
    choices = samples_for(project)
    for choice in choices:
        group, typical, risk = choice["group"], choice["typical"], choice["risk"]
        for k in project.scope([group]):
            items[k]["preview"] = k == typical
        if extra and risk:
            # The plugin requires exactly one sample per group. Keep the original style values.
            label = group + "-risk"
            while any(g["id"] == label for g in raw["style_groups"]):
                label += "-2"
            raw["style_groups"].append(dict(project.groups[group], id=label, rationale="额外打样 · " +
                                            "、".join(choice["reasons"])))
            items[risk].update(style_group=label, preview=True, studio_origin_group=group)
    return {**project.fork(raw, "sample", "代表照与风险打样" if extra else "优化代表照",
                           evidence={"choices": choices}), "choices": choices}


def restore(job):
    project = Project(job)
    return project.fork(deepcopy(project.raw), "restore", "从旧版恢复")


def compare(job, other):
    left, right = Project(job), Project(other)
    if left.sources != right.sources:
        raise ValueError("版本的原片或显影基线不一致")
    rows = []
    for k, before in left.photos.items():
        after = right.photos[k]
        compare_fields = ("style_group", "preview", "global_settings", "local_adjustments", "photoshop_review",
                          "framing", "frame_plan", "notes", "studio_direction")
        diff = {f: [before.get(f), after.get(f)] for f in compare_fields if before.get(f) != after.get(f)}
        if diff:
            rows.append(dict(photo=k, source_path=before["source_path"], changes=diff))
    return {"before": left.revision, "after": right.revision, "photos": rows, "changed": len(rows)}
