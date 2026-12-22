# 从选片报告自动出片

在 Lightroom Classic 中打开收录原片的目录，在 Codex 中说出报告位置、范围和交付要求。

> $portrait-batch-edit 从 D:\摄影\外景.选片 的最新报告自动出片，只修四星及以上，JPEG 质量 95，输出到 D:\交付\外景。确认每组创建一张代表照虚拟副本。

Codex 准备预览、逐张看图、编写方案并请求打样。Lightroom 弹窗中确认创建副本。看完实际样片后，可以回复「认可这版代表照，确认批量出片」。在 Lightroom 确认批量，接下来会自动完成显影、编码和逐张校验。无需打开 CSV，原片和既有成片保持不变。

## 导入时的选择

按[选片规则](culling-rating-design.md)在当前对话只读统计。只对未指定的内容使用对话选择工具，尽量合并在一次选择中。只看统计、只导出步骤或只要方案时，省略出片设置。

| 选择 | 可用选项 |
| --- | --- |
| 范围 | 有照片的各星级及张数、全部有星、指定多档、仅人工评分。未选范围先等待。 |
| 处理方式 | 自动出片并确认创建每组代表照虚拟副本、只生成方案和报告。选择自动出片时清楚说明审片后才会批量。 |
| 成片 | JPEG 92、JPEG 98、WebP 85、PNG 原尺寸无损、TIFF 8 位 LZW。也可输入 JPEG 或 WebP 的具体质量 1～100。 |
| 保存位置 | 默认使用工作目录下的 `final`。可在指令中另选父目录。 |

命令不指定格式时默认 JPEG，有损格式省略质量时默认 92。质量值控制本地编码器，100 仍是有损编码。JPEG 使用 4:4:4，含透明区域的图片请用其他格式。PNG 直接复制已核验的渲染文件。TIFF 使用每通道 8 位和 LZW 无损压缩。PNG、TIFF 不接受数字质量。

## 当前 Codex 对话的执行顺序

### 1. 固定名单并准备看图

项目 Skill 中的 `$projectRoot`、`$pythonBin`、`$ratings`、`$ratingArgs`、`$stats` 和 `$stars` 沿用本次统计与用户选择。多份报告、缺少原片目录、评分冲突先按原规则处理。仅 `ready` 且范围明确时继续。用 `inspect-ratings --stars` 核对同一快照、命中数与合成组缺帧情况。只有明确同意跳过具体照片后才加 `--skip 编号 原因`。

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
& "$projectRoot\scripts\install-lightroom-plugin.ps1"
$choice = @('--format', 'jpeg', '--quality', '95', '--destination', 'D:\交付\外景')
$start = & $pythonBin -X utf8 -m portrait_edit.cli auto start --input $ratings --snapshot $stats.snapshot --stars $stars @ratingArgs @choice | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $start.status -ne 'needs_visual_plan') { throw '请核对选片结果和导出状态' }
$job = $start.job
```

按实际选择替换 `$choice`。例如 PNG 用 `@('--format','png')`，指定工作目录再加 `--workdir`。命令已完成预览导出、扫描、联系表和索引。直接调用 `auto start --input 路径` 时，缺少星级只会返回统计和 `choose_stars` 或待解决的来源问题，不启动 Lightroom。指定星级并省略快照时，命令自行统计并核对当前快照。对话里已展示过统计就传入当时的 `--snapshot`。

按 Skill 的「看图与写方案」打开 `$start.index` 中的每张联系表和每张预览，逐张检查，写入 `$start.plan`。仅当前 Codex 对话负责图像判断。无可读预览时报告原因，禁止用默认参数假装已看图。

**自动出片默认采用[本机 Photoshop 自然轻修](photoshop.md)。** 根据每张画面决定是否需要点修、保纹理磨皮、局部肤色或脸色优化。精致人像、商业精修只在用户指定时使用。 接下来按该文档完成逐张评估、打样、对照、审片和出片。处理当前选区、已导入文件夹或已有工作目录时，按 Skill 获取清单、联系表和逐张方案后也能进入这一步。用户只要 Lightroom、只要 Adobe 连接器或续做原来的纯显影批次时，使用下方不带 `--photoshop` 的命令。

### 2. 生成代表照并停下审片

若用户尚未明确同意为所选范围创建代表照，先运行不带 `--confirmed` 的命令。返回 `awaiting_preview_confirmation` 时展示 `plan_report`、照片数、分组数和复核点，请用户确认。已明确同意时直接执行下列命令。两个确认标志都只能传达用户的实际决定。禁止从文本文件、配置或上次任务中推定确认。

```powershell
$preview = & $pythonBin -X utf8 -m portrait_edit.cli auto preview --job $job --confirmed | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $preview.status -ne 'awaiting_review') { throw '代表照未就绪' }
$run = $preview.run
```

提醒用户在 Lightroom 确认弹窗。按 `runs\<执行编号>\preview.json` 的 `render_path` 查看实际代表照，向用户展示样片和 `$preview.comparison` 对照链接，说明本次格式、质量和总张数。**等待用户看过并明确认可本版代表照，确认批量出片。** 即使每组都只有一张，也需要审片。需要修改显影时更新方案，重新打样后用新编号审片。

### 3. 认可后批量显影并自动交付

```powershell
$final = & $pythonBin -X utf8 -m portrait_edit.cli auto finish --job $job --run $run --reviewed | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $final.status -ne 'delivered') { throw '批量出片未完成' }
$final
```

使用本次已审的 `run` 编号。在 Lightroom 确认批量后，自动处理其余照片，并把代表照计入成片一次。插件请求[全尺寸 PNG 显影导出](https://helpx.adobe.com/lightroom-classic/desktop/export-photos/exporting-photos-basic-workflow.html)。Python 核对显影版本、原片完整路径、虚拟副本 UUID、文件摘要和尺寸，按选定规格另存，再逐张解码检查。所有照片通过检查才发布 `photos` 目录。

向用户返回 `directory` 的可点击路径、`photo_count`、格式、质量、`manifest` 和未完成的局部或手工项目。`export-001\photos` 只含成片，文件名带序号以区分同名照片。旁边的 `delivery.json` 记录每张照片的原片路径、副本身份、风格组、处理来源、像素尺寸、文件名和校验值，供本机核对。对外只需分享 `photos`。

## 续做和另存

- 重新打开自动批次时读 `auto.json` 及原有清单，无需重新选片。已生成代表照时使用对应 `runs\run-…\comparison.html`，切勿凭编号大小自行选择用户审过的版本。
- 批量中断且没有 `batch.json` 时，排查后按同一已审版本和用户确认续做。已有 `batch.json` 而编码中断时直接用 `auto export`。保留 `photos.partial` 和所有中间结果。每次另存使用新的编号目录。
- 批量显影完成后，换格式或质量只需本地另存。`finish` 和 `export` 都可临时覆盖 `--format`、`--quality` 和 `--destination`。更换格式会重置质量选项，省略参数沿用导入时的设置。旧版 `adobe batch` 完整批次也能另存。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto export --job $job --run $run --format png
& $pythonBin -X utf8 -m portrait_edit.cli auto export --job $job --run $run --format webp --quality 88
```

本机精修批次默认采用已核验的 Photoshop 结果。要单独另存 Lightroom 显影版用 `auto export --lightroom-only`。

如用户还要求 Adobe 连接器精修，按 [Adobe 执行说明](adobe-codex.md)单独授权、审片和完成队列。用 `adobe batch` 完成该路线的批量显影，待 Adobe 步骤就绪后再用 `auto export --include-adobe` 出片。每类操作的同组试修须已认可，所有标注的动作须已完成或明确登记跳过。使用各片最后通过核对的结果，未执行动作的照片保留 Lightroom 显影。此选项只读本地结果，不会授权或触发上传，也不会叠加本机精修结果。
