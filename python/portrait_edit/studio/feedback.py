"""Import bounded, inert comments from the offline light table or a redacted client gallery."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from .. import adobe_run, frame_geometry as geo
from ..formats import digest, load_json
from .audit import coords
from .versions import Project, finite, mix


def _box(box, row):
    if (not isinstance(box, list) or len(box) != 4 or not all(finite(x) and 0 <= x <= 1 for x in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        raise ValueError("批注区域无效或越界")
    points = [coords(p, row["size"], row["frame"], inverse=True) for p in geo.corners(box)]
    if any(not -1e-6 <= v <= 1.000001 for p in points for v in p):
        raise ValueError("批注无法映射到完整显影图")
    return [[round(max(0, min(1, v)), 7) for v in point] for point in points]


def feedback(job, edits, mapping=None):
    project = Project(job)
    payload = load_json(edits)
    root = project.job / "studio"
    if mapping is None:
        for candidate in sorted(root.glob("*/map.json")):
            if candidate.resolve() == candidate and digest(load_json(candidate)) == payload.get("board"):
                mapping = candidate
                break
    if not mapping:
        raise ValueError("在本批工作台未找到匹配的本地反馈映射表")
    path = Path(mapping).expanduser().absolute()
    if path.resolve() != path or path.parent.parent != root or path.name != "map.json":
        raise ValueError("只能使用该批次工作台留存的 map.json")
    local = load_json(path)
    if (local.get("schema_version") != "studio-map/1" or local["revision"] != project.revision
            or local["job"] != str(project.job) or payload.get("board") != digest(local)
            or set(payload) != {"board", "schema_version", "photos", "mix"}
            or payload["schema_version"] != "studio-feedback/1" or not isinstance(payload["photos"], list)
            or not isinstance(payload["mix"], dict) or not (payload["photos"] or payload["mix"])):
        raise ValueError("请核对批次、映射表和反馈版本，不能导入空白反馈")
    if local.get("delivery"):
        from .audit import delivery_rows
        if adobe_run._hash_file(Path(local["delivery"])) != local["delivery_sha256"]:
            raise ValueError("交付清单已改变")
        list(delivery_rows(project, local["delivery"]))
    for row in local["photos"].values():
        for rendered in row.get("renders", []):
            if adobe_run._hash_file(Path(rendered["path"])) != rendered["sha256"]:
                raise ValueError("打样或显影结果变化，请重新生成对照页")
    raw = deepcopy(project.raw)
    items = project.items(raw)
    revisions, selections, seen = [], [], set()
    for item in payload["photos"]:
        if (not isinstance(item, dict) or set(item) != {"id", "favorite", "notes"}
                or type(item["favorite"]) is not bool or not isinstance(item["notes"], list)
                or len(item["notes"]) > 100 or not (item["favorite"] or item["notes"])):
            raise ValueError("反馈条目无效")
        token = item["id"]
        row = local["photos"].get(token)
        if not row or token in seen or row["key"] not in project.photos:
            raise ValueError("反馈照片不属于本版、重复或无法定位")
        seen.add(token)
        key = row["key"]
        original = project.photos[key]
        if (original["source_path"] != row["source_path"] or original["uuid"] != row["uuid"]
                or adobe_run._hash_file(Path(original["preview_path"])) != row["preview_sha256"]):
            raise ValueError("反馈对应的原片或预览已变化")
        if item["favorite"]:
            selections.append(dict(photo=key, source_path=row["source_path"], ratio=row["ratio"]))
        for note in item["notes"]:
            if (not isinstance(note, dict) or set(note) != {"text", "box"} or not isinstance(note["text"], str)
                    or not 1 <= len(note["text"].strip()) <= 1000):
                raise ValueError("每条批注请填写 1～1000 字")
            polygon = _box(note["box"], row) if note["box"] is not None else None
            entry = dict(photo=key, polygon=polygon, ratio=row["ratio"], text=note["text"].strip())
            revisions.append(entry)
            photo = items[key]
            photo.setdefault("studio_feedback", []).append(entry)
            photo.setdefault("photoshop_review", []).append(
                dict(decision="check_original", location="完整画面 " + (str(polygon) if polygon else "全图"),
                     observation="审片意见 · " + entry["text"], instruction="逐张核实反馈区域，再决定局部修正或保留。",
                     stop_when="对照原图和意见，检查边缘、身份特征和相邻人物"))
    offsets = {}
    for group, choices in payload["mix"].items():
        if (not isinstance(choices, dict) or not choices
                or set(choices) - set(local["mix"].get(group, [])) or local["client"]):
            raise ValueError("请仅从本组已展示的风格打样选择")
        values = mix(choices)
        for key in project.scope([group]):
            offsets[key] = values
    applied, warnings = project.adjust(raw, offsets)
    if offsets and not applied:
        raise ValueError("所选风格没有有效的可用滑块")
    summary = {"favorites": selections, "requests": revisions, "mix": payload["mix"]}
    if not revisions and not applied:
        folder = adobe_run._allocate(project.job / "studio", "favorites")
        adobe_run._write(folder / "favorites.json", summary)
        return dict(status="favorites", file=str(folder / "favorites.json"), **summary)
    result = project.fork(raw, "mix" if applied else "feedback", "审片返修", changes=applied,
                          warnings=warnings, evidence=summary)
    return {**result, **summary}
