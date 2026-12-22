from __future__ import annotations

import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import frame_report, optics, portrait, skin
from .adobe_steps import ASSESSMENT, LABELS, SLIDERS, build_steps

_ICONS = {
    "flag": "M5 21V4q3-2 7 0t7 0v10q-3 2-7 0t-7 0",
    "photos": "M4 5h16v12H4z M7 21h10 M4 14l5-5 5 5 2-2 4 4",
    "warning": "M12 3 1.5 21h21z M12 10v4 M12 17v.1",
    "brush": "M10 14 19 3a1.5 1.5 0 0 1 2 2L10 16 M11 17c0 4-5 4-9 4 4-2 1-8 6-8a4 4 0 0 1 3 4Z",
    "expand": "M4 10V4h6 M14 4h6v6 M20 14v6h-6 M10 20H4v-6",
    "up": "M5 11l7-7 7 7 M12 4v16",
}


def _icon(name: str) -> str:
    return (f'<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{_ICONS[name]}"/></svg>')


def _escape(value):
    return html.escape(str(value))


def _thumbnail(photo: dict, *, caption: bool = False, label: str = "输入预览") -> str:
    preview = photo.get("preview_path")
    if not preview or not Path(preview).is_file():
        message = f'<span class="frame missing">{_icon("photos")}未找到输入预览</span>'
        if caption and preview:
            message += f'<figcaption>请检查预览路径 <bdi>{_escape(preview)}</bdi></figcaption>'
        return message
    url = _escape(Path(preview).resolve().as_uri())
    name = _escape(Path(photo["source_path"]).name)
    image = (f'<a class="frame" href="{url}" title="放大查看{_escape(label)}">'
             f'<img src="{url}" loading="lazy" alt="{name} 的{_escape(label)}"></a>')
    if caption:
        image += f'<figcaption>输入预览<a href="{url}">{_icon("expand")}打开大图</a></figcaption>'
    return image


def _representative(photo: dict) -> str:
    return f'<span class="representative">{_icon("flag")}代表照</span>' if photo.get("preview") else ""


def _culling_label(photo):
    row = photo.get("culling")
    if not row:
        return ""
    origin = "文件评分" if "manual" not in row else ("人工评分" if row["manual"] else "建议评分")
    return f'<small class="culling">选片 {_escape(row["id"])} · {_escape(row["stars"])} 星 · {origin}</small>'


def _selection_summary(plan):
    selection = plan.get("selection")
    if not selection:
        return ""
    basis = "XMP 星级" if selection["kind"] == "xmp" else (
        "仅人工评分" if selection["rating_source"] == "user" else "报告最终星级")
    levels = selection["levels"]
    scope = "全部有星" if levels == [1, 2, 3, 4, 5] else "、".join(_escape(n) for n in levels) + " 星"
    notes = [f'<li>{_escape(p["id"])} · {_escape(p["source_path"])} · {_escape(p["reason"])}</li>'
             for p in selection["skipped"]]
    for group in selection["composite_groups"]:
        kind = "全景拼接" if group["kind"] == "panorama" else "包围曝光"
        notes.append(f'<li>{kind} {_escape(group["group"])} · 本批包含 {_escape(group["selected"])}'
                     f' / {_escape(group["total"])} 帧</li>')
    extra = f'<ul>{"".join(notes)}</ul>' if notes else ""
    return (f'<details class="selection"><summary>{basis} · {scope} · 命中 {_escape(selection["matched"])} 张'
            f' · 跳过 {len(selection["skipped"])} 张 · 本批 {len(plan["photos"])} 张</summary>'
            f'<small>选片来源 <bdi>{_escape(selection["input"])}</bdi></small>{extra}</details>')


def _photo_notes(notes: str) -> str:
    lines = notes.strip().splitlines()
    if not lines:
        return ""
    result = f'<div class="judgment"><h4>首要判断</h4><p>{_escape(lines[0])}</p></div>'
    if len(lines) > 1:
        rest = "\n".join(lines[1:])
        result += f'<h4>备注与人工复核</h4><p class="multiline">{_escape(rest)}</p>'
    return result


def _number(value, signed=False):
    if value is None:
        return "未记录"
    return format(value, "+.10g" if signed and value != 0 else ".10g")


def _style_summary(plan):
    inputs = plan.get("style_input")
    if not inputs:
        return ""
    parts = ['<section class="wrap style-board"><h2>风格依据</h2>']
    memory = inputs["memory"]
    if memory:
        parts.append(f'<h4>个人偏好 · {_escape(memory["profile"])} · {memory["count"]} 条</h4>')
        parts.extend(f'<p>{_escape(note)}</p>' for note in memory["notes"])
        deltas = "　".join(f'{_escape(SLIDERS.get(k, k))} {_number(v, True)}'
                          for k, v in sorted(memory["deltas"].items()))
        if deltas:
            parts.append(f'<small>已认可变化量的中位数　{deltas}</small>')
    if inputs["references"]:
        parts.append('<div class="style-images">')
        for key, ref in inputs["references"].items():
            caption = _escape(plan["style"]["observations"][key])
            tone = ref["tone"]
            luma = " / ".join(map(str, tone["luma_p10_p50_p90"]))
            parts.append(f'<figure id="style-{_escape(key)}">{_thumbnail(ref, label="参考图")}'
                         f'<figcaption><b>参考图 {_escape(key)}</b> · {caption}</figcaption>'
                         f'<small>全图亮度 P10 / 50 / 90　{_escape(luma)}<br>'
                         f'饱和度中位数　{_escape(tone["saturation_p50"])} / 255</small><br>'
                         f'<small>{_escape(ref["source_path"])}</small></figure>')
        parts.append("</div>")
    return "".join(parts) + "</section>"


def _sync_summary(plan):
    samples = plan.get("sync_input", {}).get("samples", {})
    parts = []
    for group, sample in samples.items():
        if not sample["changes"] and not plan["sync_input"].get("framing"):
            continue
        parts.append(f'<h4>{_escape(group)} · {_escape(sample["source_path"])}</h4><div class="style-images">')
        for key, label in (("before_path", "原版打样"), ("render_path", "手调后的代表照")):
            if sample.get(key):
                image = _thumbnail({"source_path": sample["source_path"], "preview_path": sample[key]}, label=label)
                parts.append(f'<figure>{image}<figcaption>{label}</figcaption></figure>')
        parts.append("</div>")
    if not parts:
        return ""
    message = ("根据手调样片重新定位各片人物，需重新打样检查。" if plan["sync_input"].get("framing")
               else "下方展示原副本的手调效果。新方案仅同步支持的全局滑块，需重新打样检查。")
    return ('<section class="wrap style-board"><h2>手调前后对照</h2>'
            f'<p>{message}</p>'
            + "".join(parts) + "</section>")


def _style_detail(photo):
    parts = []
    if decision := photo.get("style_match"):
        refs = "、".join(f'<a href="#style-{_escape(k)}">{_escape(k)}</a>' for k in decision["references"])
        weight = decision["memory_weight"]
        parts.append(f'<h4>风格匹配　{refs}</h4><p>{_escape(decision["reason"])}</p>')
        if weight:
            parts.append(f'<small>偏好变化采用比例 {weight:.0%}</small>')
        for key, change in photo.get("style_trace", {}).items():
            if not change["delta"]:
                continue
            origin = "看图调整" if change["origin"] == "visual" else "个人偏好"
            parts.append(f'<p><small>{origin} · {_escape(SLIDERS.get(key, key))}　'
                         f'基础 {_number(change["base"])}　增量 {_number(change["delta"], True)}</small></p>')
    if sync := photo.get("manual_sync"):
        parts.append(f'<h4>手调代表照同步</h4><small>{_escape(sync["representative"])}</small>')
        for key, edit in sync["changes"].items():
            parts.append(f'<p>{_escape(SLIDERS.get(key, key))} · 代表照手调 {_number(edit["hand"])}'
                         f'　此片 {_number(edit["previous"])} → {_number(edit["target"])}</p>')
    return "".join(parts)


def _settings_table(photo):
    changes = photo.get("setting_changes")
    if not changes:
        settings = "".join(f'<span>{_escape(k)} <b>{_escape(v)}</b></span>'
                           for k, v in photo["global_settings"].items())
        return f'<p class="settings">{settings or "其余滑块沿用当前值"}</p>'
    labels = {"planned": "按方案", "clamped": "已限幅", "skipped": "跳过，沿用原值"}
    columns = ("当前值", "方案目标", "最终值", "变化量")
    rows = []
    for key, change in changes.items():
        values = (_number(change["current"]), _number(change["requested"]),
                  _number(change["final"]), _number(change["delta"], signed=True))
        cells = "".join(f'<td data-label="{label}">{v}</td>' for label, v in zip(columns, values))
        status = change["status"]
        attention = ' class="attention"' if status != "planned" else ""
        label = f'{SLIDERS.get(key, "")}<small>{_escape(key)}</small>'
        rows.append(f'<tr{attention}><th scope="row">{label}</th>{cells}<td>{labels[status]}</td></tr>')
    head = "".join(f'<th scope="col">{s}</th>' for s in ("滑块", *columns, "处理"))
    return (f'<div class="table-scroll" role="region" aria-label="滑块对照" tabindex="0">'
            f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def _capture_time(value):
    if not isinstance(value, str) or not value:
        return None
    # Local JPEGs may carry EXIF dates, Lightroom exports ISO 8601.
    value = value.strip()
    if value[4:5] == ":" and value[7:8] == ":":
        value = value[:10].replace(":", "-") + value[10:]
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _sequence(members):
    if len(members) < 2:
        return ""
    frames = [(index, photo, _capture_time(photo.get("captured_at"))) for index, photo in members]
    all_zoned = all(dt.tzinfo is not None for _, _, dt in frames if dt)

    def sort_key(frame):
        index, photo, dt = frame
        if dt and all_zoned:
            dt = dt.astimezone(timezone.utc)
        return (dt is None, dt.replace(tzinfo=None) if dt else datetime.max, photo.get("manifest_order", index))

    tiles = []
    filenames = Counter(Path(p["source_path"]).name.casefold() for _, p in members)
    for index, photo, dt in sorted(frames, key=sort_key):
        changes = photo.get("setting_changes", {}).values()
        flags = []
        if any(c["large_change"] for c in changes):
            flags.append("调整幅度大")
        if any(c["at_limit"] for c in changes):
            flags.append("触及限幅")
        if any(r["decision"] == "check_original" for r in photo.get("photoshop_review", [])):
            flags.append("原片 1:1 复核")
        source = _escape(photo["source_path"])
        path = Path(photo["source_path"])
        folder = f'<small>{_escape(path.parent)}</small>' if filenames[path.name.casefold()] > 1 else ""
        stamp = dt.isoformat(sep=" ") if dt else "拍摄时间未记录"
        marks = "".join(f'<span class="flag">{flag}</span>' for flag in flags)
        tiles.append(f'<figure>{_thumbnail(photo)}<figcaption>'
                     f'<a href="#photo-{index}" title="{source}">{_escape(path.name)}</a>{_representative(photo)}'
                     f'{folder}<small>{_escape(stamp)}</small>{marks}</figcaption></figure>')
    return ('<div class="sequence" role="region" aria-label="同组连拍对照" tabindex="0">'
            + "".join(tiles) + "</div>")


def _proposal(title: str, fields) -> str:
    details = "".join(f'<dt>{label}</dt><dd class="multiline">{_escape(value)}</dd>'
                      for label, value in fields if value and value.strip())
    return f'<li><b>{_escape(title)}</b><dl>{details}</dl></li>'


def _local_proposal(local: dict, target_name: str) -> str:
    sliders = " · ".join(f"{k} {v}" for k, v in local.get("settings", {}).items())
    return _proposal(target_name, (("位置", local.get("location")), ("观察依据", local.get("observation")),
                                   ("操作", local["instruction"]), ("建议滑块", sliders),
                                   ("停手条件", local.get("stop_when"))))


def _photoshop_section(photos: list[dict], strength: str) -> str:
    missing = sum("photoshop_review" not in photo for photo in photos)
    if missing == len(photos):
        return ""

    decisions = {"retouch": "建议精修", "check_original": "先看原片 1:1"}
    cards = []
    for index, photo in enumerate(photos, start=1):
        reviews = photo.get("photoshop_review")
        if not reviews:
            continue
        source = photo["source_path"]
        suggestions = []
        for review in reviews:
            fields = (("位置", review["location"]), ("观察依据", review["observation"]),
                      ("操作", review["instruction"]), ("停手条件", review["stop_when"]))
            label = decisions[review["decision"]]
            if "photoshop_action" in review:
                action = review["photoshop_action"]
                label = LABELS[action["action"]] + "（拟执行）"
                if action["action"] == "skin_retouch":
                    fields += (("局部参数", skin.describe(dict(action, strength=strength))),)
                elif action["action"] in ("portrait_detail", "clone_region"):
                    fields += (("局部参数", portrait.describe(dict(action, strength=strength))),)
                else:
                    fields += (("目标 / 取样", f'{action["target"]} / {action["sample"]}，半径为短边的 {action["radius"]:.2%}'),)
            suggestions.append(_proposal(label, fields))
        cards.append(f'<article>{_thumbnail(photo)}<div>'
                     f'<h3><a href="#photo-{index}">{_escape(Path(source).name)}</a></h3>'
                     f'<small>{_escape(source)}</small><ol>{"".join(suggestions)}</ol></div></article>')

    summary = ""
    if missing:
        summary = f"<p>还有 {missing} 张照片尚无结构化评估。</p>"
    elif not cards:
        summary = "<p>本批已评估，暂无 Photoshop 精修建议。</p>"
    planned = sum(any("photoshop_action" in item for item in p.get("photoshop_review", [])) for p in photos)
    if planned:
        summary += f"<p>其中 {planned} 张计划在本机精修。修后需检查肤色、纹理和边界，未通过的照片保留显影图。</p>"
    return (f'<section class="retouch wrap" id="retouch"><h2>Photoshop 精修候选 · {len(cards)} 张</h2>{summary}'
            f'{"".join(cards)}</section>')


def _step_summary(photo):
    if not photo:
        return ""
    parts = ['<details class="steps"><summary>查看修图步骤</summary>']
    for key, title in (("lightroom", "Lightroom Classic"), ("photoshop", "Photoshop 精修")):
        parts.append(f'<h4>{title}</h4>')
        if key == "photoshop":
            parts.append(f'<small>{ASSESSMENT[photo["photoshop_assessment"]]}</small>')
        for step in photo[key]:
            label = LABELS[step["action"]]
            if step["action"] == "skin_retouch":
                label += " · " + skin.describe(step)
            elif step["action"] in ("portrait_detail", "clone_region"):
                label += " · " + portrait.describe(step)
            if "alternative_to" in step:
                label += f' · 曝光 {step["options"]["exposure"]:+g}，与 {step["alternative_to"]} 二选一'
            parts.append(f'<p><b>{step["id"]}　{label}</b><br>{_escape(step["instruction"])}</p>')
    return "".join(parts) + "</details>"


def _photo_detail(index: int, photo: dict, group_anchor: str, steps) -> str:
    targets = {"facial_skin": "面部皮肤", "iris_pupil": "虹膜和瞳孔",
               "hair": "头发", "background": "背景", "subject": "主体"}
    proposals = "".join(_local_proposal(local, targets.get(local["target"], local["target"]))
                        for local in photo.get("local_adjustments", []))
    review = f'<ol>{proposals}</ol>' if proposals else '<p>无局部调整建议</p>'
    manual = '<span>待人工复核</span>' if proposals else ""
    source = photo["source_path"]
    lens = photo.get("lens_correction")
    lens_plan = f'<h4>镜头校正 · 计划</h4><p>{_escape(optics.describe(lens))}</p>' if lens else ""
    panels = "".join(f'<h4>{_escape(item["panel"])} · 待手工复核，未应用</h4>'
                     f'<p>{_escape(item["observation"])}　{_escape(item["instruction"])}</p>'
                     f'<small>停手条件　{_escape(item["stop_when"])}</small>'
                     for item in photo.get("lightroom_review", []))
    swatches = ""
    samples = photo.get("studio_direction", {}).get("rgb", {})
    for name, label in (("skin", "肤色"), ("outfit", "服装"), ("jewelry", "饰品"), ("background", "背景"),
                        ("neutral", "灰卡"), ("distraction", "干扰色")):
        rgb = samples.get(name)
        if isinstance(rgb, list) and len(rgb) == 3 and all(type(v) is int and 0 <= v <= 255 for v in rgb):
            value = "#%02X%02X%02X" % tuple(rgb)
            swatches += f'<span style="color:{value}">■</span> {label} {value}　'
    return f"""<article id="photo-{index}">
<figure class="proof">{_thumbnail(photo, caption=True)}</figure>
<div>
<div class="identity">
<h3>{_escape(Path(source).name)}</h3>{_representative(photo)}
<div class="rating">评分 <b>{_escape(photo.get("score", "—"))}</b>
置信度 <b>{_escape(photo.get("confidence", "—"))}</b></div>
</div>
<small class="path">{_escape(source)}</small>
{_culling_label(photo)}
{_photo_notes(photo.get("notes", ""))}
{swatches}
{frame_report.detail(photo, index)}
{_style_detail(photo)}
{lens_plan}
<h4>全局显影目标值</h4>
{_settings_table(photo)}
{panels}
<h4>局部精修建议{manual}</h4>
{review}
{_step_summary(steps.get(source))}
<a class="back" href="#{group_anchor}">{_icon("up")}返回本组</a>
</div>
</article>"""


def _group_section(number: int, group: dict, members: list, steps) -> str:
    anchor = f"group-{number}"
    sequence = _sequence(members)
    label = f'同组连拍对照<span>{len(members)} 张输入预览</span>' if sequence else "单张审阅"
    lighting = f'<p>{_escape(group["lighting"])}</p>' if group.get("lighting") else ""
    jump = ""
    if sequence:
        representative = next((i for i, photo in members if photo.get("preview")), None)
        title = f'{_icon("flag")}查看代表照' if representative else "逐张审阅"
        jump = f'<a class="jump" href="#photo-{representative or members[0][0]}">{title}</a>'
    details = "".join(_photo_detail(i, photo, anchor, steps) for i, photo in members)
    return f"""<section id="{anchor}">
<div class="contact">
<div class="wrap sheet">
<div class="direction">
<h2>{_escape(group["style_name"])}</h2>
<div class="count">{_icon("photos")}{label}</div>
<div class="description">{lighting}<p>{_escape(group["rationale"])}</p></div>
{jump}
</div>
{sequence}
</div>
</div>
<div class="wrap shots">{details}</div>
</section>"""


def _header(plan: dict, groups: dict, has_retouch: bool, downloads: str) -> str:
    photos = plan["photos"]
    links = []
    if "framing_revision" in plan:
        links.append(f'<a href="#framing">{_icon("expand")}构图对照 <b>{len(photos)} 张</b></a>')
    if has_retouch:
        count = sum(bool(photo.get("photoshop_review")) for photo in photos)
        links.append(f'<a href="#retouch">{_icon("brush")}Photoshop 候选 <b>{count} 张</b></a>')
    if plan.get("warnings"):
        links.append(f'<a href="#warnings">{_icon("warning")}限幅复核 <b>{len(plan["warnings"])} 项</b></a>')
    review = f'<nav aria-label="人工复核">{"".join(links)}</nav>' if links else ""
    index = ""
    if len(groups) > 1:
        names = "".join(f'<a href="#group-{i}">{_escape(group["style_name"])}</a>'
                        for i, group in enumerate(groups.values(), start=1))
        index = f'<nav class="index" aria-label="风格组">{names}</nav>'
    summary = f'<p>{_escape(plan["global_style_summary"])}</p>' if plan.get("global_style_summary") else ""
    return f"""<header id="top" class="wrap">
<div class="bar">
<h1><svg class="aperture" viewBox="0 0 40 40" aria-hidden="true">
<circle cx="20" cy="20" r="19" fill="currentColor"/>
<path fill="white" d="M12 20 16 13h8l4 7-4 7h-8z"/>
<path fill="none" stroke="white" stroke-width="1.6" d="M16 13h22 M24 13l11 19 M28 20 17 39 M24 27H2 M16 27 5 8 M12 20 23 1"/>
</svg>人像修图审阅</h1>
<span class="total">{len(photos)} 张照片<span>{len(groups)} 个风格组</span></span>
{review}
</div>
{_selection_summary(plan)}{summary}{index}{downloads}
</header>"""


def write_report(plan_path: str | Path, output_path: str | Path, *, published_dir: Path | None = None) -> Path:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
    steps, downloads = {}, ""
    base = Path(plan_path).parent
    if (plan.get("review_revision") and (base / "adobe-steps.json").is_file()
            and (base / "adobe-steps.md").is_file()):
        exported = json.loads((base / "adobe-steps.json").read_text("utf-8"))
        if exported == build_steps(plan):
            steps = {p["source_path"]: p for p in exported["photos"]}
            root = (published_dir or base).resolve()
            prompt = f"$portrait-batch-edit 仅预检 {root / 'adobe-steps.json'}，列出代表照和可用动作。不要创建副本或上传。"
            downloads = f"""<nav class="index" aria-label="修图步骤">
<a href="{_escape((root / 'adobe-steps.md').as_uri())}">中文步骤单</a>
<a href="{_escape((root / 'adobe-steps.json').as_uri())}">Codex 步骤 JSON</a>
<details><summary>复制预检指令</summary><code>{_escape(prompt)}</code></details></nav>"""
    groups = {g["id"]: g for g in plan["style_groups"]}
    members = {group_id: [] for group_id in groups}
    for index, photo in enumerate(plan["photos"], start=1):
        members[photo["style_group"]].append((index, photo))
    sections = "".join(_group_section(i, group, members[group_id], steps)
                       for i, (group_id, group) in enumerate(groups.items(), start=1))
    retouch = _photoshop_section(plan["photos"], plan.get("retouch_strength", "natural"))
    warnings = "".join(f"<li>{_escape(w)}</li>" for w in plan.get("warnings", []))
    if warnings:
        warnings = (f'<section id="warnings" class="wrap warnings"><h2>显影限幅与人工复核</h2>'
                    f'<ul>{warnings}</ul></section>')
    revisions = ""
    if plan.get("develop_revision") and plan.get("review_revision"):
        revisions = (f'<span>显影版本 {_escape(plan["develop_revision"][:12])}</span>'
                     f'<span>审阅版本 {_escape(plan["review_revision"][:12])}</span>')
    css = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>人像修图审阅</title>
<style>
{css}
</style>
</head>
<body>
{_header(plan, groups, bool(retouch), downloads)}
<main>
{frame_report.editor(plan)}
{_style_summary(plan)}
{_sync_summary(plan)}
{sections}
{retouch}
{warnings}
</main>
<footer class="wrap">
<p>报告展示输入预览，请在 Lightroom 虚拟副本中检查显影效果。局部建议需逐项人工复核。</p>
{revisions}
<a href="#top">{_icon("up")}返回顶部</a>
</footer>
</body>
</html>"""
    out = Path(output_path)
    if out.suffix.lower() not in {".htm", ".html"}:
        raise ValueError("Report output must be an HTML file")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(document, encoding="utf-8")
    return out
