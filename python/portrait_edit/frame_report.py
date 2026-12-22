"""An offline contact strip and crop editor embedded in the existing report."""

import html
import json
from pathlib import Path

from . import framing


def detail(photo, index):
    if "frame_plan" not in photo:
        return ""
    obs = photo["framing"]
    lines = [f'<h4>重新构图 · {framing.SHOTS[obs["shot"]]}</h4><p>{html.escape(obs["reason"])}</p>']
    if note := framing.background_note(photo):
        lines.append(f'<p>{html.escape(note)}</p>')
    for ratio, variant in photo["frame_plan"]["variants"].items():
        choice = variant["selected"]
        text = "跳过该比例" if variant["omitted"] else (
            f'{choice["name"]} · 保留 {choice["area"]:.1%} · 顺时针 {choice["edit"]["angle"]:g}°')
        notes = "　".join(choice["blocked"] + choice["notes"])
        lines.append(f'<p>{html.escape(ratio)}　{html.escape(text)}　{html.escape(notes)}</p>')
    lines.append(f'<a href="#framing" data-review-photo="{index}">查看此片构图</a>')
    return "".join(lines)


def editor(plan):
    if "framing_revision" not in plan:
        return ""
    board = plan["frame_sequence"]
    summary = framing.summary(plan)
    counts = "　".join(f"{framing.SHOTS[k]} {v}" for k, v in board["counts"].items())
    missing = "、".join(framing.SHOTS[k] for k in board["missing"])
    missing = "　未收录" + missing if missing else ""
    mode = "仅建议，交付保留原图" if summary["mode"] == "suggest" else "审片后按选定比例另存"
    photos = []
    for i, p in enumerate(plan["photos"], 1):
        photos.append({"index": i, "url": Path(p["preview_path"]).resolve().as_uri(),
                       "background_note": framing.background_note(p),
                       **{k: p[k] for k in ("source_path", "uuid", "preview", "style_group", "framing", "frame_plan")}})
    data = dict(photos=photos, order=board["order"], shots=framing.SHOTS, ratios=summary["ratios"],
                revision=plan["review_revision"])
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False).replace("<", "\\u003c")
    script = Path(__file__).with_name("framing.js").read_text("utf-8")
    return f"""<section id="framing" class="wrap compose">
<div class="composer-top">
<h2>重新构图</h2><span>{mode}</span>
<button id="fc-save" disabled>导出手调方案</button>
</div>
<div class="fc-tools">
<button id="fc-prev" aria-label="上一张">‹</button>
<select id="fc-photo" aria-label="选择照片"></select>
<button id="fc-next" aria-label="下一张">›</button>
<label>画幅 <select id="fc-ratio"></select></label>
<label>网格 <select id="fc-grid"><option value="third">三分线</option><option value="gold">黄金分割</option>
<option value="cross">中心线</option><option value="diagonal">对角线</option><option value="off">关闭</option></select></label>
<label><input id="fc-protect" type="checkbox" checked>保护区</label>
<a id="fc-details" href="#photo-1">逐张审阅</a>
</div>
<div class="fc-stage">
<figure><canvas id="fc-frame" tabindex="0" aria-label="拖动画框，也可使用方向键微调"></canvas>
<figcaption>输入预览　拖动或按方向键移动画框</figcaption></figure>
<figure><canvas id="fc-result" aria-label="裁剪结果"></canvas>
<figcaption id="fc-size"></figcaption></figure>
</div>
<div id="fc-options" aria-label="备选构图"></div>
<div class="fc-controls">
<label>画框大小 <input id="fc-scale" type="range" min="10" max="100" step=".1"><output id="fc-zoom"></output></label>
<label>校平 <input id="fc-angle" type="range" min="-5" max="5" step=".05"><output id="fc-deg"></output></label>
<button id="fc-reset">撤销本次修改</button><button id="fc-keep">保留原图</button>
<label id="fc-share"><input id="fc-sync" type="checkbox">导入后同步同组同景别</label>
</div>
<div class="fc-reading">
<div><b id="fc-caption"></b><p id="fc-reason"></p><small id="fc-path"></small></div>
<div><strong id="fc-verdict" role="status"></strong><p id="fc-alert"></p>
<small>青色保护人物，紫色保护特色背景，琥珀色为谨慎裁切。尺寸为估算值，以全尺寸打样为准。</small></div>
</div>
<p class="fc-hint">修改仅保留在当前页面。导出 JSON 后交给 Codex 导入并重新审阅，原批次保持不变。</p>
<h3>整组景别编排</h3><p>{counts}{missing}</p>
<div id="fc-strip" aria-label="建议相册顺序"></div>
<small>按景别交替排列，仅建议相册顺序。原方案有 {len(summary["blocked"])} 项需调整，{len(summary["review"])} 项需重点复核，{len(summary["omitted"])} 项略过。</small>
<noscript>请启用 JavaScript 使用画框，或查看下方逐张构图建议。</noscript>
<script id="fc-data" type="application/json">{payload}</script>
<script>{script}</script>
</section>"""
