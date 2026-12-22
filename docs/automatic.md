# 从选片报告自动出片

需要多风格打样、整套质检、批注返修或客户交付时，见[人像工作台](studio.md)。实际导出步骤 `auto finish` 或 `auto export` 可加 `--audit`，返回 `inspection.page`、`inspection.mapping` 和复核张数。若返回 `inspection_error`，成片已交付，解决错误后用 `studio audit` 重建巡检页。

在 Lightroom Classic 中打开收录原片的目录，在 Codex 中说出报告位置、范围和交付要求。

> $portrait-batch-edit 从 D:\摄影\外景.选片 的最新报告自动出片，只修四星及以上，JPEG 质量 95，输出到 D:\交付\外景。确认每组创建一张代表照虚拟副本。

Codex 准备预览、逐张看图、编写方案并请求打样。Lightroom 弹窗中确认创建副本。看完实际样片后，可以回复「认可这版代表照，确认批量出片」。在 Lightroom 确认批量，接下来会自动完成显影、编码和逐张校验。无需打开 CSV，原片和既有成片保持不变。

## 导入时的选择

使用参考图或个人档案时，按[风格操作说明](style.md)在 `auto start` 增加 `--reference` 或 `--preferences`。用返回的 `style` 查看参考图并完成逐张匹配。手调过代表照需要同步时，先运行 `style sync`，继续使用它返回的新批次目录，重新打样和审片。

按[选片规则](culling-rating-design.md)在当前对话只读统计。只对未指定的内容使用对话选择工具，尽量合并在一次选择中。只看统计、只导出步骤或只要方案时，省略出片设置。

| 选择 | 可用选项 |
| --- | --- |
| 范围 | 有照片的各星级及张数、全部有星、指定多档、仅人工评分。未选范围先等待。 |
| 处理方式 | 自动出片并确认创建每组代表照虚拟副本、只生成方案和报告。选择自动出片时清楚说明审片后才会批量。 |
| 成片 | JPEG 92、JPEG 98、WebP 85、PNG 原尺寸无损、TIFF 8 位 LZW。也可输入 JPEG 或 WebP 的具体质量 1～100。 |
| 保存位置 | 默认使用工作目录下的 `final`。可在指令中另选父目录。 |

未指定时采用原尺寸 JPEG 92。质量值控制本地编码器，100 仍是有损编码。JPEG 使用 4:4:4，含透明区域的图片请用其他格式。原尺寸未加输出锐化的 PNG 直接复制已核验的渲染文件。TIFF 使用每通道 8 位和 LZW 无损压缩。PNG、TIFF 不接受数字质量。

### 输出用途

按用户交付要求选择，无需额外询问。下表参数可用于 `auto start`、`finish` 和 `export`。显影与 Photoshop 始终用原尺寸。输出仅对另存文件生效，先按比例缩小，再做用途对应的输出锐化，保留 ICC 配置。显式 `--quality` 优先。

| 用途 | 默认长边与锐化 | JPEG / WebP 默认质量 |
| --- | --- | --- |
| `--profile original` 原尺寸 | 原尺寸，不追加锐化 | 92 |
| `--profile social` 社交 | 至多 2048 像素，轻微锐化 | 90 |
| `--profile print` 打印 | 原尺寸，适量输出锐化。除 WebP 外标记 300 ppi | 97 |

可追加 `--long-edge 1600` 等像素上限，范围 256～30000。用途选项只按比例缩小，不自动裁切。指定 profile 会重置此前的长边限制，想沿用自定长边时一并传入。打印时如有物理尺寸与目标像素密度，按目标计算长边，像素不足时明确说明。纸张软打样需另行核对。交付清单分别记录 `input_size` 和实际 `size`。

### 镜头和背景复核

使用 0.8 或以上插件。逐张启用「移除色差」和「启用配置文件校正」，包括其他显影滑块为空的照片。对照页显示副本实际回读。检查 `lens_review` 中的每一项，报告未确认的配置文件或开关。核对 `lightroom_review` 中尚未执行的手工面板操作。仅换格式保留原执行版本。

对以景衬人的照片优先保留原构图。需要轻裁时在单张 `framing.background_protect` 标出重要背景，紫框完整保留，保留面积至少 90%。在实际显影渲染图上复核镜头校正后的边角和取景，不能仅凭预览坐标验收。

### 构图交付

按[构图与审片](../.agents/skills/portrait-batch-edit/references/framing.md)填写独立的 `framing`。默认只建议。要求裁剪的批次用 `deliver`，先核对报告和 `auto preview` 返回的 `framing.blocked`、`review`、`omitted`。取得授权后打样，按 UUID 打开 `framing_proofs` 的每个 `path`，在实际代表照对照页展示所有交付比例。执行本机精修时采用最新验收版样片。用户审片后再批量。

每个比例共享同一张已核验的完整渲染图。先校平、裁剪，再按用途缩小和锐化。成片文件名附带画幅，如 `_4x5.jpg`。清单的 `photo_count` 是原片数，`file_count` 是交付文件数，`photos[].framing` 记录每版实际像素框、角度、保留面积和缩放前尺寸。改比例或裁剪框要重新打样，旧版只换格式仍可使用原执行记录。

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

**自动出片默认采用[本机 Photoshop 自然轻修](photoshop.md)。** 精致人像、商业精修只在用户指定时使用。处理当前选区、已导入文件夹或已有工作目录时，按 Skill 获取清单、联系表和逐张方案后也能进入这一步。

默认路线按上述本机精修文档执行。预览只列候选，`preview` 和 `finish` 都加 `--photoshop`。每次显影后逐张看全尺寸，提交 `auto photoshop --assess`，核验按需生成的 PSD 和对照图。发现不自然时逐层减弱或回退。用户看过并认可实际代表照才能继续批量。完成全批次复核后执行 `auto export`，沿用已选交付规格。下方第 2、3 节的省略 `--photoshop` 命令仅用于用户指定纯 Lightroom、单独 Adobe 连接器或续做原来的纯显影批次。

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
& $pythonBin -X utf8 -m portrait_edit.cli auto export --job $job --run $run --profile social --long-edge 1600
& $pythonBin -X utf8 -m portrait_edit.cli auto export --job $job --run $run --profile print --format tiff
```

本机精修批次默认采用已核验的 Photoshop 结果。要单独另存 Lightroom 显影版用 `auto export --lightroom-only`。

如用户还要求 Adobe 连接器精修，按 [Adobe 执行说明](adobe-codex.md)单独授权、审片和完成队列。用 `adobe batch` 完成该路线的批量显影，待 Adobe 步骤就绪后再用 `auto export --include-adobe` 出片。每类操作的同组试修须已认可，所有标注的动作须已完成或明确登记跳过。使用各片最后通过核对的结果，未执行动作的照片保留 Lightroom 显影。此选项只读本地结果，不会授权或触发上传，也不会叠加本机精修结果。
