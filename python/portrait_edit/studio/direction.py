"""Turn reviewed visual observations into local candidates and bounded Lightroom proposals."""
from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path

from PIL import Image

from .. import adobe_run, memory, skin
from ..formats import load_json
from ..plan import SCHEMA
from . import color
from .versions import Project, samples_for


SCENES = {
    "keep": ("保留原调", {}, "保留现有明暗关系"),
    "children": ("儿童摄影", {"Shadows2012": 5, "Vibrance": 3}, "保留稚嫩肤理、雀斑与自然眼神"),
    "portrait": ("女性写真", {"Highlights2012": -6, "ParametricLights": 2}, "保留妆面层次、发丝和面部轮廓"),
    "character": ("男性肖像", {"Texture": 3, "Contrast2012": 3}, "保留须发和自然纹理，检查明暗交界"),
    "wedding": ("婚纱摄影", {"Highlights2012": -12, "Whites2012": -3}, "检查白纱高光、蕾丝与肤色"),
    "family": ("家庭摄影", {"Shadows2012": 6, "Contrast2012": -2}, "逐人检查受光，保留年龄差异"),
    "heritage": ("汉服古风", {"Highlights2012": -6, "ParametricDarks": -3}, "检查刺绣、妆容和服饰原色"),
    "night": ("夜景人像", {"Highlights2012": -10, "Shadows2012": 4, "ColorNoiseReduction": 3},
              "保留霓虹与环境色，检查暗部噪点"),
    "film": ("胶片写真", {"Blacks2012": 5, "ParametricHighlights": -6, "Contrast2012": -3},
             "柔化高光过渡，保留颗粒质感"),
}
ROLES = {"neutral", "skin", "outfit", "jewelry", "background", "distraction"}
LIGHT = {"fill": ("face", 1, "补暗面"), "shape": ("face", -1, "收亮面"),
         "rim": ("hair", 1, "提逆光发缘"), "separate": ("background", -1, "压背景亮斑")}
CLEAN = {"passerby": "路人", "wire": "电线", "litter": "杂物", "wall": "墙面污渍", "edge": "边缘穿帮",
         "wrinkle": "衣物褶皱", "thread": "线头", "strap": "肩带", "glare": "眼镜反光", "flare": "镜头眩光"}
POLYGON = SCHEMA.evolve(schema={"$ref": "#/$defs/polygon"})


def fields(value, allowed, required=()):
    if not isinstance(value, dict) or value.keys() - set(allowed) or set(required) - value.keys():
        raise ValueError("设计单字段不符，请使用本批 inspect 返回的模板")


def text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError("请填写简短、非空的文字说明")
    return value.strip()


def outline(poly):
    if not POLYGON.is_valid(poly):
        raise ValueError("请标出画面内的 3～12 个顶点")
    return skin._outline(poly)


def inspect(job):
    project = Project(job)
    groups = {k: dict(scene="keep", palette="keep", reference_camera="", profile="") for k in project.groups}
    rows, photos = {}, []
    for key, p in project.photos.items():
        source = project.sources[key]
        preview = Path(p["preview_path"])
        camera = " / ".join(source[name] for name in ("camera_model", "lens") if source.get(name))
        rows[key] = dict(preview_sha256=adobe_run._hash_file(preview), camera=camera,
                         samples={}, people={}, light=[], cleanup=[])
        photos.append(dict(photo=key, source_path=p["source_path"], preview=str(preview), group=p["style_group"]))
    brief = dict(schema_version="studio-brief/1", revision=project.revision, groups=groups, people={}, photos=rows)
    folder = adobe_run._allocate(project.job / "studio", "brief")
    adobe_run._write(folder / "brief.json", brief)
    index = dict(photos=photos, samples=samples_for(project),
                 scenes={s: v[0] for s, v in SCENES.items()}, palettes=color.PALETTES)
    adobe_run._write(folder / "index.json", index)
    return dict(index=str(folder / "index.json"), brief=str(folder / "brief.json"), **index)


def _candidate(location, observation, instruction, stop, action=None):
    item = dict(decision="retouch" if action else "check_original", location=location,
                observation=observation, instruction=instruction, stop_when=stop)
    if action:
        item["photoshop_action"] = action
    return item


def _relight(frame, spec):
    required = ("role", "polygon", "reference", "direction", "location")
    fields(spec, required, required)
    area, sign, name = LIGHT[spec["role"]]
    polygon, fraction = outline(spec["polygon"])
    center = [sum(col)/len(col) for col in zip(*polygon)]
    current = color.luma(color.probe(frame, center))
    reference = color.luma(color.probe(frame, spec["reference"]))
    gap = (reference-current)*sign
    description = f'{text(spec["direction"])}，区域亮度 {current:g}，同光参照 {reference:g}'
    action = None
    if 6 <= gap <= 90 and fraction <= {"face": .035, "hair": .12, "background": .25}[area]:
        action = dict(action="portrait_detail", area=area, polygon=polygon,
                      adjustments={"light": sign*(2 if gap >= 35 else 1)})
    return _candidate(text(spec["location"]), description,
                      name if action else "方向、差异或选区不适合直接调整，按原图复核" + name,
                      "保留主光方向和渐变，轮廓无光晕，肤色不变", action)


def _cleanup(frame, spec):
    fields(spec, ("kind", "location", "observation", "polygon", "sample", "simple"),
           ("kind", "location", "observation"))
    kind = spec["kind"]
    area = "clothing" if kind in ("thread", "wrinkle", "strap") else "background"
    action = None
    if "sample" in spec:
        color.point(spec["sample"])
    if "polygon" in spec:
        poly, fraction = outline(spec["polygon"])
        sample = spec.get("sample")
        if sample and fraction <= .01 and spec.get("simple") is True and kind in ("thread", "litter", "wall", "wire", "edge"):
            center = [sum(col)/len(col) for col in zip(*poly)]
            dx, dy = (s-c for s, c in zip(sample, center))
            donor = [(p[0]+dx, p[1]+dy) for p in poly]
            if (math.hypot(dx*frame.width, dy*frame.height) <= .12*min(frame.size)
                    and all(0 < v < 1 for pt in donor for v in pt) and skin._separate(poly, donor)):
                action = dict(action="clone_region", area=area, polygon=poly, sample=sample)
    level = "邻近取样候选" if action else "人工重建" if kind in ("passerby", "glare", "flare", "strap") else "原图复核"
    return _candidate(text(spec["location"]), text(spec["observation"]),
                      level + " · " + CLEAN[kind], "边缘连续，邻人、五官、图案与自然褶皱不受影响", action)


def _subjects(row, profiles):
    if not isinstance(row["people"], dict):
        raise ValueError("请逐人填写本张位置")
    notes, guards, seen = [], [], set()
    for slot, entry in sorted(row["people"].items()):
        fields(entry, ("person", "location", "face", "body", "protect"), ("person", "location"))
        name = text(entry["person"])
        if name in seen or name not in profiles:
            raise ValueError("人物编号重复或不存在，请逐张确认对应关系")
        seen.add(name)
        profile = profiles[name]
        for key in ("face", "body"):
            if key in entry:
                color.point(entry[key])
        if profile.get("preserve") and not entry.get("protect"):
            raise ValueError("保留人物需要标记逐张保护区")
        for poly in entry.get("protect", []):
            guards.append(outline(poly)[0])
        notes.append(f'{text(slot)} {text(entry["location"])} · {name} · {profile["preference"]}')
    return notes, guards


def _measure(project, data):
    profiles = data["people"]
    if not isinstance(profiles, dict):
        raise ValueError("人物偏好须按人物代号填写")
    for name, person in profiles.items():
        text(name)
        fields(person, ("preference", "preserve"), ("preference",))
        text(person["preference"])
        if type(person.get("preserve", False)) is not bool:
            raise ValueError("人物保留选项必须为布尔值")
    measured = {}
    for key, row in data["photos"].items():
        fields(row, ("preview_sha256", "camera", "samples", "people", "light", "cleanup"),
               ("preview_sha256", "camera", "samples", "people", "light", "cleanup"))
        fields(row["samples"], ROLES)
        if not isinstance(row["camera"], str) or not all(isinstance(row[f], list) for f in ("light", "cleanup")):
            raise ValueError("机位名称或精修列表无效")
        path = Path(project.photos[key]["preview_path"])
        if adobe_run._hash_file(path) != row["preview_sha256"]:
            raise ValueError("预览已变化，请重新看图")
        with Image.open(path) as image:
            frame = color.srgb(image)
        notes, guards = _subjects(row, profiles)
        rgb = {role: color.probe(frame, xy) for role, xy in row["samples"].items()}
        reviews = [_relight(frame, spec) for spec in row["light"]]
        reviews.extend(_cleanup(frame, spec) for spec in row["cleanup"])
        measured[key] = dict(rgb=rgb, camera=row["camera"], notes=notes, guards=guards, reviews=reviews)
    return measured


def design(job, brief, *, confirm_people=False):
    project = Project(job)
    data = load_json(brief)
    fields(data, ("schema_version", "revision", "people", "groups", "photos"))
    if (data["schema_version"] != "studio-brief/1" or data["revision"] != project.revision
            or set(data["groups"]) != set(project.groups) or set(data["photos"]) != set(project.photos)):
        raise ValueError("设计单版本或照片范围发生变化")
    if data["people"] and not confirm_people:
        raise ValueError("跨片人物对应关系需用户明确确认")
    measured = _measure(project, data)
    raw = deepcopy(project.raw)
    items, offsets, calibration, profiles = project.items(raw), {}, {}, {}
    for group, cfg in data["groups"].items():
        fields(cfg, ("scene", "palette", "reference_camera", "profile"), ("scene", "palette", "reference_camera"))
        profile = cfg.get("profile")
        if profile:
            if project.normal.get("style_input", {}).get("memory"):
                raise ValueError("已匹配本机偏好，不能重复叠加场景档案")
            profiles[group] = memory.profile_summary(text(profile))
        scene, base, guidance = SCENES[cfg["scene"]]
        keys = project.scope([group])
        correction = color.calibration([measured[k] for k in keys], cfg["reference_camera"])
        calibration[group] = correction
        for k in keys:
            item, row, obs = items[k], measured[k], data["photos"][k]
            palette, notes, protected = color.palette(row["rgb"], cfg["palette"])
            shifts = color.shifts(correction.get(row["camera"]), project.sources[k])
            offsets[k] = {**base, **palette, **shifts}
            if profile:
                notes.append(f"场景档案 · {profile}")
                notes.extend(profiles[group]["notes"])
                for slider, value in profiles[group]["deltas"].items():
                    if any(slider.endswith("Adjustment" + band) for band in protected if band):
                        notes.append("保护取样颜色，略过 " + slider)
                    else:
                        offsets[k][slider] = offsets[k].get(slider, 0) + value
            if "outfit" in row["rgb"] or "jewelry" in row["rgb"]:
                offsets[k].pop("Vibrance", None)
            if cfg["reference_camera"] and row["camera"] not in {cfg["reference_camera"], *correction}:
                notes.append("该机位没有同光取样，未同步")
            guards = item.get("studio_protect", []) + row["guards"]
            if guards:
                item["studio_protect"] = guards
            for review in row["reviews"]:
                poly = review.get("photoshop_action", {}).get("polygon")
                if poly and any(not skin._separate(poly, outline(g)[0]) for g in guards):
                    review.pop("photoshop_action")
                    review.update(decision="check_original", instruction="与人物保护区重合，保留原状")
            if row["reviews"]:
                item.setdefault("photoshop_review", []).extend(row["reviews"])
            description = [scene + " · " + color.PALETTES[cfg["palette"]] + " · " + guidance,
                           *row["notes"], *notes]
            item["studio_direction"] = dict(scene=cfg["scene"], palette=cfg["palette"], camera=row["camera"],
                                            rgb=row["rgb"], protected=sorted(protected - {None}),
                                            samples=obs["samples"], people=obs["people"], description=description)
            item["notes"] = "\n".join(filter(None, [item.get("notes", ""), *description]))
    applied, warnings = project.adjust(raw, offsets)
    return project.fork(raw, "design", "题材、配色与光影", changes=applied, warnings=warnings,
                        evidence={"brief": data, "calibration": calibration, "profiles": profiles})
