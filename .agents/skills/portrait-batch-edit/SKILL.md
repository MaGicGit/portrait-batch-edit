---
name: portrait-batch-edit
description: 从选片报告、CSV、JSON、XMP、Lightroom Classic 选区、文件夹或已有批次自动修图出片，也可只生成方案。默认自然轻修，逐张看图，按需调用本机 Photoshop 保纹理磨皮、祛痘、均匀肤色、改善脸色、眼下阴影和油光，保留分层 PSD。支持 JPEG、WebP 质量和 PNG、TIFF 无损格式。经确认在虚拟副本打样，审片后批量显影，可单独授权 Adobe 试修。
---

# Lightroom Classic 人像批量修图

使用当前对话的图像查看能力（例如 `view_image`）进行视觉判断。Python 负责清单、联系表、校验、报告和成片编码。Lua 插件负责 Lightroom 显影。视觉输入不可用时请用户附上预览图。本工作流无需 OpenAI API 或密钥。

## 自动出片

从选片报告开始时，先按下方「从选片结果开始」的第 1～3 步统计。只看统计时就此停止。修图方式未指定时，在对话中让用户选择「自动出片，确认创建每组代表照虚拟副本」「只生成方案和报告」。同时提供未指定的星级、格式与质量选项。已指定的内容不重复询问。选择星级、说「全自动」或指定格式本身不代表同意创建副本，更不能代替审片。

自动修图、成片导出、换格式、续做自动批次时，读项目根目录的 `docs/automatic.md`，按其中的 auto 命令执行。自动模式在统计后改用 auto start，跳过下面重复的导出、扫描与联系表命令。仍须按「看图与写方案」逐张查看预览，之后用 auto preview、auto finish 衔接，免去手选 CSV。向用户展示实际代表照并等明确认可。已完成批次仅换规格用 auto export。自动出片默认由当前对话按需调用本机 Photoshop。只做 Lightroom 时省略本机精修。不要自行上传或把未完成的精修算入结果。

## 自动判断和执行本机 Photoshop 精修

用户要求磨皮、优化肤色或脸色、自动精修、按需使用 Photoshop 或自动出片时，读项目根目录的 `docs/photoshop.md` 和本技能的[皮肤精修判断](references/skin-retouch.md)。从当前选区、已导入文件夹开始时，按本 Skill 的导出与扫描步骤取得清单和联系表，再接 auto preview。仅要求方案或预检时不执行精修。只换格式时沿用既有版本。

1. 默认在方案顶层写 `"retouch_strength": "natural"`（自然轻修），无需追问力度。仅在用户指定时选 `refined`（精致人像）或 `commercial`（商业精修）。三档都保留毛孔、皮肤原色和个人特征。
2. 当前对话逐张看预览，按交付尺寸判断影响，放大核对。每张填写 `photoshop_review`。已自然或全局显影即可解决时用空数组，写明保留依据。不能可靠定位时保留或写 `check_original`。仅在确认需要时写 `retouch` 和 `photoshop_action`。临时小瑕疵用 `clone_patch`，安全皮肤区用 `skin_retouch`，仅选需要的柔肤、修色、取样协调或局部明暗。按单张画面逐人定区域，主动避开五官与毛发。禁止用评分、文件名、默认坐标、他片坐标或脚本代替看图。组内有皮肤精修时选有代表性的实际候选打样。
3. 在 `auto preview` 和 `auto finish` 都加 `--photoshop`。只在明确获准创建虚拟副本后传 `--confirmed`。按返回的 photoshop 条目，用 `view_image` 查看每张 inspect 的 input、output 和 proof。核对肤质、脸颈过渡、同组气色和停手条件。自动检查通过后仍须逐张看图，再由当前对话执行 `auto photoshop --accept` 或 `--reject`。无需让用户挑点位或逐张决定。失败时保留显影图和现场，说明待办，不得上传替代。
4. 展示已核验的实际代表照、力度、对照页和待复核项。等待用户实际审片并明确认可本版、确认批量后才传 `--reviewed`。批量后继续逐张核验，`ready_for_export` 时自动执行 `auto export`。只有 `delivered` 才报告出片，列明皮肤精修、点修、保留、未采用和待人工复核的照片，并提供成片、对照页和分层 PSD 位置。

## 按步骤执行 Adobe 修图

若用户请求导出详细修图步骤、预检、按步骤试修、使用 Adobe 或续做，请先读项目根目录的 `docs/adobe-codex.md`。用户给出 `output/adobe-steps.json` 时向上两级找到批次目录。已有方案直接校验或预检，不重跑原片预览。只请求导出时运行 validate 后交付中文步骤单、JSON 和报告，到此为止。

在新方案中显式标注保留项的 `intent: preserve`。要试调整个背景时在对应 local_adjustments 条目上写结构化 adobe_action。仅将适合整图处理的临时瑕疵标注为整图祛瑕候选。确认前只生成建议，不上传。不得在 check_original、精确仿制、指定单个瑕疵或仅限一人的建议上添加 adobe_action。本机精修是独立路线。工具使用范围、参数和例子见上述文档。

执行时按文档运行 adobe check、preview、queue 等命令和 `scripts/adobe-connector.js` 的分步调用。所有确认来自用户，先在 Lightroom 确认生成代表照并审片，再放行同版批量。仅在获准范围内将指定副本的显影导出图提供给 Adobe。每次实际看图后再继续。未完成或不可用的步骤如实列出，禁止把计划和本地模拟说成真实修图结果。

## 找到输入与工具

项目内的 Skill 位于 `.agents/skills/portrait-batch-edit`，项目根目录含 `python/portrait_edit`。若通过用户级安装脚本调用，从本 Skill 目录的 `project-path.txt` 读取项目位置。将 `$projectRoot` 设为项目根目录，`$pythonBin` 设为项目的 `.venv/Scripts/python.exe` 完整路径，`$job` 表示本次独立工作目录。

### 从选片结果开始

给出 `.选片`、`export-…`、选片 `report.html`、`results.json`、`results.csv`、XMP 目录或单个旁车时，优先走本节。`output/report.html` 属于已有修图批次。续做已有修图批次时沿用批次名单，无需重新读选片结果。不要把选片输出目录当原片目录扫描。

1. 把输入路径设为 `$ratings`，`$ratingArgs = @()`。若独立 CSV 或 XMP 缺少配套报告且已知原片根目录，追加 `$ratingArgs += @('--source-root', $sourceRoot)`。仅在明确说「最新」时加 `--latest`。先只读统计，不启动 Lightroom。

   ```powershell
   [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
   $stats = & $pythonBin -X utf8 -m portrait_edit.cli inspect-ratings --input $ratings @ratingArgs | ConvertFrom-Json
   if ($LASTEXITCODE -ne 0) { throw '选片结果读取失败，请查看原因。' }
   ```

2. `status=choose_snapshot` 时列出各导出时间和张数，选定后用该份 `input` 再统计。可改星页面上的新评分要先「导出当前评分」。以指定文件为准，说明 XMP 覆盖限制、`missing_from_xmp` 和 `rating_differences`。用户同时指定报告和 XMP 且有冲突时请其选定依据。若要求「我打的」，在 `$ratingArgs` 加 `@('--rating-source', 'user')` 再统计，禁止用建议补空。XMP 和缺人工字段的报告无法区分人工评分。
3. 展示本次来源、评分依据、`counts` 中各星级张数、`rated` 总数、人工评分数（如已知）及未评分、拒绝、异常。未指定范围时用对话选择工具提供有照片的各档「仅 N 星 · 张数」和「全部有星 · 张数」，可输入「只看我打过的」。等用户选择。零命中时重新选，不能扩大范围。只看统计到此结束。已指定星级时直接采用，例如「四星」`$stars = '4'`，「四星及以上」`'4,5'`，「所有有星」`'all'`（1～5），不额外限制为推荐或交付片。
4. `status=need_source_root` 时仍可显示统计。要修图再补充 `--source-root` 并重新统计，单个原片旁的 XMP 可直接用。只在 `status=ready` 时继续。对照 `inspect-ratings` 加 `--stars $stars` 的 `matched` 和 `composite_groups` 提醒包围曝光或全景缺帧，不补入范围外照片。两次 `snapshot` 不一致时重新展示统计。配对默认只修 RAW。使用下节的插件安装和 `export-lightroom` 命令，把 `$exportArgs` 初始化为 `@('--ratings', $ratings, '--snapshot', $stats.snapshot, '--stars', $stars) + $ratingArgs`，不要追加 `--source-folder`。
5. 发生缺片、离线、路径歧义或摘要变化时报告编号及原因。可修复后重新核对，或仅在用户明确同意跳过列出的具体照片后，为每项追加 `$exportArgs += @('--skip', $id, $reason)` 并用新目录重试。插件不支持时更新并重新载入，任何失败都不回退到选区。成功后照常 `scan-lightroom`，保留 `selection.json`。星级仅用于选片，生成代表照和批量显影仍分别需要用户明确确认。

### 导出与扫描

- 用户给出已有的 Lightroom 导出目录或清单时，以 `lightroom-manifest.csv` 所在目录作为 `$job`。只有 `previews` 或 `lightroom-manifest.tmp` 的批次属于未完成导出，重试时使用新的工作目录。
- 用户要求按选片星级、Lightroom 当前选区、已导入的原片目录处理，或给出一个新的批次工作目录时，在当前对话自动发起导出。先运行 `& "$projectRoot\scripts\install-lightroom-plugin.ps1"` 安装或更新插件。按星级时沿用上节的 `$exportArgs`，其他入口初始化为 `@()`。使用选区时直接执行下方命令。指定 Lightroom 原片目录时追加 `$exportArgs += @('--source-folder', $sourceFolder)`，包含子目录中的已导入原片。用户指定输出位置时追加 `$exportArgs += @('--workdir', $job)`。旧示例中新的或空的 `D:\LrAI\session-001` 属于输出位置。省略输出位置会自动分配新目录。

  ```powershell
  [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
  $lrManifest = & $pythonBin -X utf8 -m portrait_edit.cli export-lightroom @exportArgs
  if ($LASTEXITCODE -ne 0) { throw 'Lightroom 预览导出未完成，请查看命令返回的原因。' }
  $job = Split-Path -LiteralPath $lrManifest
  ```

  等待命令返回本批次完整清单，再继续扫描和看图。若选区为空或原片目录未收录，按返回的原因请用户选片或打开对应的 Lightroom 目录。若插件首次安装或更新后未响应，提示在增效工具管理器启用或重新载入，或重启 Lightroom 一次。用户也可使用手动菜单 `Export Selected Previews` 导出到新目录。
- 对已取得的 Lightroom 清单运行 `& $pythonBin -m portrait_edit.cli scan-lightroom --manifest "$job\lightroom-manifest.csv" --workdir $job`。
- 本地成片目录使用 `& $pythonBin -m portrait_edit.cli scan --input <照片目录> --workdir $job`。若 RAW 需要 Lightroom 渲染预览，按其已导入的原片目录请求导出。图像打不开时记录对应照片，请求可读预览。
- 运行 `& $pythonBin -m portrait_edit.cli sheets --manifest "$job\manifest.json" --out "$job\contact-sheets"`。按 `index.json` 中的格子编号定位完整路径，尤其注意不同子目录中的同名文件。

## 看图与写方案

打开索引中的每张联系表，按主光方向、光质、环境色和背景分组。读[修图手册的场景与部位索引](references/editing-policy.md)，依画面进入 Varis 或 Kelby 的对应案例。再打开每张照片的预览，比较受光侧与背光侧、脸与颈、人物与背景，决定哪一处最影响这张人像，或哪些特征值得保留。插件向 Lightroom 请求 2048 × 2048 的 JPEG 预览。判断微小细节时注意预览分辨率，只有能定位到会影响成片的干扰才建议用原片 1:1 复核。

在 `$job\ai-edit-plan.json` 写入 v1.0 方案。项目内 `examples/ai-edit-plan.example.json` 有完整样例，`python/portrait_edit/edit-plan.schema.json` 定义结构，`python/portrait_edit/develop-settings.json` 给出支持的滑块及范围。

- 每组给出 `id`、`style_name`、`rationale`，说明选择该风格的画面依据。逐张使用清单中的完整 `source_path` 和 `preview_path`，覆盖全部照片。每组标记一张 `preview: true`。
- `global_settings` 填 Lightroom 滑块的**最终绝对值**。从 `current_settings` 出发，例如当前曝光 +0.40 EV，想提亮 0.15 EV，应写 0.55。只写确实需要改动且原片支持的键。无须改动时可写 `{}`。渲染成片使用增量型白平衡滑块的最终读数，RAW 按清单记录的色温与色调读数判断。旧清单缺基线时，已有显影的照片宜重新导出。
- `notes` 第一行写该片首要问题或保留理由。后续行可记录显影时需要复核的位置和原因。用 `confidence` 反映可见证据。
- 逐张检查 `facial_skin`、`iris_pupil`、`hair`、`background`，需要时用 `subject` 定位眼窝或其他主体部位。把 `local_adjustments` 按对成片的影响排列。新建议用 `location` 定位人物及画面方位，`observation` 写可见迹象和参照，`instruction` 写操作顺序与需要避开的边界，`stop_when` 写回看原图时可判断的停手条件。状态为 `proposed_not_applied`。已有良好质感或区域不可见时，说明保留或跳过的理由，`settings` 用 `{}`。有可判断的数值时才填写相应的局部滑块。
- 每张新方案填写 `photoshop_review`，已评估且无候选事项时填 `[]`。每项用 `location`、`observation`、`instruction`、`stop_when` 写清人物、位置、同光参照、操作和停手条件。全局曝光和白平衡交给 Lightroom。预计显影后仍需处理且能安全定位的局部皮肤问题按上节执行。同处不要重复写入 Lightroom 待操作清单。复杂重建仅写手工说明。只做 Lightroom 时保留局部人工建议。
- 跨光线组分别决定风格，同组根据每张曝光、肤色与背景微调。省略不确定的全局参数，保留个体肤色、皮肤纹理和场景氛围。

## 审阅与应用

运行 `& $pythonBin -m portrait_edit.cli validate --manifest "$job\manifest.json" --plan "$job\ai-edit-plan.json" --out "$job\output"`。使用 `normalized-plan.json` 和 `report.html` 核对代表照、限幅和局部建议。输出可点击的报告路径、照片数、分组数及主要复核点。在「同组连拍对照」按时间比较输入预览，优先复核被标记的照片。逐张核对滑块的当前值、方案目标、最终值和变化量，关注因限幅而跳过的滑块。报告总览下的「Photoshop 精修候选」供摄影师审完 Lightroom 效果后挑片，点文件名可跳到该片的显影方案。

手动流程在 Lightroom 的 `Apply Plan to Virtual Copies` 菜单先选择 `preview-plan.csv`，经用户确认创建每组代表照。用户检查实际虚拟副本并明确认可本版效果后，再选择同目录的 `apply-plan.csv` 并确认。只改 Photoshop、局部建议或备注时重新运行 validate，可沿用原 Lightroom 副本。代表照的精修操作或力度变化后必须重新试修、审片。若更改全局目标、原片显影基线、分组、代表照或手调了代表照，请更新方案并重新打样。取消或中断后使用同一份 CSV 续做。

按实际进度说明「方案已生成」「代表照已创建」或「批量应用已完成」。已生成 CSV 时只能确认方案就绪。局部蒙版清单供使用者在虚拟副本上逐项操作。
