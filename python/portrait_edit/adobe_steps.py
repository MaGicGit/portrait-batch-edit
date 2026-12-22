"""Pure projection of a validated plan. No connector calls, permissions or run state."""

from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path

from . import framing, optics, portrait, skin


TARGETS = {"facial_skin": "人物 → 面部皮肤", "iris_pupil": "人物 → 虹膜和瞳孔",
           "hair": "人物 → 头发", "background": "选择背景", "subject": "选择主体或羽化画笔"}
SLIDERS = {
    "Exposure2012": "曝光", "Contrast2012": "对比度", "Highlights2012": "高光", "Shadows2012": "阴影",
    "Whites2012": "白色色阶", "Blacks2012": "黑色色阶", "Temperature": "色温", "Tint": "色调",
    "IncrementalTemperature": "相对色温", "IncrementalTint": "相对色调", "Texture": "纹理",
    "Clarity2012": "清晰度", "Dehaze": "去朦胧", "Vibrance": "自然饱和度", "Saturation": "饱和度",
    "Sharpness": "锐化数量", "SharpenRadius": "锐化半径", "SharpenDetail": "锐化细节",
    "SharpenEdgeMasking": "锐化蒙版", "LuminanceSmoothing": "明亮度降噪", "ColorNoiseReduction": "颜色降噪",
    "ParametricHighlights": "曲线高光", "ParametricLights": "曲线亮色调",
    "ParametricDarks": "曲线暗色调", "ParametricShadows": "曲线阴影",
    **{f"{kind}Adjustment{color}": cn + label
       for color, cn in (("Red", "红色"), ("Orange", "橙色"), ("Yellow", "黄色"), ("Green", "绿色"),
                         ("Aqua", "浅绿色"), ("Blue", "蓝色"), ("Purple", "紫色"), ("Magenta", "洋红色"))
       for kind, label in (("Hue", "色相"), ("Saturation", "饱和度"), ("Luminance", "明亮度"))},
    "SplitToningShadowHue": "阴影色相", "SplitToningShadowSaturation": "阴影饱和度",
    "ColorGradeShadowLum": "阴影亮度", "ColorGradeMidtoneHue": "中间调色相",
    "ColorGradeMidtoneSat": "中间调饱和度", "ColorGradeMidtoneLum": "中间调亮度",
    "SplitToningHighlightHue": "高光色相", "SplitToningHighlightSaturation": "高光饱和度",
    "ColorGradeHighlightLum": "高光亮度", "SplitToningBalance": "颜色分级平衡", "ColorGradeBlending": "颜色分级混合",
    "PerspectiveVertical": "垂直透视", "PerspectiveHorizontal": "水平透视",
    "PostCropVignetteAmount": "裁剪后暗角数量", "GrainAmount": "颗粒数量", "ShadowTint": "校准阴影色调",
    **{color + kind: cn + "原色" + label for color, cn in (("Red", "红"), ("Green", "绿"), ("Blue", "蓝"))
       for kind, label in (("Hue", "色相"), ("Saturation", "饱和度"))}
}
SLIDER_ORDER = {k: i for i, k in enumerate(SLIDERS)}
LABELS = {"apply_develop": "全局显影 · Lightroom 虚拟副本", "preserve": "保留原状",
          "panel_review": "Lightroom 面板 · 待手工复核，未应用",
          "local_suggestion": "局部蒙版 · 手工建议，未应用", "check_original": "原片 1:1 复核 · 禁止自动修复",
          "retouch": "Photoshop 手工精修", "masked_tone": "Adobe 试调背景 · 需授权",
          "remove_blemishes": "Adobe 整图祛瑕 · 需单独授权", "clone_patch": "本机 Photoshop · 邻近取样点修",
          "skin_retouch": "本机 Photoshop · 皮肤精修", "portrait_detail": "本机 Photoshop · 人像细节",
          "clone_region": "本机 Photoshop · 分区仿制"}
DETAILS = {"location": "位置", "observation": "观察依据", "instruction": "操作", "stop_when": "停手条件"}
IDENTITY = ("source_path", "preview_path", "catalog_id", "uuid", "develop_stamp", "style_group", "preview")
ASSESSMENT = {"missing": "尚未评估 Photoshop 候选", "empty": "已评估，无 Photoshop 修补候选",
              "reviewed": "已评估，按下列建议复核"}


def _photo_steps(photo, strength, refs, samples):
    notes = photo.get("notes", "").strip()
    changes = photo["setting_changes"]
    lens = photo.get("lens_correction")
    develop = bool(photo["global_settings"] or lens)
    lr = [dict(id="L1", action="apply_develop" if develop else "preserve",
               executor="lightroom_classic" if develop else "none", location="全图",
               observation=notes.splitlines()[0] if notes else "",
               instruction=("确认后由插件按同版 CSV 写入最终绝对值，未列滑块继承原片。"
                            if develop else "继承原片全局设置，无需写入滑块。"),
               stop_when="对照原片和同组照片，核对脸颈肤色、亮面渐变和暗部细节。",
               setting_changes=changes)]
    if lens:
        lr[0]["lens_correction"] = lens
        lr[0]["instruction"] = optics.describe(lens) + lr[0]["instruction"]
    ps = []
    for item in photo.get("local_adjustments", []):
        keep = item.get("intent") == "preserve"
        if keep and item.get("settings"):
            raise ValueError(f"{photo['source_path']} · 保留项不能同时指定局部调整值")
        detail = {k: item.get(k, "") for k in DETAILS}
        local = dict(id=f"L{len(lr)+1}", executor="none" if keep else "manual",
                     action="preserve" if keep else "local_suggestion", target=item["target"],
                     status=item["status"], settings=item.get("settings", {}), **detail)
        lr.append(local)
        if "adobe_action" in item:
            ps.append(dict(executor="adobe", alternative_to=local["id"], **item["adobe_action"],
                           **{**detail, "instruction": "确认仍需调整且未手工执行。选择主体并反选，检查发缘、皮肤和衣物，"
                              "仅对通过检查的背景蒙版试调。无法确认选区时转人工，禁止调整全图。"}))
    for item in photo.get("lightroom_review", []):
        lr.append(dict(id=f"L{len(lr)+1}", executor="manual", action="panel_review", location=item["panel"],
                       observation=item["observation"], instruction=item["instruction"], stop_when=item["stop_when"]))
    ps = review_steps(photo.get("photoshop_review", []), strength, ps)
    guards = photo.get("studio_protect", [])
    if guards:
        for outline in guards:
            skin._outline(outline)
        if any(s["executor"] == "adobe" for s in ps):
            raise ValueError("本片已设人物保护区，不能使用整图或背景云端动作")
    status = "missing" if "photoshop_review" not in photo else "reviewed" if photo["photoshop_review"] else "empty"
    match = photo.get("style_match")
    comparison = {"reason": match["reason"], "references": {
        key: refs[key]["preview_path"] for key in match["references"]}} if match else None
    if comparison and (ref := photo.get("framing", {}).get("reference")):
        comparison["references"][ref] = refs[ref]["preview_path"]
    sample = samples.get(photo["style_group"]) if photo["preview"] else None
    return {**{k: photo[k] for k in IDENTITY}, "notes": notes, "photoshop_assessment": status,
            **({"studio_protect": guards} if guards else {}),
            **({k: photo[k] for k in ("framing", "frame_plan")} if "frame_plan" in photo else {}),
            **({"style_comparison": comparison} if comparison else {}),
            **({"hand_reference": sample["render_path"]} if sample and (
                sample["changes"] or photo.get("framing", {}).get("hand_target")) else {}),
            "lightroom": lr, "photoshop": ps}


def review_steps(reviews, strength, existing=()):
    ps = list(existing)
    for item in reviews:
        step = {k: item[k] for k in (*DETAILS, "decision")}
        if "photoshop_action" in item:
            step.update(executor="photoshop", **item["photoshop_action"])
            if step["action"] != "clone_patch":
                step["strength"] = strength
        elif "adobe_action" in item:
            step.update(executor="adobe", **item["adobe_action"])
        else:
            step.update(executor="manual", action=item["decision"])
        ps.append(step)
    actions = [s["action"] for s in ps if s["executor"] == "adobe"]
    if len(set(actions)) != len(actions):
        raise ValueError("同一张照片不能重复指定同一 Adobe 自动操作")
    patches = [s for s in ps if s["action"] == "clone_patch"]
    regions = [s for s in ps if s["action"] == "skin_retouch"]
    if any(s["executor"] == "photoshop" for s in ps) and "remove_blemishes" in actions:
        raise ValueError("本机精修不能同时指定整图祛瑕")
    if len(patches) > 12:
        raise ValueError("每张最多点修 12 处")
    for step in patches:
        if (step["target"] == step["sample"] or
                not all(math.isfinite(v) for v in (*step["target"], *step["sample"], step["radius"]))):
            raise ValueError("Photoshop 修补和取样坐标须有效且不同")
    skin.validate_regions(regions)
    portrait.validate(ps)
    for i, step in enumerate(ps, 1):
        step["id"] = f"P{i}"
    return ps


def build_steps(plan: dict) -> dict:
    groups = [{k: g[k] for k in ("id", "style_name", "lighting", "rationale") if k in g}
              for g in plan["style_groups"]]
    order = {g["id"]: i for i, g in enumerate(groups)}
    photos = sorted(plan["photos"], key=lambda p: (order[p["style_group"]], p["manifest_order"]))
    return {"schema_version": "adobe-steps/1", "example_only": plan.get("example_only", False),
            **({"retouch_strength": plan["retouch_strength"]} if "retouch_strength" in plan else {}),
            "develop_revision": plan["develop_revision"], "review_revision": plan["review_revision"],
            **({k: plan[k] for k in ("framing", "framing_revision", "frame_sequence")}
               if "framing_revision" in plan else {}),
            "csv_revision": framing.application_revision(plan),
            "global_style_summary": plan.get("global_style_summary", ""), "style_groups": groups,
            "photos": [_photo_steps(p, plan.get("retouch_strength", "natural"),
                                    plan.get("style_input", {}).get("references", {}),
                                    plan.get("sync_input", {}).get("samples", {})) for p in photos]}


def _text(value):
    # Keep input prose inert even in renderers which accept raw HTML and remote Markdown images.
    text = html.escape(str(value), quote=False)
    return re.sub(r"([\\`*_[\]#!|~])", r"\\\1", " ".join(text.splitlines()))


def _number(value):
    return "未记录" if value is None else format(value, "+.10g") if value else "0"


def _step_lines(step):
    label = LABELS[step["action"]]
    if step["action"] == "clone_patch":
        label += f' · 目标 {step["target"]}，取样 {step["sample"]}，半径为短边的 {step["radius"]:.2%}'
    elif step["action"] == "skin_retouch":
        label += " · " + skin.describe(step)
    elif step["action"] in ("portrait_detail", "clone_region"):
        label += " · " + portrait.describe(step)
    elif "target" in step:
        label += " · " + TARGETS[step["target"]]
    yield f"#### {step['id']}　{label}\n"
    for key, title in DETAILS.items():
        if step[key]:
            yield f"- **{title}**　{_text(step[key])}"
    if step.get("settings"):
        values = " · ".join(f"{_text(k)} {_number(v)}" for k, v in sorted(step["settings"].items()))
        yield f"- **手工试调**　{values}"
    if step["action"] == "masked_tone":
        yield (f"- **Adobe 曝光**　{_number(step['options']['exposure'])}，与 {step['alternative_to']} 二选一。"
               "先对照整图，再用 100% 检查发丝与肩线。")
    if step["action"] == "remove_blemishes":
        yield "- **范围**　工具处理整图。要保护痣、雀斑或只处理某一点时改为手工修复。放大检查毛孔和个人特征。"
    if step.get("setting_changes"):
        yield "\n| 滑块 | 当前值 | 方案目标 | 最终值 | 变化量 | 处理 |"
        yield "| --- | ---: | ---: | ---: | ---: | --- |"
        for key in sorted(step["setting_changes"], key=lambda k: SLIDER_ORDER.get(k, len(SLIDERS))):
            change = step["setting_changes"][key]
            values = " | ".join(_number(change[k]) for k in ("current", "requested", "final", "delta"))
            status = {"planned": "按方案", "clamped": "已限幅", "skipped": "跳过，沿用原值"}[change["status"]]
            unit = {"Exposure2012": " (EV)", "Temperature": " (K)"}.get(key, "")
            yield f"| {SLIDERS.get(key, '')}{unit} `{key}` | {values} | {status} |"
    yield ""


def markdown(steps: dict) -> str:
    groups = {g["id"]: g for g in steps["style_groups"]}
    lines = ["# 人像修图步骤", "", "**仅供审阅，尚未执行。** 先确认创建每组的代表照虚拟副本，"
             "检查实际效果并认可后再批量。Adobe 仅处理已授权的显影导出图，逐步对照，异常时保留上一版。",
             "", f"显影版本 `{steps['develop_revision']}`", "", f"审阅版本 `{steps['review_revision']}`", ""]
    if steps["example_only"]:
        lines.extend(["**样例，禁止执行。**", ""])
    if steps["global_style_summary"]:
        lines.extend([_text(steps["global_style_summary"]), ""])
    last = None
    for i, photo in enumerate(steps["photos"], 1):
        group = groups[photo["style_group"]]
        if last != group["id"]:
            lines.extend([f"## {_text(group['style_name'])}", "", _text(group["rationale"]), ""])
            if group.get("lighting"):
                lines.extend([_text(group["lighting"]), ""])
            last = group["id"]
        badge = " · 代表照" if photo["preview"] else ""
        path = html.escape(photo["source_path"], quote=False).replace("\n", "&#10;").replace("\r", "&#13;")
        lines.extend([f"### {i:03d}{badge}　<code>{path}</code>", ""])
        if decision := photo.get("style_comparison"):
            labels = "、".join(decision["references"]) or "个人偏好或保留原状"
            lines.extend([f"风格匹配 · {_text(labels)} · {_text(decision['reason'])}", ""])
        for note in photo["notes"].splitlines()[1:]:
            lines.extend([_text(note), ""])
        lines.extend(["**01　Lightroom Classic**", ""])
        for step in photo["lightroom"]:
            lines.extend(_step_lines(step))
        lines.extend(["**02　Photoshop 精修**", "", ASSESSMENT[photo["photoshop_assessment"]], ""])
        for step in photo["photoshop"]:
            lines.extend(_step_lines(step))
        if "frame_plan" in photo:
            mode = "审片通过后按比例另存" if framing.delivery_enabled(steps) else "仅供建议"
            lines.extend([f"**03　重新构图 · {mode}**", "", _text(photo["framing"]["reason"]), ""])
            if note := framing.background_note(photo):
                lines.extend([_text(note), ""])
            for ratio, variant in photo["frame_plan"]["variants"].items():
                decision = variant["selected"]
                status = "略过此比例" if variant["omitted"] else decision["name"]
                notes = "、".join(decision["blocked"] + decision["notes"])
                lines.append(f'- {_text(ratio)} · {_text(status)} · 保留 {decision["area"]:.1%} · '
                             f'顺时针 {decision["edit"]["angle"]:g}°　{_text(notes)}')
            lines.append("")
    lines.extend(["---", "", "**审片**　对照原片预览、Lightroom 显影图和获准的 Adobe 试修图。"
                  "核对肤色、纹理与蒙版边缘。先审每组代表照，再按每张自己的参数执行。", ""])
    return "\n".join(lines)


def write_steps(plan: dict, folder: Path) -> None:
    steps = build_steps(plan)
    payload = json.dumps(steps, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    (folder / "adobe-steps.json").write_text(payload + "\n", encoding="utf-8", newline="\n")
    (folder / "adobe-steps.md").write_text(markdown(steps), encoding="utf-8", newline="\n")
