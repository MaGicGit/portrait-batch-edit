from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath

from jsonschema import Draft202012Validator

from . import framing, optics, style
from .adobe_steps import build_steps, write_steps
from .formats import digest as _digest, load_json, path_key as _norm_path
from .report import write_report
from .scanner import read_lightroom_manifest

RESOURCES = Path(__file__).parent
BOUNDS = optics.DEVELOP["settings"]
SCHEMA = Draft202012Validator(json.loads((RESOURCES / "edit-plan.schema.json").read_text("utf-8")))
IDENTITY_FIELDS = ("source_path", "uuid", "catalog_id", "develop_stamp", "style_group")
CSV_FIELDS = ["revision", *IDENTITY_FIELDS, "representative", *BOUNDS, *optics.TARGETS]
# The last numeric slider exported by plugin 0.7. Old deliveries can still be verified.
PRE_OPTICS_FIELDS = CSV_FIELDS[:CSV_FIELDS.index("ParametricHighlights") + 1]
REVIEW_DETAILS = ("location", "observation", "stop_when")


def _review_settings(source, requested, warnings):
    path = source["source_path"]
    baseline = source.get("current_settings")
    safe, changes = {}, {}
    for name, value in requested.items():
        if name not in BOUNDS:
            raise ValueError(f"{path}: unsupported Develop setting {name}")
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            raise ValueError(f"{path}: {name} must be a finite number")
        if name in {"Temperature", "Tint"} and source.get("file_format", "").upper() in {
            "JPG", "JPEG", "TIFF", "PNG", "PSD"
        }:
            raise ValueError(f"{path}: use IncrementalTemperature / IncrementalTint for rendered files")
        if baseline is not None and name not in baseline:
            raise ValueError(f"{path}: {name} is unavailable for this photo")
        current = baseline[name] if baseline is not None else None
        if baseline is not None and (isinstance(current, bool) or not isinstance(current, (int, float))
                                     or not math.isfinite(current)):
            raise ValueError(f"{path}: invalid baseline for {name}")
        limits = BOUNDS[name]
        low, high = limits["min"], limits["max"]
        final = max(low, min(high, value))
        status = "planned"
        if final != value:
            status = "clamped"
            if current is not None and not min(current, value) <= final <= max(current, value):
                warnings.append(f"{path} · {name}: {value} → {final}，超出原定调整方向或幅度，跳过并沿用 {current}")
                status, final = "skipped", current
            else:
                warnings.append(f"{path} · {name}: {value} → {final}")
        if status != "skipped":
            safe[name] = final
        delta = round(final - current, 8) if current is not None else None
        threshold = limits.get("review_delta", (high - low) / 4)
        changes[name] = {"current": current, "requested": value, "final": final, "delta": delta,
                         "status": status, "large_change": delta is not None and abs(delta) >= threshold,
                         "at_limit": status != "planned" or (value in (low, high) and delta != 0)}
    return safe, changes


def _normalize(manifest, plan, *, job=None, legacy=False):
    error = next(SCHEMA.iter_errors(plan), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    inputs = style.load_inputs(job, manifest, plan)
    if ("framing_revision" in plan or "frame_sequence" in plan
            or any("frame_plan" in p for p in plan["photos"])):
        raise ValueError("请使用原始构图观察，不能直接导入已计算的构图结果")
    if "style_input" in plan or "sync_input" in plan or any("style_trace" in item for item in plan["photos"]):
        raise ValueError("请用原始 ai-edit-plan.json，不能将已计算风格的方案再次作为输入")
    receipt = {}
    if "sync_key" in plan:
        receipt = load_json(job / "sync.json")
        if (receipt.get("schema_version") != "style-sync/1" or _digest(receipt) != plan["sync_key"]
                or receipt.get("manifest_digest") != _digest(manifest)):
            raise ValueError("手调记录与同步批次不符，请核对 sync.json 和方案")
    groups = [g["id"] for g in plan["style_groups"]]
    if len(groups) != len(set(groups)):
        raise ValueError("Duplicate style group ID")
    known, preview_sources = {}, {}
    for position, photo in enumerate(manifest["photos"]):
        source_path = photo["source_path"]
        if not (Path(source_path).is_absolute() or PureWindowsPath(source_path).is_absolute()):
            raise ValueError(f"清单缺少原片的完整路径 {source_path}")
        key = _norm_path(source_path)
        if key in known:
            raise ValueError(f"Ambiguous source in manifest: {photo['source_path']}")
        known[key] = (position, photo)
        if photo.get("preview_path"):
            if not Path(photo["preview_path"]).is_absolute():
                raise ValueError(f"清单缺少预览的完整路径 {source_path} / {photo['preview_path']}")
            preview_key = _norm_path(photo["preview_path"])
            if preview_key in preview_sources:
                raise ValueError(f"同一预览对应两张原片：{preview_sources[preview_key]} / {photo['source_path']}")
            preview_sources[preview_key] = photo["source_path"]

    normalized, warnings = [], list(receipt.get("warnings", []))
    for item in plan["photos"]:
        path = item["source_path"]
        match = known.pop(_norm_path(path), None)
        if match is None:
            raise ValueError(f"Unknown or repeated photo: {path}")
        position, source = match
        if not source.get("preview_path") or not Path(source["preview_path"]).is_file():
            raise ValueError(f"Missing preview for {path}. Export a Lightroom preview first.")
        supplied = _norm_path(item["preview_path"])
        if supplied != _norm_path(source["preview_path"]):
            owner = preview_sources.get(supplied)
            raise ValueError(f"预览与原片不匹配 {path}\n清单预览 {source['preview_path']}\n方案预览 {item['preview_path']}"
                             + (f"\n该预览属于 {owner}" if owner else ""))
        if item.get("uuid") and item["uuid"] != source.get("uuid"):
            raise ValueError(f"{path}: 方案 UUID 与清单不匹配")
        if item["style_group"] not in groups:
            raise ValueError(f"Unknown group for {path}: {item['style_group']}")
        if "lens_correction" in item:
            raise ValueError(f"{path} · 镜头校正由清单逐张生成，请勿手填配置文件或使用已归一化的方案")
        requested = item["global_settings"]
        if inputs:
            base, _ = _review_settings(source, requested, [])
            requested, trace = style.match(inputs, source, item, base, BOUNDS, warnings)
            item = {**item, "style_trace": trace}
        safe, changes = _review_settings(source, requested, warnings)
        normalized.append({**item, "source_path": source["source_path"],
                           "preview_path": source["preview_path"], "global_settings": safe,
                           **({} if legacy else {"lens_correction": optics.plan(source)}),
                           "setting_changes": changes, "captured_at": source.get("captured_at"),
                           "manifest_order": position,
                           **{k: source.get(k) or "" for k in ("uuid", "catalog_id", "develop_stamp")}})
        # Culling labels come only from the matched Lightroom export, never from model scores.
        normalized[-1].pop("culling", None)
        if "selection" in manifest:
            if not source.get("culling"):
                raise ValueError(f"原片缺少选片记录 {path}")
            normalized[-1]["culling"] = source["culling"]
    if known:
        raise ValueError("Plan is missing photos: " + ", ".join(p["source_path"] for _, p in known.values()))

    reps = {}
    for item in normalized:
        group = item["style_group"]
        rank = (item.get("preview", False), item.get("score", 0), -item["manifest_order"])
        if group not in reps or rank > reps[group][0]:
            reps[group] = rank, item
    if set(reps) != set(groups):
        raise ValueError("Every declared group needs at least one photo")
    for item in normalized:
        item["preview"] = item is reps[item["style_group"]][1]
        if item["preview"] and receipt:
            sample = receipt["samples"].get(item["style_group"])
            if sample and (item["uuid"] != sample["uuid"] or item["source_path"] != sample["source_path"]):
                raise ValueError("同步记录与代表照身份不符，请核对风格组和原片")
    # Preserve older validated jobs byte-for-byte when they have no skin recipes.
    if "retouch_strength" not in plan and any(
            r.get("photoshop_action", {}).get("action") in ("skin_retouch", "portrait_detail", "clone_region")
            for p in normalized for r in p.get("photoshop_review", [])):
        plan = {**plan, "retouch_strength": "natural"}
    return {**{k: v for k, v in plan.items() if k not in ("develop_revision", "review_revision", "legacy_csv_revision", "selection")},
            **({"style_input": inputs} if inputs else {}),
            **({"sync_input": receipt} if receipt else {}),
            **({"selection": manifest["selection"]} if "selection" in manifest else {}),
            "photos": normalized, "warnings": warnings}


def _application_row(photo):
    # Represent equivalent slider inputs (including signed zero) identically in both CSVs.
    return {**{k: photo[k] for k in IDENTITY_FIELDS}, "representative": int(photo["preview"]),
            **photo.get("lens_correction", {}).get("settings", {}),
            **{k: float(v) or 0.0 for k, v in photo["global_settings"].items()}}


@contextmanager
def _publication_lock(out):
    # A stable lock inode is shared by simultaneous validators and released on process exit.
    with (out / ".validate.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _publish(stage, out, names):
    replaced = []
    try:
        for name in names:
            new, old = stage / name, out / name
            if not new.is_file():
                continue  # A verified legacy CSV stays in place.
            backup = stage / (name + ".previous")
            if old.is_file():
                previous = old.read_bytes()
                if previous == new.read_bytes():
                    continue
                backup.write_bytes(previous)
            os.replace(new, old)
            replaced.append((old, backup))
    except OSError:
        # In particular, a review CSV may be open in Excel on Windows.
        for old, backup in reversed(replaced):
            if backup.exists():
                os.replace(backup, old)
            else:
                os.replace(old, stage / old.name)
        raise


def _csv_matches(out, rows, revision):
    fields = CSV_FIELDS if "LensProfileEnable" in rows[0] else PRE_OPTICS_FIELDS

    def read(name):
        with (out / name).open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != fields:
                raise ValueError("unexpected CSV header")
            return list(reader)

    full = read("apply-plan.csv")
    if read("preview-plan.csv") != [r for r in full if r["representative"] == "1"]:
        return False
    actual = []
    for row in full:
        if (row["revision"] != revision or row["representative"] not in ("0", "1")
                or None in row or None in row.values()):
            return False
        if any(row[k] != str(v) for k, v in optics.TARGETS.items() if k in fields):
            return False
        actual.append({**{k: row[k] for k in IDENTITY_FIELDS}, "representative": int(row["representative"]),
                       **{k: v for k, v in optics.TARGETS.items() if k in fields},
                       **{k: float(row[k]) for k in BOUNDS if row.get(k) not in (None, "")}})
    return sorted(actual, key=lambda row: row["source_path"]) == rows


def _legacy_csv_revision(out, rows, revision, baselines):
    """Retain a previously published v1 CSV pair only while its actual application rows match."""
    try:
        previous_text = (out / "normalized-plan.json").read_text("utf-8")
        previous = json.loads(previous_text)
        if not isinstance(previous, dict):
            return None
        if "develop_revision" in previous:
            if previous["develop_revision"] != revision or not previous.get("legacy_csv_revision"):
                return None
            legacy = previous["legacy_csv_revision"]
        else:
            # v1 did not persist these baselines, so old approvals cannot vouch for them.
            if baselines:
                return None
            legacy = hashlib.sha256(previous_text.encode("utf-8")).hexdigest()
        if not isinstance(legacy, str) or len(legacy) != 64 or any(c not in "0123456789abcdef" for c in legacy):
            return None

        if _csv_matches(out, rows, legacy):
            return legacy
    except (FileNotFoundError, ValueError, KeyError, TypeError, csv.Error):
        pass
    return None


def _prepare(manifest_path, plan_path, *, legacy=False):
    manifest = load_json(manifest_path)
    if "selection" in manifest:
        original = manifest.get("source_manifest")
        if not original or read_lightroom_manifest(Path(original)) != manifest:
            raise ValueError("批次清单与按星级导出的原片不一致，请重新核对导出清单")
    plan = _normalize(manifest, load_json(plan_path), job=Path(manifest_path).resolve().parent, legacy=legacy)
    framing.compile_plan(plan, manifest)
    rows = sorted((_application_row(photo) for photo in plan["photos"]), key=lambda row: row["source_path"])
    # Older manifests may supply slider baselines without a Lightroom Develop fingerprint.
    baselines = {p["source_path"]: p["current_settings"] for p in manifest["photos"]
                 if not p.get("develop_stamp") and p.get("current_settings") is not None}
    revision = _digest([rows, baselines])
    plan["develop_revision"] = revision
    plan["review_revision"] = _digest(plan)
    return plan, rows, baselines


def verified_steps(job: Path) -> tuple[dict, str]:
    """Reconstruct from inputs. Neither an exported instruction nor a CLI flag grants consent."""
    out = job / "output"
    with _publication_lock(out):
        existing = load_json(out / "normalized-plan.json")
        prior = existing.get("photos")
        if not isinstance(prior, list) or not prior or not all(isinstance(p, dict) for p in prior):
            raise ValueError("原始输入与归一化方案不一致，请重新 validate")
        plan, rows, baselines = _prepare(job / "manifest.json", job / "ai-edit-plan.json",
                                        legacy=not any("lens_correction" in p for p in prior))
        legacy = None if framing.delivery_enabled(plan) else _legacy_csv_revision(
            out, rows, plan["develop_revision"], baselines)
        if legacy:
            plan["legacy_csv_revision"] = legacy
        steps = build_steps(plan)
        if steps["example_only"]:
            raise ValueError("样例禁止执行")
        published = load_json(out / "adobe-steps.json")
        # Earlier jobs used the strength on individual skin steps only. Their normalized plan
        # and review_revision already include the same setting.
        if "retouch_strength" in steps and "retouch_strength" not in published:
            published["retouch_strength"] = steps["retouch_strength"]
        if (_digest(existing) != _digest(plan)
                or _digest(published) != _digest(steps)
                or not _csv_matches(out, rows, steps["csv_revision"])):
            raise ValueError("方案或 CSV 与原始输入不一致，请重新 validate")
        # Match the existing LrMD5 digest used as the plugin's copy key.
        return steps, hashlib.md5((out / "apply-plan.csv").read_bytes()).hexdigest()


def validate_and_export(manifest_path: str | Path, plan_path: str | Path,
                        out_dir: str | Path) -> dict[str, Path]:
    plan, rows, baselines = _prepare(manifest_path, plan_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = {"normalized_plan": "normalized-plan.json", "local_adjustments": "local-adjustment-review.csv",
             "adobe_steps": "adobe-steps.json", "adobe_markdown": "adobe-steps.md",
             "report": "report.html", "preview_csv": "preview-plan.csv", "apply_csv": "apply-plan.csv"}
    with _publication_lock(out), tempfile.TemporaryDirectory(dir=out) as staging:
        stage = Path(staging)
        revision = framing.application_revision(plan)
        legacy = None if framing.delivery_enabled(plan) else _legacy_csv_revision(out, rows, revision, baselines)
        if legacy:
            plan["legacy_csv_revision"] = legacy
        payload = json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        (stage / names["normalized_plan"]).write_text(payload, encoding="utf-8")
        write_steps(plan, stage)
        write_report(stage / names["normalized_plan"], stage / names["report"], published_dir=out)
        with (stage / names["local_adjustments"]).open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["source_path", "style_group", "target", "status", "instruction", "settings_json",
                             *REVIEW_DETAILS])
            for item in plan["photos"]:
                for local in item.get("local_adjustments", []):
                    writer.writerow([item["source_path"], item["style_group"], local["target"], local["status"],
                                     local["instruction"], json.dumps(local.get("settings", {}), ensure_ascii=False),
                                     *(local.get(key, "") for key in REVIEW_DETAILS)])
        if not legacy:
            for kind in ("preview_csv", "apply_csv"):
                with (stage / names[kind]).open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
                    writer.writeheader()
                    for row in rows:
                        if kind == "apply_csv" or row["representative"]:
                            writer.writerow({**row, "revision": revision})
        order = ("preview_csv", "apply_csv", "local_adjustments", "adobe_steps", "adobe_markdown",
                 "report", "normalized_plan")
        _publish(stage, out, (names[k] for k in order))
    return {key: out / name for key, name in names.items()}
