# 参考图匹配、代表照同步和个人偏好

这三项可以单独使用。图片只在本机准备，视觉判断由当前 Codex 对话完成。以下命令在项目根目录执行，`$job` 指向已经有 `manifest.json` 的批次。若只管理文字偏好或查看档案，无需照片、Lightroom 或 Photoshop。

```powershell
$pythonBin = '.\.venv\Scripts\python.exe'
$job = "$HOME\PortraitBatchEdit\jobs\session-001"
& $pythonBin -X utf8 -m portrait_edit.cli style profiles
```

## 1. 固定本批输入

新任务先按用户本次要求决定使用哪些档案。本次明示要求优先，其次为选定参考图和与场景相符的已保存偏好。不叠用多个档案。未指定名称时只沿用存在的「默认」，要求忽略偏好时不读取档案。既无参考图也无偏好时按原流程执行，省略风格字段。

```powershell
$direction = & $pythonBin -X utf8 -m portrait_edit.cli style prepare --job $job --reference 'D:\参考\外景.jpg' --reference 'D:\参考\夜景.png' --preferences '秋日写真' | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请核对参考图或档案' }
$direction.references
$direction.memory
```

- 只用参考图时去掉 `--preferences`。只用档案时去掉所有 `--reference`。从选片报告自动开始时，将相同选项加到 `auto start`，用 `$direction = $start.style` 直接继续。这里的 `--preferences` 与设置输出用途的 `--profile social` 等选项相互独立。
- `--reference` 支持文件或目录。目录只取当前层的 JPEG、PNG、WebP 和 TIFF。多张按参数顺序、目录内按路径排序，分配 R1、R2 等编号，保留完整路径。只支持单帧、不含透明像素的图片。RAW 先由 Lightroom 导出可看图的版本。用户附图没有本地路径时，优先用当前会话提供的本地附件。无法取得文件时请用户提供本机路径，不能冒充已创建快照。
- `style\<input_key>.json` 绑定本批清单、参考图摘要及档案当时的内容。预览按 EXIF 方向校正，带 ICC 的转换至 sRGB，无 ICC 的按 sRGB 解释，最长边 1600 像素。参考图的原文件不变。快照可以在参考盘断开时继续使用。保留原批次和它的 `style` 目录。
- `tone` 是整张参考预览的亮度第 10、50、90 百分位与 HSV 饱和度中位数，取值为 0～255。背景面积和服装颜色都会影响这些数值。它们只用于辅助比较，不直接据此求曝光、白平衡或肤色。

## 2. 当前对话看图和写入方案

先用 `view_image` 打开每一个 `references.R*.preview_path`，逐张记录高光过渡、暗部黑位、反差、暖冷倾向、衣物与环境颜色、可见的肤色和质感。照片之间风格冲突时分别标明适用光线。再按项目技能打开联系表和每张目标预览。比较同光下的人物、背景和拍摄条件，明确哪些要保留。读不到图时停在该片并说明原因。文字偏好可用于决定保留雀斑、减轻柔肤等精修判断，不生成未支持的 Lightroom 蒙版。

在 `ai-edit-plan.json` 顶层增加 `style`。把示例中的占位内容换成本批真实 `$direction.input_key` 和观察。每张参考图都要有一条观察。只有偏好时 `observations` 写空对象。

```json
{
  "style": {
    "input_key": "<本批返回的64位摘要>",
    "observations": {
      "R1": "阴天草地的绿色较淡，脸部仍有暖意，白衬衫的层次清楚。",
      "R2": "路灯下保留琥珀色亮面和冷暗部，只适合夜景组。"
    }
  }
}
```

在每张照片的原有字段外加上 `style_match`。下例用已有的基础校正和参考图匹配，其他身份、分组和精修字段按原流程填写。

```json
{
  "global_settings": {"Exposure2012": 0.2, "Highlights2012": -10},
  "style_match": {
    "references": ["R1"],
    "reason": "同为阴天，衬衫更亮，收一点高光。背景绿叶较浓，保留当前脸部曝光。",
    "delta": {"Highlights2012": -8, "SaturationAdjustmentGreen": -5, "Exposure2012": 0},
    "memory_weight": 0.5
  }
}
```

- `global_settings` 是逐张基础校正的绝对值。不要在这里预先叠加之后的增量。显式 `delta` 在基础校正或清单中该滑块的原读数上加一次。例中最终高光为 -18，曝光仍为 +0.20 EV。局部精修、肤色保护与人脸形体不进入此表。
- `references` 只列该片采用的编号，没有适用的参考时填空数组并在 `reason` 说明。只靠文字偏好调整时，逐张写明具体取舍。若本片全部保留，填 `delta: {}` 和 `memory_weight: 0`。
- `memory_weight` 为 0～1。没有档案时必须为 0。有档案时只在同类光线和适用场景下采用，先从较小比例试起。单个滑块有明确看图决定时 `delta` 优先，填 0 可排除该项偏好。其他滑块按档案中位变化量限幅后乘以权重。缺少可比读数或白平衡类型不符时跳过并列入报告。
- 运行普通 `validate` 或 `auto preview`。核对报告的「风格依据」「风格匹配」与实际滑块目标。不要把 `normalized-plan.json` 当成输入再次叠加。确认打样后对照实际显影图与所选参考图，检查肤色、层次与自然质感。全尺寸复核与用户审片规则照常执行。

## 3. 在 Lightroom 手调代表照后同步

用插件 0.6 或更高版本。只调整本版打样的代表照虚拟副本，保留原片。自动打样时核对原执行编号。手动通过插件菜单打样时省略 `--run`。下面的示例只取 A 组中两个滑块的变化。

```powershell
.\scripts\install-lightroom-plugin.ps1
$sync = & $pythonBin -X utf8 -m portrait_edit.cli style sync --job $job --run run-001 --group A --slider Exposure2012 --slider SaturationAdjustmentOrange --strength 0.5 | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请核对原片、代表照和执行编号' }
$sync.samples
$sync.warnings
```

省略 `--group` 或 `--slider` 时分别考虑所有组或全部支持的全局滑块。两者都可重复。插件只读定位本版代表照并导出实际 PNG，不修改目录选区。对 0.6 版创建的副本，按实际打样时回读的值比较，包含原方案未写的滑块。旧版缺少实际读数时按原有目标和继承值估算，并忽略 Lightroom 的正常舍入误差。裁切、蒙版、相机配置文件等不推广，仍需手工复核。

**同步构图**时使用 `style sync --framing`，只读导出手调样片，省略 `--slider` 时不附带滑块变化。返回 `needs_framing_observation` 后，核对各组真实画面并填写 `hand_target`。若调整来自 HTML 报告的 JSON，直接用 `frame import`。参考图只借构图、代表照构图数值记忆及这两类同步操作，见[构图手册](../.agents/skills/portrait-batch-edit/references/framing.md)。

代表照采用限幅后的手调目标。其余照片从各自上一版的最终值出发，同组变化量上限取 `develop-settings.json` 的 `review_delta`，未指定时取滑块许可区间的四分之一。再乘以 `--strength`，默认 1，0 表示只改代表照。若同组校正为 +0.20 EV，某片原目标为 -0.10 EV，力度 0.5，则该片新目标为 0 EV。RAW 绝对色温与 JPEG 增量色温不混用。超过限制的变化和跳过的项目列在报告中。

- 返回 `no_supported_changes` 时，说明没有可用的新目标。检查筛选范围和不支持的调整，不生成空方案。
- 返回 `needs_visual_review` 时，打开各组 `samples` 中的 `before_path`（如有）和 `render_path`。报告的「手调前后对照」可查看原版打样及手调后的照片。对照同组照片检查手调是否仅适合这一帧。需要个别修订时修改新方案里对应的 `global_settings`，使 `manual_sync.changes` 中的目标与实际决定一致。同步过的键在 `style_match.delta` 中保持 0，避免重复添加。重跑校验。
- 继续使用 `$job = $sync.job`。新目录位于原目录的 `style\sync-001` 等位置，沿用原始文件路径和导出选项，保留旧方案、原始手调副本和旧执行记录。同步本身没有创建新虚拟副本。获得创建授权后重新打样。用户检查并明确认可新版本以后才允许批量。不可沿用原确认或假设新旧编号不同。

## 4. 本机偏好管理

只在用户明确同意保存、修改或移除具体偏好时传入 `--confirmed`。以下是独立操作举例。浏览无需确认。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli style remember --profile '默认' --note '保留雀斑，不提亮眼白' --confirmed
& $pythonBin -X utf8 -m portrait_edit.cli style remember --profile '秋日写真' --job $job --group A --slider SaturationAdjustmentOrange --confirmed
& $pythonBin -X utf8 -m portrait_edit.cli style profiles --profile '默认'
& $pythonBin -X utf8 -m portrait_edit.cli style remember --profile '默认' --replace $id --note '保留雀斑和自然笑纹' --confirmed
& $pythonBin -X utf8 -m portrait_edit.cli style forget --profile '默认' --entry $id --confirmed
& $pythonBin -X utf8 -m portrait_edit.cli style forget --profile '秋日写真' --reset --confirmed
```

`$id` 为当前档案 `entries` 中的完整键。修改记录后重新查询新编号。只改文字保留原有数值。按组记忆时，用已认可的本版代表照，通常只选可跨批次复用的颜色或质感变化。用同步批次记手调增量，用参考图批次记当前对话明确选定的风格增量。跳过限幅项目、普通场景校正和从档案借用的数值。重复保存同一条记录只计一次。

档案位于 `%USERPROFILE%\PortraitBatchEdit\preferences.json`。记录包含用户指定文字、变化量、来源类型及样本摘要，不保存照片或自动写入原片路径。每个滑块单独汇总中位数和样本数。重置只影响后续使用，已有批次的快照和历史报告仍保留原有依据。
