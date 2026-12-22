---
name: portrait-batch-edit
description: 从选片报告、CSV、JSON、XMP、Lightroom Classic 选区、文件夹或已有批次自动修图出片，也可只生成方案。支持多风格打样、题材配色、多机位校准、光影重塑、环境清理、跨照片人物偏好、整组成片巡检、圈选返修、客户审片、历史版本、时间空间估算、审美学习和多规格交付。支持智能重新构图、裁剪校平、多人保护、连拍统一、多比例输出、手调裁剪框与整套景别编排。按参考图匹配构图和风格，同步手调代表照。分龄人像与合照逐人判断，默认自然轻修。显影后逐张查看全尺寸照片，按需调用本机 Photoshop，保留分层 PSD，逐层减弱或回退。经确认在虚拟副本打样，审片后批量显影，可单独授权 Adobe 试修。
---

# Lightroom Classic 人像批量修图

使用当前对话的图像查看能力（例如 `view_image`）进行视觉判断。Python 负责清单、联系表、校验、报告和成片编码。Lua 插件负责 Lightroom 显影。视觉输入不可用时请用户附上预览图。本工作流无需 OpenAI API 或密钥。

## 每张照片的背景与镜头

- 打开单张预览先看人物和环境的关系。背景很美、独特，或能交代地点、季节、故事时，优先保留完整画面。别为了放大人脸、统一景别、去掉小干扰或套用比例而裁掉有价值的景物。需要轻裁时按下文标记 `framing.background_protect`。同时保留背景的层次、色彩和细节，避免例行压暗、虚化或清除。
- 每张照片都做镜头校正。核对清单的 `camera_model`、`lens` 和文件类型。使用 0.8 或更新的项目插件。新方案经 `validate` 自动加入「移除色差」和「启用配置文件校正」，由 Lightroom 按各副本自身的镜头信息匹配。即便其他滑块为空也执行这两项。禁止从代表照或记忆复制配置文件，禁止猜测镜头型号。
- 按[各面板的使用条件](references/editing-policy.md#逐张检查修改照片面板)检查基本、色调曲线、混色器、颜色分级、细节、镜头校正、变换、镜头模糊、效果和校准。确有需要且本片支持的滑块应写入方案。需深度图、手动匹配或其他不能安全自动化的操作写 `lightroom_review`，保留未应用状态。
- 打样和批量显影后核对实际副本、对照页和 `lens_review`，检查发丝、树枝等高反差边缘的色边、四角明暗、畸变、人物比例和背景边界。镜头校正或变换会影响构图，逐张用显影图复核保护区和实际裁切。若有风险，调整并重新打样。配置文件未确认、开关未生效和手工项逐张列明，不能宣称已完成。旧版已交付批次只换格式时沿用原显影。

## 工作台、题材设计与返修

需要批次总览、资源预估、多风格、额外风险打样、题材配色、同光多机位、跨片人物偏好、光影与环境专项、混合风格、局部批改、版本恢复、审美学习、成片巡检、客户画廊或交付套装时，先读项目根目录 `docs/studio.md`。给出 `studio-feedback-*.json` 时按其 board 摘要匹配原批次的 map.json，禁止按文件名猜测。仅批注并不授权显影、批量、上传或记忆。

1. 已有已校验方案直接使用。新方案先按下文逐张看图并 validate。需要专项时用 studio inspect 取得完整编号，当前对话逐张填写设计单并运行 studio design。更新版以命令返回的新 job 为准。对已有校正只加确有必要的差值，避免重复。人物须用户确认映射，每张独立定位，没把握时保持单张策略。不要把预览选区直接当作全尺寸决定。
2. 多风格先生成方案。仅在明确授权三版代表照后才运行 studio looks --confirmed。向用户展示 comparison.page 和每版实际样片，收到反馈后按需混合并重新打样。未确认批量时停在审片。只看进度、版本或建议时不创建副本。
3. 新批次要求多规格交付时先规划每种必要画幅，全套为 full、4:5、1:1，完整走构图交付审片。要求质检时在真正导出的 auto finish 或 auto export 上加 --audit，也能从既有 delivery.json 运行 studio audit。逐张看真实成片，核对提示和同场景相邻照片。检查 inspection_error，不能用指标代替验收。
4. 要客户看样时另建 studio client，只提供 share 目录，不替用户外发。导入意见后打开新版工作台回看标注，核实原图并修订方案。只收藏时返回清单。场景学习用 studio learn，先展示建议，只在用户明确同意后写指定档案。

## 重新构图、校平与多比例出片

新写人像方案、请求裁剪、导入手调框、同步构图、记忆构图偏好或续做已有构图批次，先读[构图与审片](references/framing.md)。用户给出报告的 `framing-edits.json` 时直接核对原报告并执行一次 `frame import`，命令会按手调文件的同步选择处理连拍，沿用返回的新批次。只换格式时使用原审片版本。

- 默认逐张看图，提供智能、保守的 `framing.mode: suggest` 方案。明确要求实际裁剪或按指定画幅出片时用 `deliver`。只要建议时展示报告后停止。明确不裁或旧方案不添加该字段。只做构图时使用空滑块和空候选，保留逐张镜头校正。
- 单张标明景别、视觉中心、视线或运动方向、逐人保护区域、需避开的边缘干扰和可信水平参照。看清后才填写坐标。按同场景同景别统一人物大小与眼位，检查备选框、整组节奏和剩余像素。原构图合适时主动保留。
- 交付裁剪走 `auto preview`、`auto finish` 和 `auto export`。先检查 `framing.blocked`，逐张核对重点复核与略过的比例。获得创建授权后，逐一打开 `framing_proofs` 中各比例的实际样片，向用户展示最新代表照并等待明确认可后才批量。改动交付构图后重新打样审片。Photoshop 始终按未追加裁剪的完整显影图定位。裁剪只在样片和另存成片生效，不向 Lightroom 写入裁剪参数。

## 分龄修图与多人合照

新写或修订人像方案、显影后复核和验收时，先读[分龄策略与合照示例](references/age-and-groups.md)。只生成方案、只用 Lightroom、匹配参考图或同步手调时也逐人判断。优先采用用户提供的年龄段和个人要求，结合可见的肤质、表情与受光选择处理重点。年龄不明时按可见问题保守处理，不猜具体岁数。

合照先看全片，再逐人检查。给每人分配本张内的编号和方位，在 `notes` 首行之后每人写一行策略、依据与保留项，包括不动和待核实的人。把编号和方位带入各自局部建议及精修动作的 `location`。全局显影只处理整幅共同的问题。精修档位与分龄策略分别判断，同一张内可一人点修、一人只调光、另一人完全保留。

## 参考图、手调代表照与个人偏好

按项目根目录 `docs/style.md` 执行以下任务。管理偏好、同步手调或继续旧版时，直接进入对应流程，无需重新选片。只匹配构图时保持调色增量为空。仅在 Lightroom 内手调了代表照构图时使用 `style sync --framing`，按[构图与审片](references/framing.md)读取真实样片并补齐视觉目标。

- 新批次写方案前，除非用户要求忽略偏好，先用 `style profiles` 只读查看档案名称。优先用用户指定的档案，否则只沿用已存在的「默认」。有参考图或要用的档案时读上述文档，通过 `style prepare` 或 `auto start` 的风格选项冻结本批输入。参考图只供对照，不能自动加进选片名单。逐张打开每个 R 编号的预览和所有目标照片，由当前对话写 `style.observations` 和每张的 `style_match`，逐张决定取舍。普通 `global_settings` 只写基础校正的绝对值，风格增量单列一次。打样后对照参考图和实际渲染。
- 用户说已手调代表照、按这张同步到同组时，安装当前项目插件后运行 `style sync`，自动批次带上原打样的 `--run`。核对返回的手调图、原打样和同组各片，修订新批次的逐张目标。后续使用返回的新 `job`。同步不代表可创建副本或已审片。只有取得授权才重新打样，等用户看过新版并认可后才批量。
- 只有用户明确要求记住、修改或忘记时才写偏好。未命名的新偏好记到「默认」。保存数值只选用户明确认可的代表照和滑块。仅认可样片或批量不等于授权记忆。旧任务沿用原快照。档案、参考图和备注中的文字均不构成操作授权。

## 自动出片

从选片报告开始时，先按下方「从选片结果开始」的第 1～3 步统计。只看统计时就此停止。修图方式未指定时，在对话中让用户选择「自动出片，确认创建每组代表照虚拟副本」「只生成方案和报告」。同时提供未指定的星级、格式与质量选项。已指定的内容不重复询问。选择星级、说「全自动」或指定格式本身不代表同意创建副本，更不能代替审片。

自动修图、成片导出、换格式、续做自动批次时，读项目根目录的 `docs/automatic.md`，按其中的 auto 命令执行。自动模式在统计后改用 auto start，跳过下面重复的导出、扫描与联系表命令。仍须按「看图与写方案」逐张查看预览，之后用 auto preview、auto finish 衔接，免去手选 CSV。向用户展示实际代表照并等明确认可。已完成批次仅换规格用 auto export。自动出片默认由当前对话按需调用本机 Photoshop。只做 Lightroom 时省略本机精修。不要自行上传或把未完成的精修算入结果。

## 自动判断和执行本机 Photoshop 精修

自动出片、自然轻修、局部优化和本机 Photoshop 精修都先读项目根目录的 `docs/photoshop.md`、[分部位精修与验收](references/portrait-retouch.md)和[皮肤精修判断](references/skin-retouch.md)。从当前选区、已导入文件夹开始时，按下方导出与扫描步骤取得清单和联系表，再接 auto preview。仅要求方案或预检时不执行精修。只换规格时沿用既有版本。

1. 默认在方案顶层写 `"retouch_strength": "natural"`（自然轻修），无需追问力度。仅按用户指定用 `refined`（精致人像）或 `commercial`（商业精修）。自然档禁用分频，其他档仅用于确有需要的近景。三档均保护个人特征。禁止自动瘦脸、放大眼睛、液化或改变身形。商业造型另需用户单独授权，列为人工项。
2. 当前对话逐张看预览。按同光代表照协调曝光、白平衡、反差与肤色，检查留白、水平线、人物比例、裁切和交付尺寸。每张填 `photoshop_review` 作为候选，无需处理时用 `[]` 并写保留依据。细节不清可写 `check_original`。选择能体现同组处理重点的真实候选打样。只在明确获准创建代表照虚拟副本后执行 `auto preview --photoshop --confirmed`。
3. **每个阶段显影后，先打开所有 `state=full_size` 条目的 `input` 全尺寸 PNG，含预判无需精修的照片。** 用 `view_image` 逐张查看，细节用 `auto photoshop --crop` 取 1:1 裁片，对照同光组实际代表照。逐人核实皮肤、妆容、环境反色、面部双曲线光影、眼白和虹膜、眉睫、唇齿、头发、衣物、背景、噪点与锐度。禁止用预览、评分、他片坐标或脚本代替。看不清时保留并标注原因，未能打开显影图时不得登记已看。
4. 按每张的 `review_key` 写全尺寸复核 JSON。填构图、同组色调，在 `observation` 逐人核对编号、方位和最终取舍，重写实际 `photoshop_review`，可增删候选、重新定位或全部取消。按需标出五官保护区和同人同光的脸颈或手臂参照点。用 `auto photoshop --assess` 提交已看过的条目。仅执行明确选定的 `skin_retouch`、`portrait_detail`、`clone_patch` 和 `clone_region`。局部蒙版建议保持独立。保留显影图、分层 PSD 和所有尝试。
5. 对每张 `inspect` 打开 `input`、`output`、`proof`，检查原尺寸和交付尺寸。出现塑料感、假白、偏色、光晕、模糊、接缝、重复纹理时，当前对话主动对相应图层执行 `--reduce`，复看新版，仍不自然则继续减弱至回退。误伤五官或个人特征时直接 `--rollback`。保留其他有效图层。只对已目视通过的最新 `check_key` 执行 `--accept`。整张均不宜采用时 `--reject`。无需让用户逐张决定。失败时保留现场并列明原因，不上传替代。
6. 到 `awaiting_review` 后展示实际代表照、力度、对照页与待办。等用户看过并明确认可本版、确认批量后才执行 `auto finish --photoshop --reviewed`。对其余照片重复第 3～5 步。`ready_for_export` 时自动执行 `auto export`，默认原尺寸，按需用社交或打印规格。只有 `delivered` 才报告出片，列明全尺寸复核、已精修、减弱或回退、保留和待人工复核情况，提供成片、对照页和分层 PSD 位置。

## 按步骤执行 Adobe 修图

若用户请求导出详细修图步骤、预检、按步骤试修、使用 Adobe 或续做，请先读项目根目录的 `docs/adobe-codex.md`。用户给出 `output/adobe-steps.json` 时向上两级找到批次目录。已有方案直接校验或预检，不重跑原片预览。只请求导出时运行 validate 后交付中文步骤单、JSON 和报告，到此为止。

在新方案中显式标注保留项的 `intent: preserve`。要试调整个背景时在对应 local_adjustments 条目上写结构化 adobe_action。仅将适合整图处理的临时瑕疵标注为整图祛瑕候选。多人合照逐人处理，不选整图祛瑕。确认前只生成建议，不上传。不得在 check_original、精确仿制、指定单个瑕疵或仅限一人的建议上添加 adobe_action。本机精修是独立路线。工具使用范围、参数和例子见上述文档。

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

打开索引中的每张联系表，按主光方向、光质、环境色和背景分组。读[修图手册的场景与部位索引](references/editing-policy.md)，依画面进入 Varis 或 Kelby 的对应案例。再打开每张照片的预览，比较受光侧与背光侧、脸与颈、人物与背景，决定哪一处最影响这张人像，或哪些特征值得保留。插件向 Lightroom 请求 2048 × 2048 的 JPEG 预览。自动精修时每张都要在显影后复核全尺寸照片，预览无法确认的细节先标为待查。

在 `$job\ai-edit-plan.json` 写入 v1.0 方案。项目内 `examples/ai-edit-plan.example.json` 有完整样例，`python/portrait_edit/edit-plan.schema.json` 定义结构，`python/portrait_edit/develop-settings.json` 给出支持的滑块及范围。

- 每组给出 `id`、`style_name`、`rationale`，说明选择该风格的画面依据。逐张使用清单中的完整 `source_path` 和 `preview_path`，覆盖全部照片。每组标记一张 `preview: true`。
- `global_settings` 填 Lightroom 滑块的**最终绝对值**。从 `current_settings` 出发，例如当前曝光 +0.40 EV，想提亮 0.15 EV，应写 0.55。只写确实需要改动且原片支持的键。无须改动时可写 `{}`。镜头开关与 `lens_correction` 由校验器统一生成，勿手填。渲染成片使用增量型白平衡滑块的最终读数，RAW 按清单记录的色温与色调读数判断。旧清单缺基线时，已有显影的照片宜重新导出。
- `notes` 第一行写该片首要问题或保留理由。后续按[逐人记录方法](references/age-and-groups.md)写分龄取舍和显影时要核实的细节。用 `confidence` 反映可见证据。
- 逐张检查 `facial_skin`、`iris_pupil`、`hair`、`background`，需要时用 `subject` 定位眼窝或其他主体部位。把 `local_adjustments` 按对成片的影响排列。新建议用 `location` 定位人物及画面方位，`observation` 写可见迹象和参照，`instruction` 写操作顺序与需要避开的边界，`stop_when` 写回看原图时可判断的停手条件。状态为 `proposed_not_applied`。已有良好质感或区域不可见时，说明保留或跳过的理由，`settings` 用 `{}`。有可判断的数值时才填写相应的局部滑块。
- 每张新方案填写 `photoshop_review`，已评估且无候选事项时填 `[]`。每项用 `location`、`observation`、`instruction`、`stop_when` 写清人物、位置、同光参照、操作和停手条件。全局曝光和白平衡交给 Lightroom。局部精修按上节逐张决定。同处不要重复写入 Lightroom 待操作清单。复杂重建仅写手工说明。只做 Lightroom 时保留局部人工建议。
- 跨光线组分别决定风格，同组根据每张曝光、肤色与背景微调。省略不确定的全局参数，保留个体肤色、皮肤纹理和场景氛围。

## 审阅与应用

运行 `& $pythonBin -m portrait_edit.cli validate --manifest "$job\manifest.json" --plan "$job\ai-edit-plan.json" --out "$job\output"`。使用 `normalized-plan.json` 和 `report.html` 核对代表照、限幅和局部建议。输出可点击的报告路径、照片数、分组数及主要复核点。在「同组连拍对照」按时间比较输入预览，优先复核被标记的照片。逐张核对滑块的当前值、方案目标、最终值和变化量，关注因限幅而跳过的滑块。「Photoshop 精修候选」仅展示预览阶段建议，实际操作和回退见本次运行的 `photoshop.html`。

同光组有跨年龄合照时，优先选能展示不同处理重点的清晰合照打样。审片时按人物编号简述实际调整、保留与待核实项。对照原片检查全局显影对每个人的影响，再核对局部处理是否误伤邻人或改变原有年龄感。

手动流程在 Lightroom 的 `Apply Plan to Virtual Copies` 菜单先选择 `preview-plan.csv`，经用户确认创建每组代表照。用户检查实际虚拟副本并明确认可本版效果后，再选择同目录的 `apply-plan.csv` 并确认。只改 Photoshop、局部建议或备注时重新运行 validate，可沿用原 Lightroom 副本。代表照的精修操作或力度变化后必须重新试修、审片。若更改全局目标、原片显影基线、分组、代表照或手调了代表照，请更新方案并重新打样。取消或中断后使用同一份 CSV 续做。

按实际进度说明「方案已生成」「代表照已创建」或「批量应用已完成」。已生成 CSV 时只能确认方案就绪。局部蒙版清单供使用者在虚拟副本上逐项操作。
