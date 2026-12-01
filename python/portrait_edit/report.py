from __future__ import annotations

import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def _escape(value):
    return html.escape(str(value))


def _thumbnail(preview: str | None) -> str:
    if not preview or not Path(preview).is_file():
        return ""
    url = _escape(Path(preview).resolve().as_uri())
    return f'<a href="{url}"><img src="{url}" loading="lazy" alt="输入预览"></a>'


def _photo_notes(notes: str) -> str:
    lines = notes.strip().splitlines()
    if not lines:
        return ""
    result = f'<h4>首要判断</h4><p>{_escape(lines[0])}</p>'
    if len(lines) > 1:
        rest = "\n".join(lines[1:])
        result += f'<h4>备注与人工复核</h4><p class="multiline">{_escape(rest)}</p>'
    return result


def _number(value, signed=False):
    if value is None:
        return "未记录"
    return format(value, "+.10g" if signed and value != 0 else ".10g")


def _settings_table(photo):
    changes = photo.get("setting_changes")
    if not changes:
        settings = " · ".join(f"{_escape(k)} {_escape(v)}" for k, v in photo["global_settings"].items())
        return f'<p>{settings or "沿用当前全局设置"}</p>'
    labels = {"planned": "按方案", "clamped": "已限幅", "skipped": "跳过，沿用原值"}
    rows = []
    for key, change in changes.items():
        values = [_escape(key), _number(change["current"]), _number(change["requested"]),
                  _number(change["final"]), _number(change["delta"], signed=True), labels[change["status"]]]
        rows.append("<tr>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>")
    head = "".join(f'<th scope="col">{s}</th>' for s in ("滑块", "当前值", "方案目标", "最终值", "变化量", "处理"))
    return f'<div class="table-scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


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
        tiles.append(f'<figure>{_thumbnail(photo.get("preview_path"))}<figcaption>'
                     f'<a href="#photo-{index}" title="{source}">{_escape(path.name)}</a>'
                     f'{folder}<small>{_escape(stamp)}</small>{marks}</figcaption></figure>')
    return ('<h3>同组连拍对照</h3><div class="sequence" role="region" aria-label="同组连拍对照" tabindex="0">'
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


def _photoshop_section(photos: list[dict]) -> str:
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
            suggestions.append(_proposal(decisions[review["decision"]], fields))
        cards.append(f'<article>{_thumbnail(photo.get("preview_path"))}<div>'
                     f'<h3><a href="#photo-{index}">{_escape(Path(source).name)}</a></h3>'
                     f'<small>{_escape(source)}</small><ol>{"".join(suggestions)}</ol></div></article>')

    summary = ""
    if missing:
        summary = f"<p>还有 {missing} 张照片尚无结构化评估。</p>"
    elif not cards:
        summary = "<p>本批已评估，暂无 Photoshop 精修建议。</p>"
    return (f'<section><h2>Photoshop 精修候选 · {len(cards)} 张</h2>{summary}'
            f'{"".join(cards)}</section>')


def write_report(plan_path: str | Path, output_path: str | Path) -> Path:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
    groups = {g["id"]: g for g in plan["style_groups"]}
    targets = {"facial_skin": "面部皮肤", "iris_pupil": "虹膜和瞳孔",
               "hair": "头发", "background": "背景", "subject": "主体"}
    members = {group_id: [] for group_id in groups}
    for index, photo in enumerate(plan["photos"], start=1):
        members[photo["style_group"]].append((index, photo))
    sections = []
    for group_id, group in groups.items():
        cards = []
        for index, item in members[group_id]:
            source = item["source_path"]
            thumb = _thumbnail(item.get("preview_path"))
            proposals = []
            for local in item.get("local_adjustments", []):
                proposals.append(_local_proposal(local, targets.get(local["target"], local["target"])))
            mark = " · 代表照" if item.get("preview") else ""
            review = f'<ol>{"".join(proposals)}</ol>' if proposals else '<p>无局部调整建议</p>'
            cards.append(f'<article id="photo-{index}">{thumb}<div><h3>{_escape(Path(source).name)}{mark}</h3>'
                         f'<small>{_escape(source)}</small><p>评分 {_escape(item.get("score", "—"))} · '
                         f'置信度 {_escape(item.get("confidence", "—"))}</p>'
                         f'{_photo_notes(item.get("notes", ""))}<h4>全局显影目标值</h4>'
                         f'{_settings_table(item)}<h4>局部精修建议</h4>'
                         f'{review}</div></article>')
        sections.append(f'<section><h2>{_escape(group["style_name"])} · {len(cards)} 张</h2>'
                        f'<p>{_escape(group["rationale"])}</p>{_sequence(members[group_id])}{"".join(cards)}</section>')
    warnings = "".join(f"<li>{_escape(w)}</li>" for w in plan.get("warnings", []))
    revisions = ""
    if plan.get("develop_revision") and plan.get("review_revision"):
        revisions = (f'<p><small>显影版本 <code>{_escape(plan["develop_revision"][:12])}</code> · '
                     f'审阅版本 <code>{_escape(plan["review_revision"][:12])}</code></small></p>')
    document = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>人像修图审阅</title>
<style>
body{{font:16px/1.55 system-ui,sans-serif;background:#faf9f6;color:#272b29;max-width:1050px;margin:auto;padding:24px}}
article{{display:flex;align-items:flex-start;gap:20px;background:white;border-top:1px solid #c7cfca;padding:18px;overflow-wrap:anywhere}}
img{{width:145px;max-height:210px;object-fit:contain}} h3,h4,p,ul{{margin:0 0 8px}} h4{{margin-top:12px}}
ol{{margin:0;padding-left:1.5em}} dl{{margin:4px 0 10px}} dt{{display:inline;font-weight:600}}
dd{{display:inline;margin-left:0.6em}} dd::after{{content:"";display:block}} .multiline{{white-space:pre-line}}
small{{color:#575e58}} @media(max-width:600px){{article{{display:block}}}}
.sequence{{display:flex;gap:12px;overflow-x:auto;padding:4px 0 12px;margin-bottom:12px}}
.sequence figure{{flex:0 0 176px;margin:0}} .sequence img{{width:100%;height:180px;background:#eae8e4}}
figcaption{{overflow-wrap:anywhere}} figcaption small{{display:block;font-variant-numeric:tabular-nums}}
.flag{{display:inline-block;background:#f7e4bc;color:#56380a;padding:1px 5px;margin:2px 4px 0 0;font-size:.8rem}}
article>div{{min-width:0}} .table-scroll{{overflow-x:auto}} table{{border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;padding:3px 10px 3px 0;white-space:nowrap;border-bottom:1px solid #deded8}}
</style></head><body><h1>人像修图审阅</h1><p>{_escape(plan.get("global_style_summary", ""))}</p>
<p>{len(plan["photos"])} 张照片 · {len(groups)} 个风格组。缩略图显示输入画面，请在 Lightroom 虚拟副本中检查显影效果。局部建议待人工逐项复核。</p>
{revisions}
{_photoshop_section(plan["photos"])}
{("<h2>显影限幅与人工复核</h2><ul>" + warnings + "</ul>") if warnings else ""}
{"".join(sections)}</body></html>"""
    out = Path(output_path)
    if out.suffix.lower() not in {".htm", ".html"}:
        raise ValueError("Report output must be an HTML file")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(document, encoding="utf-8")
    return out
