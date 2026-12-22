"""Report-to-delivery workflow. The active Codex conversation supplies the visual plan."""

from __future__ import annotations

import json
from pathlib import Path

from . import adobe_run, photoshop_run, style
from .contact_sheets import make_contact_sheets
from .delivery import export_final, output_settings
from .formats import digest, load_json
from .lightroom_export import export_lightroom
from .plan import validate_and_export
from .ratings import inspect_ratings, select_ratings
from .scanner import scan_lightroom_manifest


def start(source, *, stars=None, snapshot=None, source_root=None, rating_source="final", latest=False,
          skip=(), workdir=None, file_format="jpeg", quality=None, destination=None, profile=None, long_edge=None,
          reference=(), preferences=None):
    settings = output_settings(file_format, quality, destination, profile=profile, long_edge=long_edge)
    options = dict(stars=stars, source_root=source_root, rating_source=rating_source, latest=latest)
    if stars is None or snapshot is None:
        stats = inspect_ratings(source, **options)
        if stats["status"] != "ready" or stars is None:
            if stats["status"] == "ready":
                stats["status"] = "choose_stars"
            return {**stats, "output": settings}
        snapshot = stats["snapshot"]
    selection = select_ratings(source, snapshot=snapshot, skip=skip, **options)
    inputs = style.resolve_inputs(reference, preferences) if reference or preferences else None
    lr = export_lightroom(workdir, selection=selection)
    job = lr.parent
    manifest = scan_lightroom_manifest(lr, job)
    make_contact_sheets(manifest, job / "contact-sheets")
    config = {"schema_version": "auto/1", "manifest_digest": digest(load_json(manifest)), "output": settings}
    direction = {}
    if inputs:
        config["style_required"] = True
        direction["style"] = style.freeze(job, *inputs)
    with (job / "auto.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(config, stream, ensure_ascii=False, sort_keys=True, indent=2)
    return {"status": "needs_visual_plan", "job": str(job), "manifest": str(manifest),
            **direction,
            "index": str(job / "contact-sheets" / "index.json"), "plan": str(job / "ai-edit-plan.json"),
            "photo_count": len(selection["photos"]), "composite_groups": selection["composite_groups"],
            "skipped": selection["skipped"], "output": settings}


def _settings(job, file_format=None, quality=None, destination=None, profile=None, long_edge=None):
    config = job / "auto.json"
    saved = {}
    if config.exists():
        data = load_json(config)
        if (data.get("schema_version") != "auto/1"
                or data.get("manifest_digest") != digest(load_json(job / "manifest.json"))):
            raise ValueError("自动出片配置与本批清单不一致，请核对批次目录")
        saved = data.get("output")
        fields = {"format", "quality", "destination"}
        if not isinstance(saved, dict) or set(saved) not in (fields, fields | {"profile", "long_edge"}):
            raise ValueError("自动出片配置不完整，请检查 auto.json")
    return output_settings(file_format, quality, destination, defaults=saved, profile=profile, long_edge=long_edge)


def preview(job, *, confirmed=False, photoshop=False):
    job = Path(job).expanduser().resolve()
    settings = _settings(job)
    plan = job / "ai-edit-plan.json"
    if not plan.is_file():
        raise ValueError("请先在当前 Codex 对话逐张查看预览并生成 ai-edit-plan.json")
    if ((job / "auto.json").exists() and load_json(job / "auto.json").get("style_required")
            and "style" not in load_json(plan)):
        raise ValueError("本批指定了参考图或偏好，请逐张看图并填写风格匹配方案")
    paths = validate_and_export(job / "manifest.json", plan, job / "output")
    check = adobe_run.execute(job, "check")
    if not check["lightroom_identity"]:
        raise ValueError("缺少完整的 Lightroom 照片身份，请重新导出预览")
    result = {"job": str(job), "output": settings, "plan_report": str(paths["report"]),
              "photo_count": len(check["photos"]), "representatives": sum(p["preview"] for p in check["photos"]),
              "lightroom_review": [dict(source_path=p["source_path"], uuid=p["uuid"], **s)
                                   for p in check["photos"] for s in p["lightroom_review"]],
              "develop_revision": check["develop_revision"]}
    if "framing" in check:
        result["framing"] = check["framing"]
    if photoshop:
        missing = [p["source_path"] for p in check["photos"] if p["assessment"] == "missing"]
        if missing:
            raise ValueError("请逐张看图并补齐 photoshop_review，尚未评估 " + "、".join(missing))
        result["photoshop_planned"] = sum(bool(p["desktop"]) for p in check["photos"])
        result["retouch_strength"] = check["retouch_strength"]
        areas = [(p["uuid"], s) for p in check["photos"] for s in p["desktop"] if s["action"] == "skin_retouch"]
        if areas:
            result.update(skin_regions=len(areas), skin_photos=len({uuid for uuid, _ in areas}))
    if not confirmed:
        if (check.get("framing", {}).get("mode") == "deliver" and check["framing"]["blocked"]):
            return {**result, "status": "needs_framing_changes"}
        return {**result, "status": "awaiting_preview_confirmation"}
    run = adobe_run.execute(job, "preview", confirmed=confirmed)
    if photoshop:
        return {**result, **photoshop_run.execute(job, run["run"], apply=True)}
    return {**result, "status": "awaiting_review", "run": run["run"], "comparison": run["report"],
            "lens_review": run["lens_review"],
            **({"framing_proofs": run["framing_proofs"]} if "framing_proofs" in run else {})}


def _inspection(job, result, enabled):
    if not enabled:
        return result
    from .studio.desk import board
    try:
        result["inspection"] = board(job, delivery=result["manifest"])
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        # The delivery has already been verified and published. Never repeat it on an audit error.
        result["inspection_error"] = str(exc)
    return result


def finish(job, run, *, reviewed=False, photoshop=False, audit=False, **options):
    if not reviewed:
        raise ValueError("请先查看本次代表照，明确认可本版效果并确认批量出片")
    job = Path(job).expanduser().resolve()
    settings = _settings(job, **options)
    reviewed_version = photoshop_run.before_batch(job, run, photoshop)
    batch = adobe_run.execute(job, "batch", run=run, confirmed=reviewed)
    if photoshop:
        state = photoshop_run.execute(job, run, apply=True, batch=True, reviewed_version=reviewed_version)
        if state["status"] != "ready_for_export":
            return {**state, "output": settings}
        batch["report"] = state["comparison"]
    return _inspection(job, {**export_final(job, run, settings), "comparison": batch["report"]}, audit)


def export(job, run, *, include_adobe=False, lightroom_only=False, audit=False, **options):
    job = Path(job).expanduser().resolve()
    result = export_final(job, run, _settings(job, **options), include_adobe=include_adobe,
                          lightroom_only=lightroom_only)
    return _inspection(job, result, audit)
