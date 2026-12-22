# AI Portrait Retoucher · Lightroom Classic 人像批量修图助手

将一组人像从 Lightroom Classic 导出为预览，在当前 Codex 对话中按光线和场景分组，逐张判断构图、镜头校正和调色。每组先在 Lightroom 里生成一张代表照虚拟副本。你检查实际画面并确认后，插件才把同一版方案应用到其余照片的虚拟副本。

**每张都做镜头校正。** 0.8 版插件在虚拟副本上启用「移除色差」和「启用配置文件校正」，由 Lightroom 按每张照片的机身、镜头和文件类型匹配。两项独立于调色，即使其他滑块留空也会执行。审阅报告列出计划，实际对照页显示回读结果。镜头配置无法确认时列入 `lens_review`，请核对内置校正、色边、四角和人物比例。[Adobe 镜头配置文件说明](https://helpx.adobe.com/x-productkb/multi/lens-profile-support.html)介绍了内置校正和 RAW 与 JPEG 的差异。

**其他面板按画面需要使用。** 支持基本、参数曲线、八色混色器、颜色分级、细节、轻微水平和垂直透视调整、暗角、颗粒和校准。每个滑块有独立限幅。景深图、镜头模糊等需要手工复核的项目写在 `lightroom_review`，单独标为未应用。详见[各面板的使用条件](.agents/skills/portrait-batch-edit/references/editing-policy.md#逐张检查修改照片面板)。

中文审阅报告先写每张人像最值得处理或保留的细节，再按优先级列出位置、依据、操作和停手条件。例如，同样是额头发亮，孤立油斑可以局部收亮，沿颧骨自然渐退的高光应当保留。判断方法、案例与两本原书的页码见[人像修图手册](.agents/skills/portrait-batch-edit/references/editing-policy.md)。

## 人像工作台

可以直接在对话里提出以下要求。

> $portrait-batch-edit 给这批家庭照做同光分组，找出常规和高风险代表照，估计耗时和磁盘空间。自然通透、日系清新和电影质感各做一版方案，先不创建副本。

> 按灰卡统一两台机身的颜色，保护衣服原色。检查脸部光影和背景杂物。把人物对应关系列出来让我核对。

> 给已完成的这批照片做整套巡检，再生成带水印的客户看样页。只生成本地文件。

> 按这份反馈里的框选位置返修，其他照片保持原方案。给我看新版和旧版的区别。

工作台支持输入、显影、已验收精修和成片的滑动对照。可缩放、按画幅或复核项筛选、圈选和导出反馈。批次索引显示每轮进度、版本和资源估算。另有按场景汇总审美偏好及六种规格的整套交付。

从一个已校验的批次开始，运行下面两条命令就能得到批次索引和单批审片页。打开返回的 `page`。完整操作见[工作台使用手册](docs/studio.md)和[设计说明](docs/studio-design.md)。

```powershell
$job = "$HOME\PortraitBatchEdit\jobs\session-001"
& .\.venv\Scripts\python.exe -X utf8 -m portrait_edit.cli studio index --root "$HOME\PortraitBatchEdit\jobs"
& .\.venv\Scripts\python.exe -X utf8 -m portrait_edit.cli studio board --job $job
```

## 运行环境

- Windows 与 PowerShell，Python 3.10 或更高版本。
- Lightroom Classic 桌面版。插件声明的最低 SDK 版本为 11。
- 能查看本地图片的 Codex 对话。视觉分析使用当前对话，项目无需单独配置模型 API 密钥。

## 开始使用

1. 首次使用时，在仓库根目录安装 Python 工具和 Lightroom 插件。如果已下载或克隆仓库，可直接从创建虚拟环境开始。

   ```powershell
   git clone https://github.com/MaGicGit/portrait-batch-edit.git
   cd portrait-batch-edit
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e .\python
   .\scripts\install-lightroom-plugin.ps1
   ```

2. 在 Lightroom Classic 打开这批照片所在的目录。要处理其中几张，就在图库中选中原片。要处理整个已导入的文件夹，直接在提示词里写它的路径即可。安装脚本把插件复制到 Lightroom 的 Modules 目录。如果安装或更新时 Lightroom 已打开，可以在增效工具管理器中重新载入插件，或重启一次。
3. 在项目内打开 Codex，输入下面的提示词。Codex 会让 Lightroom 导出预览，等清单写完后继续看图。项目已包含同名 Skill，需要在其他项目调用时可运行 `.\scripts\install-skill.ps1`。

   ```text
   $portrait-batch-edit 处理 Lightroom 当前选中的原片。按场景分组，让每组有自己的风格。
   逐张检查肤色、眼睛、头发和背景，生成方案、代表照预览清单和中文审阅报告。
   ```

   按文件夹处理时，可把第一句换成「处理 Lightroom 已导入的原片目录 `D:\照片\秋日人像`，包含子目录」。默认工作目录为 `%USERPROFILE%\PortraitBatchEdit\jobs\session-001`，每批自动取下一个可用编号。也可以在提示词中写「工作目录用 `D:\LrAI\session-001`」。给出已有的 Lightroom 导出清单时会直接从该批次继续。

4. 打开 `output\report.html`。在「同组连拍对照」按拍摄顺序比较脸部亮度与冷暖，点击片名可查看该片滑块的当前值、方案目标、最终值和变化量。「Photoshop 精修候选」列出需要精修或回看原片的位置。在 Lightroom 运行 `Portrait Batch Edit - Apply Plan to Virtual Copies`，选择 `output\preview-plan.csv` 并确认。每组会生成一张名为 `AI Retouch …` 的代表照虚拟副本。在「修改照片」中与原片对照，特别检查肤色、高光和背景。
5. 满意后运行同一个菜单，选择同一目录的 `apply-plan.csv`，点击「确认并批量应用」。代表照计入最终数量，只为其余照片续做副本。要修改风格时，让 Codex 更新 JSON 再次运行校验，新版方案需要重新预览。

## 参考图、手调同步与个人审美记忆

可以在同一个对话里分三次提出要求。

> $portrait-batch-edit 参考 `D:\样片\秋天` 里的两张照片处理 Lightroom 当前选区。借鉴柔和高光和低饱和的绿色，保留模特自己的肤色。先生成方案。

> 我在 Lightroom 手调了这版代表照。把这组的曝光和橙色饱和度变化同步给同组其他照片，力度一半。先看新方案。

> 我认可新版样片。以后把这一组的橙色饱和度偏好记在「秋日写真」，还要记住保留雀斑。

**参考图**按完整路径编号，Codex 逐张看图、按光线决定每张借鉴什么。报告中可查看参考图、匹配依据和各项增量。实际样片对照页也会并排显示所选参考图。

**手调同步**需要 0.6 或更新的插件。插件只读核对原片与代表照，导出手调后的实际画面。程序在 `原批次\style\sync-001` 等新目录生成方案，按每张各自的显影目标计算。原片、旧版、手调副本和原交付目录保留。需确认后重新打样并审片。

**个人偏好**存放在本机 `%USERPROFILE%\PortraitBatchEdit\preferences.json`。可以说「查看我的修图偏好」「以后用秋日写真档案」「这次忽略偏好」「把默认偏好里的偏暖改成中性」或「清空秋日写真档案」。只记录明确要求保存的文字、已认可的滑块变化或构图比例。新任务默认沿用名为「默认」的档案，命名档案按需使用。详见[操作与限制](docs/style.md)。

## 重新构图和多比例出片

> $portrait-batch-edit 给当前选区做智能构图建议。保留孩子的手脚和奔跑方向，统一同组半身照的眼位，先看原比例和 4:5 对照，不创建副本。

> $portrait-batch-edit 只做重新构图和校平，参考我给的样片。另存完整画面、4:5 和 1:1，确认每组创建一张代表照虚拟副本。

新方案默认只建议，原构图合适时可以保留。打开 `output/report.html`，比较裁剪前后、候选框、逐人保护区和整组景别。可拖动、缩放、校平，选择是否同步给同组同景别，点击「导出手调方案」后将 JSON 和原批次路径交给 Codex。改动会另建待审批次。

**背景出彩时优先保留完整画面。** 如需轻微校平或修边，逐张标注 `framing.background_protect`，在报告中用紫框显示。框内景物必须完整保留，这类照片至少保留 90% 画面面积。连拍同步、手调框或指定画幅与保护要求冲突时，报告标出问题，待调整后再出片。

明确要求交付裁剪时走自动打样流程。每个比例从完整显影或已验收的精修结果独立裁剪，先看各比例代表照，认可后才批量。Lightroom 虚拟副本和分层 PSD 保留完整显影画面。裁切风险无法消除时会列出原因，低于 50% 保留面积的方案只供审阅。[构图与审片手册](.agents/skills/portrait-batch-edit/references/framing.md)涵盖九种风格、参考图、手调同步、构图记忆和画质下限。

## 从选片报告或 XMP 开始

把 `portrait-photo-culling` 导出的报告或目录交给修图 Skill。可以先看数量再选，也可以直接指定范围。

```text
$portrait-batch-edit 从 D:\摄影\外景人像.选片 开始，先让我选星级。
$portrait-batch-edit 按 D:\摄影\外景人像.选片 最新导出的报告，只修四星及以上。
$portrait-batch-edit 这份选片报告只处理我手动打过星的照片。
$portrait-batch-edit 按 D:\筛选\xmp 的星级，处理全部有星的照片，原片目录是 D:\摄影\外景人像。
```

### 自动出片

导入时在 Codex 中选择「自动出片」或「只生成方案和报告」。选自动出片时可以一起选星级、照片格式和质量，也可以直接说出要求。

> $portrait-batch-edit 从 `D:\摄影\外景.选片` 最新报告自动出片，只修四星及以上。JPEG 质量 95，保存到 `D:\交付\外景`。确认每组创建一张代表照虚拟副本。

Codex 导出预览、逐张看图并生成方案。确认创建代表照后，插件打样，Codex 给出实际显影和精修对照。看过样片后回复「认可这版代表照，确认批量出片」，在 Lightroom 弹窗确认即可。随后自动处理其余照片并导出成片，无需手选 CSV。Lightroom 局部蒙版仍单独列出。默认不上传照片。

### 自动人像精修

> $portrait-batch-edit 帮我把 Lightroom 当前选区自动出片。逐张判断，必要时用本机 Photoshop 精修，保留皮肤纹理。确认每组创建一张代表照虚拟副本。

默认**自然轻修**，也可以指定「精致人像」或「商业精修」。当前对话先看预览，协调同组曝光、白平衡、反差和肤色。代表照和批量照片显影后，逐张打开全尺寸 PNG，检查构图和 1:1 细节，再决定保留或调用本机 Photoshop。首次调用可能启动 Photoshop。

单人照和合照默认参考[七个年龄段的修图策略](.agents/skills/portrait-batch-edit/references/age-and-groups.md)。合照按画面位置给每个人编号，在报告中分别说明处理重点和保留项。例如，孩子保留雀斑，成人只修面颊反色，长辈只减轻遮眼的阴影。可以直接说明某个人的年龄段或偏好。年龄不明时按可见问题保守处理。

可按需处理祛痘、保纹理柔肤、脸颈肤色、反色、妆容、双曲线光影、眼神和眼白、唇齿、飞发、发束、衣物与背景。支持分区降噪、锐化和局部背景柔化。精致、商业档近景可选高低频分离。保留个人特征，三档均不自动改变脸型和身形。详见[分部位精修与验收](.agents/skills/portrait-batch-edit/references/portrait-retouch.md)。

显影图始终保留。每次精修另存分层 PSD 和全尺寸 PNG。能定位到图层的质量异常会自动减半，仍异常就撤掉相应层。Codex 还会逐张对比输入、输出和原尺寸局部，发现不自然时主动减弱或回退。未通过的版本不会进入成片。想跳过 Photoshop 时说「只用 Lightroom」。[本机精修流程与限制](docs/photoshop.md)列出了执行参数和中断后的处理方法。

| 格式 | 质量 |
| --- | --- |
| JPEG（默认）、WebP | 可选 1～100 的整数，默认 92 |
| PNG | 未裁剪、未缩放或锐化时原样复制所采用的 PNG |
| TIFF | 每通道 8 位，LZW 无损压缩 |

默认保留原尺寸。可另选社交版、打印版或指定长边，只缩小，保留长宽比。默认存到 `批次目录\final\export-001\photos`，自选父目录时存到其下的 `export-001\photos`。再次导出会新建编号目录。已完成的批次可以直接说「给这批再导出一版社交用 WebP，长边 1600，质量 85」。执行命令、换格式和纳入已审 Adobe 结果见[自动出片与续做](docs/automatic.md)。

### 星级与输入范围

在 Codex 对话里选择星级。「四星」只取四星，「全部有星」包括一至五星。默认按报告最终星级统计，有人工评分时优先采用，否则沿用建议。精修推荐和交付名单不会限制星级筛选。可改星页面刚改过评分时，请先点「导出当前评分」。

报告入口支持 `report.html`（需同次导出的 `results.json`）、`results.json`、`results.csv` 或导出目录。XMP 入口支持单个文件和目录，只覆盖实际读到的旁车，独立 JPEG 和 DNG 建议用报告。无需复制 XMP 或在 Lightroom 中重新读取元数据。配对的 RAW 和 JPEG 默认只修 RAW。

统计无需启动 Lightroom。导出时请在 Lightroom Classic 打开收录原片的目录，使用 0.5 版或更新的项目插件。插件按选定的完整路径核对整批原片，不改变图库选区。缺片时可修复后重试，或指定要跳过的编号。选择星级后先生成方案，创建虚拟副本仍需单独确认。详见[输入规则和命令示例](docs/culling-rating-design.md)。

## 产物

| 文件 | 用途 |
| --- | --- |
| `selection.json` | 仅按星级导出时生成，记录评分来源、选片编号、原片完整路径、星级和获准跳过的条目 |
| `lightroom-manifest.csv`、`previews\` | Lightroom 导出的照片身份、当前显影状态和输入预览 |
| `manifest.json`、`contact-sheets\index.json` | 每张照片与联系表格子的对应关系 |
| `ai-edit-plan.json` | Codex 根据实际画面拟定的分组、逐张调整与局部建议 |
| `style\`、同步批次的 `sync.json` | 本批参考图预览、偏好快照与手调同步记录。参考图不会加入交付名单 |
| `output\normalized-plan.json` | 已校验的目标值、代表照及限幅记录 |
| `output\adobe-steps.md`、`output\adobe-steps.json` | 逐张 Lightroom 与 Photoshop 步骤单、供当前 Codex 对话读取的清单 |
| `output\preview-plan.csv`、`output\apply-plan.csv` | 同一版本的两个 Lightroom 入口，需要放在同一目录 |
| `output\report.html`、`output\local-adjustment-review.csv` | 中文审阅报告与逐张局部蒙版操作清单 |
| `runs\run-001\comparison.html` | 进入试修后生成的输入、显影及 Adobe 实际结果对照。编号按批次内执行顺序递增 |
| `runs\run-001\photoshop.html`、`photoshop.json` | 本机精修对照和逐张执行记录。每次精修在独立的 `photoshop-001\` 等目录保存分层 PSD、全尺寸 PNG 和局部对照 |
| `auto.json` | 自动出片设置与所选批次的清单摘要，不包含授权 |
| `final\export-001\photos\`、`delivery.json` | 导出的成片与单独存放的本机核对清单，含每张的原片路径、副本身份、尺寸和文件摘要 |

报告首页可按风格组跳转，也可直接查看 Photoshop 候选和限幅复核项。连拍较多时可横向滚动，点击片名查看参数，点击照片打开大图。报告展示的是输入预览，最终效果请在 Lightroom 的代表照虚拟副本中检查。局部蒙版的选区名称、多人画面及检测失败时的处理见 [局部精修](docs/local-masks.md)。

已有批次可以单独生成新版报告。把 `$job` 指向批次目录，以下命令会另存一份 HTML，保留原报告和 Lightroom 清单。样式已内嵌，预览图片仍从原路径读取。

```powershell
$job = "$HOME\PortraitBatchEdit\jobs\session-001"
& .\.venv\Scripts\python.exe -m portrait_edit.cli report --plan "$job\output\normalized-plan.json" --out "$job\output\review.html"
```

校验会逐张核对方案与清单中的原片及预览完整路径。如果限幅会反转调整方向或超过原定改动幅度，该滑块会沿用原值并列入复核。例如原曝光为 +1.20 EV、拟提到 +1.30 EV 时，报告会注明跳过，虚拟副本继承 +1.20 EV。旧清单缺少滑块原值时，报告显示「未记录」。

只改 Photoshop 建议、局部建议或审阅备注时，编辑 `ai-edit-plan.json` 并重新运行 `validate` 即可更新报告。显影目标不变时，两份 Lightroom CSV 和已有虚拟副本可继续使用。代表照的 Photoshop 操作或精修力度更改后，需要重新试修和审片。更改实际写入的显影目标、原片基线、分组或代表照时，需要按新版本打样。0.8 之前的已交付批次只换格式可沿用原记录。旧方案重新校验会加入镜头校正，请用新版插件重新打样、审片。

## 在 Codex 里导出步骤、试修和续做

运行 `validate` 时自动生成 [中文步骤单](examples/adobe/adobe-steps.md) 和 [JSON 清单](examples/adobe/adobe-steps.json)。报告顶部可打开两份文件，照片详情可展开步骤。示例取自[虚构方案](examples/adobe/ai-edit-plan.example.json)。旧方案可以重新校验，原有文字建议默认供人工复核。单独导出不依赖 Adobe 登录，不会上传图片。

在项目中按实际需要分别发送以下指令。

> $portrait-batch-edit 对当前选区生成 Lightroom 和 Photoshop 详细步骤。给适合整片背景调整的照片标注 Adobe 自动动作。先只导出。

> 确认每组创建一张代表照虚拟副本。允许 $adobe 对这些代表照的显影导出图试调背景，给我看三版对照。

> 已检查并认可这版代表照的显影和背景试修。批量按各自的方案显影，允许 $adobe 处理同组其余需要调背景的显影导出图。

项目技能在当前对话调用 Adobe 连接器。可试调整个背景的曝光，以及单独授权的整图自动祛瑕。指定单个瑕疵可走[本机点修](docs/photoshop.md)，复杂纹理重建列在手工清单。Adobe 结果为独立 PNG，保留 Lightroom 虚拟副本。真实运行依赖 Lightroom Classic、更新后的插件、可用的 Adobe 连接器和该会话允许的素材传入及保存方式。详见 [执行与恢复说明](docs/adobe-codex.md)。

## 单独运行 Python

若要从 Lightroom 当前选区新建一批，可运行 `.\.venv\Scripts\python.exe -m portrait_edit.cli export-lightroom`。命令成功时输出完整清单路径。可选参数 `--source-folder` 指定 Lightroom 已导入的原片目录，`--workdir` 指定新的或空的工作目录。已有预览也可以从扫描命令开始。

```powershell
$job = 'D:\LrAI\session-001'
$pythonBin = '.\.venv\Scripts\python.exe'
& $pythonBin -m portrait_edit.cli scan-lightroom --manifest "$job\lightroom-manifest.csv" --workdir $job
& $pythonBin -m portrait_edit.cli sheets --manifest "$job\manifest.json" --out "$job\contact-sheets"
# 在当前 Codex 对话看图并生成 ai-edit-plan.json 后运行
& $pythonBin -m portrait_edit.cli validate --manifest "$job\manifest.json" --plan "$job\ai-edit-plan.json" --out "$job\output"
```

只有 JPEG、PNG 或 TIFF 等本地成片时，可从 `scan --input <照片目录> --workdir <独立工作目录>` 开始。RAW 需要 Lightroom 渲染的预览。手工编写或调整方案时可参考 [v1.0 方案样例](examples/ai-edit-plan.example.json) 和 [滑块可用范围](python/portrait_edit/develop-settings.json)。

## 常见情况

| 遇到的情况 | 处理方式 |
| --- | --- |
| 自动导出提示未收到请求 | 在 Lightroom Classic「文件 → 增效工具管理器」确认 Portrait Batch Edit 已启用，首次安装或更新后重新载入插件或重启 Lightroom。也可用插件菜单 `Export Selected Previews` 导出到新目录，再把目录交给 Codex。 |
| 打开批量 CSV 后提示先生成代表照 | 在同一目录选择 `preview-plan.csv`，确认创建并查看各组代表照，再打开 `apply-plan.csv`。 |
| 预览后修改过原片或代表照 | 原片显影已变更时，重新导出预览。手调过代表照时可说「同步这版手调代表照」，在新批次重新打样。 |
| 批量应用中断 | 修复提示的问题后，重新打开同一份 CSV。插件通过原片和已完成副本的身份记录续做。 |
| 从 starter 版本升级 | 可重用 v1.0 方案和旧 manifest，运行 `validate` 重新生成一对 CSV。若旧清单缺少显影指纹且原片已有修图，建议重新导出。 |

## 验证

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".\python[test]"
.\run-tests.ps1
```

测试包含 Python 扫描、联系表、步骤导出、试修队列及中文报告，并在 Lua 5.1 SDK 模拟环境运行实际插件入口。安装 Node.js 18+ 后也会运行 Adobe 连接器模拟测试。真实 Lightroom 主机和 Adobe 账号仍需验收。步骤和后续阶段见 [开发与验收计划](docs/phase-plan.md)，模块之间的数据流见 [架构](docs/architecture.md)。
