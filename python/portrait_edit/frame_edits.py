"""Import offline report edits into a fresh, unapproved job."""

from __future__ import annotations

from pathlib import Path

from . import adobe_run, framing
from .formats import load_json, path_key
from .plan import SCHEMA, validate_and_export, verified_steps


def import_edits(job, edits):
    job = Path(job).expanduser().resolve()
    raw = load_json(job / "ai-edit-plan.json")
    steps, stamp = verified_steps(job)
    payload = load_json(edits)
    if ("framing" not in steps or set(payload) != {"schema_version", "review_revision", "edits"}
            or payload["schema_version"] != "frame-edits/1" or payload["review_revision"] != steps["review_revision"]
            or not isinstance(payload["edits"], list) or not payload["edits"]):
        raise ValueError("手调文件为空或不属于本版报告")
    known = {p["source_path"]: p for p in steps["photos"]}
    inputs = {path_key(p["source_path"]): p for p in raw["photos"]}
    seen = set()
    for row in payload["edits"]:
        if not isinstance(row, dict) or set(row) != {"source_path", "uuid", "ratio", "edit"}:
            raise ValueError("手调行字段无效")
        path, ratio, edit = row["source_path"], row["ratio"], row["edit"]
        photo = known.get(path)
        if (not photo or row["uuid"] != photo["uuid"] or (path, ratio) in seen
                or ratio not in steps["framing"]["ratios"] or ratio == "full"):
            raise ValueError("手调身份、画幅不符或重复提交")
        seen.add((path, ratio))
        inputs[path_key(path)]["framing"].setdefault("overrides", {})[ratio] = edit
    error = next(SCHEMA.iter_errors(raw), None)
    if error:
        raise ValueError(f"手调框无效 · {error.json_path} · {error.message}")
    if verified_steps(job) != (steps, stamp):
        raise ValueError("导入期间方案已变化，请重新检查")
    folder = adobe_run._allocate(job / "framing", "edit")
    for name in ("manifest.json", "selection.json", "auto.json", "sync.json"):
        if (job / name).is_file():
            (folder / name).write_bytes((job / name).read_bytes())
    if "style" in raw:
        name = raw["style"]["input_key"] + ".json"
        (folder / "style").mkdir()
        (folder / "style" / name).write_bytes((job / "style" / name).read_bytes())
    plan = folder / "ai-edit-plan.json"
    adobe_run._write(plan, raw)
    paths = validate_and_export(folder / "manifest.json", plan, folder / "output")
    summary = framing.summary(load_json(paths["normalized_plan"]))
    return dict(status="needs_framing_changes" if summary["blocked"] else "needs_visual_review",
                job=str(folder), plan=str(plan), report=str(paths["report"]), framing=summary, changed=len(seen))
