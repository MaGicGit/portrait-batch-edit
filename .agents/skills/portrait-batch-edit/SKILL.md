---
name: portrait-batch-edit
description: 从提示词自动导出 Lightroom Classic 当前选区或已导入文件夹的人像预览，在当前 Codex 对话逐张看图，导出 Lightroom 和 Photoshop 修图步骤，确认后通过虚拟副本和 Adobe 连接器分组试修、审片及续做。
---

# Lightroom Classic 人像批量修图

使用当前对话的图像查看能力（例如 `view_image`）进行视觉判断。Python 负责清单、联系表、校验和报告；Lua 插件负责 Lightroom 显影。视觉输入不可用时请用户附上预览图。本工作流无需 OpenAI API 或密钥。

## 按步骤执行 Adobe 修图

若用户请求导出详细修图步骤、预检、按步骤试修、使用 Adobe 或续做，请先读项目根目录的 `docs/adobe-codex.md`。用户给出 `output/adobe-steps.json` 时向上两级找到批次目录。已有方案直接校验或预检，不重跑原片预览。只请求导出时运行 validate 后交付中文步骤单、JSON 和报告，到此为止。

在新方案中显式标注保留项的 `intent: preserve`。要试调整个背景时在对应 local_adjustments 条目上写结构化 adobe_action。仅将适合整图处理的临时瑕疵标注为整图祛瑕候选。确认前只生成建议，不上传。不得在 check_original、精确仿制、指定单个瑕疵或仅限一人的建议上添加自动动作。工具使用范围、参数和例子见上述文档。

执行时按文档运行 adobe check、preview、queue 等命令和 `scripts/adobe-connector.js` 的分步调用。所有确认来自用户，先在 Lightroom 确认生成代表照并审片，再放行同版批量。仅在获准范围内将指定副本的显影导出图提供给 Adobe。每次实际看图后再继续。未完成或不可用的步骤如实列出，禁止把计划和本地模拟说成真实修图结果。

## 找到输入与工具

项目内的 Skill 位于 `.agents/skills/portrait-batch-edit`，项目根目录含 `python/portrait_edit`。若通过用户级安装脚本调用，从本 Skill 目录的 `project-path.txt` 读取项目位置。将 `$projectRoot` 设为项目根目录，`$pythonBin` 设为项目的 `.venv/Scripts/python.exe` 完整路径，`$job` 表示本次独立工作目录。

- 用户给出已有的 Lightroom 导出目录或清单时，以 `lightroom-manifest.csv` 所在目录作为 `$job`。只有 `previews` 或 `lightroom-manifest.tmp` 的批次属于未完成导出，重试时使用新的工作目录。
- 用户要求处理 Lightroom 当前选区、已导入的原片目录，或给出一个新的批次工作目录时，在当前对话自动发起导出。先运行 `& "$projectRoot\scripts\install-lightroom-plugin.ps1"` 安装或更新插件。把 `$exportArgs` 初始化为 `@()`。使用选区时直接执行下方命令。指定 Lightroom 原片目录时追加 `$exportArgs += @('--source-folder', $sourceFolder)`，包含子目录中的已导入原片。用户指定输出位置时追加 `$exportArgs += @('--workdir', $job)`。旧示例中新的或空的 `D:\LrAI\session-001` 属于输出位置。省略输出位置会自动分配新目录。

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
- 每张新方案填写 `photoshop_review`，已评估且无候选事项时填 `[]`。以用户指定的交付尺寸或整图判断干扰，候选可来自任意照片。明确需要仿制、修补或重建纹理时，`decision` 填 `retouch`。可见干扰但需核实原片时填 `check_original`，写明在哪种情况下值得动手。每项用 `location`、`observation`、`instruction`、`stop_when` 写清位置、可见依据、操作和停手条件。曝光、肤色和局部明暗调整沿用 Lightroom 方案。
- 跨光线组分别决定风格，同组根据每张曝光、肤色与背景微调。省略不确定的全局参数，保留个体肤色、皮肤纹理和场景氛围。

## 审阅与应用

运行 `& $pythonBin -m portrait_edit.cli validate --manifest "$job\manifest.json" --plan "$job\ai-edit-plan.json" --out "$job\output"`。使用 `normalized-plan.json` 和 `report.html` 核对代表照、限幅和局部建议。输出可点击的报告路径、照片数、分组数及主要复核点。在「同组连拍对照」按时间比较输入预览，优先复核被标记的照片。逐张核对滑块的当前值、方案目标、最终值和变化量，关注因限幅而跳过的滑块。报告总览下的「Photoshop 精修候选」供摄影师审完 Lightroom 效果后挑片，点文件名可跳到该片的显影方案。

在 Lightroom 的 `Apply Plan to Virtual Copies` 菜单先选择 `preview-plan.csv`，经用户确认创建每组代表照。用户检查实际虚拟副本并明确认可本版效果后，再选择同目录的 `apply-plan.csv` 并确认。只改 Photoshop、局部建议或备注时重新运行 validate 更新审阅版本，可沿用已确认的代表照。若更改全局目标、原片显影基线、分组、代表照或手调了代表照，请更新方案并重新打样。取消或中断后使用同一份 CSV 续做。

按实际进度说明「方案已生成」「代表照已创建」或「批量应用已完成」。已生成 CSV 时只能确认方案就绪。局部蒙版清单供使用者在虚拟副本上逐项操作。
