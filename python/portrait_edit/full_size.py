"""Validate the active conversation's second pass, bound to one actual Lightroom render."""

from __future__ import annotations

from PIL import Image

from . import skin
from .adobe_run import _allocate, _check_image
from .adobe_steps import review_steps
from .formats import digest, load_json
from .plan import SCHEMA

VALIDATOR = SCHEMA.evolve(schema={"$ref": "#/$defs/fullSize"})


def _compile(review, strength):
    error = next(VALIDATOR.iter_errors(review), None)
    if error:
        raise ValueError(f"全尺寸复核 {error.json_path} · {error.message}")
    items = review["photoshop_review"]
    if any("adobe_action" in item for item in items):
        raise ValueError("全尺寸复核只接受本机 Photoshop 动作或手工建议")
    for poly in review.get("protect", []):
        skin._outline(poly)
    return review_steps(items, strength)


def bind(task, folder, data, row, strength):
    """The preview version tracks the candidates. Attempt IDs track the post-render decision."""
    key = digest([str(folder), task["key"], row["render_path"], strength])
    task.update(review_key=key, size=row["size"], strength=strength)
    review = data["assessments"].get(key)
    if review is None:
        return
    if review["review_key"] != key:
        raise ValueError("全尺寸复核与照片不匹配")
    if task.get("studio_protect"):
        guards = list(task["studio_protect"])
        guards.extend(p for p in review.get("protect", []) if p not in guards)
        review = dict(review, protect=guards)
    compiled = _compile(review, strength)
    task.update(assessment=review, key=digest([key, review]),
                steps=[s for s in compiled if s["executor"] == "photoshop"],
                manual=[s for s in compiled if s["executor"] == "manual"],
                remaining=[s["id"] for s in compiled if s["executor"] == "manual"])


def record(path, data, entries, rows):
    """Partial files are welcome. Validate the entire submission before running any action."""
    payload = load_json(path)
    if set(payload) != {"photos"} or not isinstance(payload["photos"], list) or not payload["photos"]:
        raise ValueError("请提交含非空 photos 数组的全尺寸复核记录")
    available = {t["review_key"]: t for t in entries.values() if t["state"] in ("full_size", "failed", "inspect")}
    selected = set()
    for review in payload["photos"]:
        if not isinstance(review, dict) or not isinstance(review.get("review_key"), str):
            raise ValueError("缺少全尺寸复核编号")
        key = review["review_key"]
        task = available.pop(key, None)
        if not task:
            raise ValueError("全尺寸复核编号已失效、重复或不属于当前阶段")
        _compile(review, task["strength"])
        _check_image(rows[task["uuid"]])
        data["assessments"][key] = review
        selected.add(task["uuid"])
    return selected


def crop(folder, entries, rows, args):
    """Lossless 1:1 crops at explicit pixel centers, including the origin for locating features."""
    if len(args) < 3 or len(args) % 2 == 0 or len(args) > 33:
        raise ValueError("请给出复核编号和 1～16 对像素中心坐标 X Y")
    key = args[0]
    entry = next((t for t in entries.values() if key in (t.get("review_key"), t.get("check_key"))), None)
    if not entry:
        raise ValueError("原尺寸裁片编号已失效")
    row = rows[entry["uuid"]]
    _check_image(row)
    w, h = row["size"]
    boxes = []
    for x, y in zip(map(int, args[1::2]), map(int, args[2::2])):
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("原尺寸裁片位置越界")
        left, top = max(0, min(x-512, w-1024)), max(0, min(y-512, h-1024))
        boxes.append((left, top, min(w, left+1024), min(h, top+1024)))
    out = _allocate(folder, "detail")
    crops = [{"box": box} for box in boxes]
    for kind in ("input", "output"):
        if kind not in entry:
            continue
        with Image.open(entry[kind]) as image:
            for i, item in enumerate(crops):
                path = out / f"{kind}-{i+1:02d}.png"
                with path.open("xb") as stream:
                    image.crop(item["box"]).save(stream, "PNG", icc_profile=image.info.get("icc_profile"))
                item[kind] = str(path)
    return {"status": "detail", "source_path": entry["source_path"], "size": row["size"], "crops": crops}
