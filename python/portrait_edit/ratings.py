"""Inspect rating distributions and freeze the photographer's chosen scope."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path

from .formats import digest, path_key
from .rating_sources import ChooseSnapshot, read_source


def _levels(stars: str) -> list[int]:
    if stars == "all":
        return list(range(1, 6))
    if not stars or not re.fullmatch(r"[1-5](,[1-5])*", stars):
        raise ValueError("请选择 --stars 1～5、逗号分隔的星级（如 4,5）或 all")
    return sorted(set(map(int, stars.split(","))))


def _read(source, source_root, latest, rating_source, *, compare=False):
    info, rows = read_source(source, source_root=source_root, latest=latest, compare=compare)
    if rating_source == "user" and not info["manual_available"]:
        raise ValueError("此输入无法区分人工评分，请提供含 user_stars 或「我的评分」的选片报告")
    if rating_source not in ("final", "user"):
        raise ValueError("评分来源须为 final 或 user")
    # Bind the source and the chosen rating column. Auxiliary sidecar comparisons are informational.
    info["rating_source"] = rating_source
    identity = ("input", "kind", "source_root", "job_id", "generation", "rating_source", "manual_available")
    if info["source_root"] is None:
        info.update(status="need_source_root", snapshot=None)
    else:
        info.update(status="ready", snapshot=digest([{k: info.get(k) for k in identity}, rows]))
    return info, rows, "user_stars" if rating_source == "user" else "stars"


def _groups(rows, chosen):
    totals = Counter(p["group"] for p in rows if "group" in p)
    selected = Counter(p["group"] for p in chosen if "group" in p)
    groups = {}
    for p in chosen:
        if "group" in p:
            name = p["group"]
            groups[name] = {"group": name, "kind": p["group_kind"], "selected": selected[name],
                            "total": p.get("group_size", totals[name])}
    return [groups[name] for name in sorted(groups)]


def inspect_ratings(source, *, source_root=None, latest=False, rating_source="final", stars=None):
    try:
        info, rows, field = _read(source, source_root, latest, rating_source, compare=True)
    except ChooseSnapshot as exc:
        return {"status": "choose_snapshot", "snapshots": exc.choices}
    counts = Counter(row[field] for row in rows if not row.get("rating_error"))
    levels = _levels(stars) if stars is not None else list(range(1, 6))
    chosen = [r for r in rows if r[field] in levels and not r.get("rating_error")]
    issues = [{"id": r["id"], "reason": r.get("rating_error") or r.get("path_error")}
              for r in rows if r.get("rating_error") or r.get("path_error")]
    return {**info, "total": len(rows),
            "counts": {str(n): counts[n] for n in range(1, 6)},
            "rated": sum(counts[n] for n in range(1, 6)), "unrated": counts[0], "rejected": counts[-1],
            "invalid": sum(bool(r.get("rating_error")) for r in rows),
            "manual": sum(bool(r["user_stars"]) for r in rows) if info["manual_available"] else None,
            "matched": len(chosen), "composite_groups": _groups(rows, chosen), "issues": issues}


def _verify_source(row: dict) -> None:
    if row.get("path_error"):
        raise ValueError(row["path_error"])
    path = Path(row["source_path"])
    if not path.is_file():
        raise ValueError(f"原片缺失或离线 {path}")
    if row.get("sha256"):
        hasher = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(block)
        if hasher.hexdigest() != row["sha256"]:
            raise ValueError(f"原片内容已变化，请刷新选片任务并重新导出 {path}")


def select_ratings(source, *, snapshot, stars, source_root=None, latest=False,
                   rating_source="final", skip=()) -> dict:
    levels = _levels(stars)
    info, rows, field = _read(source, source_root, latest, rating_source)
    if info["source_root"] is None:
        raise ValueError("没有配套 results.json，请用 --source-root 指定对应的原片根目录")
    if not snapshot or snapshot != info["snapshot"]:
        raise ValueError("选片快照或原片映射已变化，请重新运行 inspect-ratings 并核对范围")
    matches = [r for r in rows if r[field] in levels and not r.get("rating_error")]
    if not matches:
        raise ValueError("没有命中该星级的照片，请重新选择范围")
    exclusions = dict(skip)
    if (len(exclusions) != len(skip) or exclusions.keys() - {p["id"] for p in matches}
            or any(not reason.strip() for reason in exclusions.values())):
        raise ValueError("跳过项须为命中范围内的唯一编号并附原因")
    selected, skipped, errors, seen = [], [], [], {}
    for row in matches:
        ident = row["id"]
        record = {"id": ident, "source_path": row["source_path"], "stars": row[field]}
        if info["manual_available"]:
            record["manual"] = bool(row["user_stars"])
        if ident in exclusions:
            skipped.append({**record, "reason": exclusions[ident]})
            continue
        try:
            _verify_source(row)
            key = path_key(row["source_path"])
            if key in seen:
                raise ValueError(f"与 {seen[key]} 引用了同一原片 {row['source_path']}")
            seen[key] = ident
            selected.append(record)
        except (ValueError, OSError) as exc:
            errors.append(f"{ident} · {exc}")
    if errors:
        raise ValueError(f"本地核对未通过，命中 {len(matches)} 张，已跳过 {len(skipped)} 张，"
                         f"可用 {len(selected)} 张\n" + "\n".join(errors))
    if not selected:
        raise ValueError("跳过后没有可处理的照片")

    def order(photo):
        return path_key(photo["source_path"]), photo["id"]

    return {**info, "schema_version": "selection/1", "levels": levels,
            "matched": len(matches), "skipped": sorted(skipped, key=order),
            "composite_groups": _groups(rows, [r for r in matches if r["id"] not in exclusions]),
            "photos": sorted(selected, key=order)}
