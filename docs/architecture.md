# 工作流与数据边界

Codex 提示词 → Lightroom 按星级名单、指定选区或文件夹导出原片预览 → Python 生成清单与带编号的联系表 → 当前 Codex 对话看图并编写 JSON → Python 校验并发布两份 CSV → 用户确认后 Lightroom 生成每组代表照 → 用户审片认可 → Lightroom 续做其余虚拟副本。

| 模块 | 职责 |
| --- | --- |
| `rating_sources.py`、`ratings.py` | 只读解析选片导出、CSV 和 XMP，根据用户指定的星级固定原片名单。见[按星级开始修图](culling-rating-design.md) |
| `lightroom_export.py`、`ExportRequest.lua` | 通过 Lightroom 的 URLHandler 投递本机请求编号，从临时请求文件读取选片范围和工作目录，向 Codex 返回完成、取消或失败结果 |
| `PreviewExport.lua`、`NewFiles.lua` | 自动请求和手动菜单共用导出逻辑。Windows 中文路径使用一个本机 PowerShell 进程按批写入，路径和二进制数据经标准输入传递。使用新文件模式，核对写入字节数后发布清单 |
| `scanner.py`、`contact_sheets.py` | 解析 Lightroom 或文件夹输入；索引保留每格到源照片的映射 |
| `plan.py`、`report.py` | 校验 v1.0 JSON、源片覆盖和风格组，限制数值范围，生成报告和同一版本的预览与批量 CSV |
| `optics.py`、`Develop.lua` | 从各片清单生成固定的镜头校正目标，纳入显影版本。Lightroom 用副本自身的 EXIF 匹配，插件回读两个开关和配置文件信息，缺少证据时保留复核记录。镜头信息不参与风格学习或同步 |
| `style.py`、`memory.py` | 固定参考图预览与个人偏好快照。按当前对话逐张写出的视觉判断和偏好权重计算风格增量，输出仍为逐张显影绝对值 |
| `style_sync.py`、`CopyPlan.lua`、`CopyExport.lua` | 只读导出已手调代表照，按初始回读计算同组变化，保留旧批次并生成独立待审方案。见[参考图、偏好和手调同步](style.md) |
| `Csv.lua`、`Bounds.lua`、`Develop.lua` | 解析带引号的 CSV，独立检查参数边界，校验实际显影回读。测试检查 Python 与 Lua 的范围一致 |
| `ApplyPlan.lua`、`CopyPlan.lua` | 菜单与本地请求共用显影逻辑。核对目录、原片、版本及代表照，确认后仅修改与该原片关联的虚拟副本 |
| `adobe_steps.py` | 从归一化方案投影步骤、手工建议和明确标注的自动动作，与原有报告和 CSV 一起发布 |
| `CopyExport.lua`、`adobe_run.py` | 通过显影后虚拟副本输出 PNG。按渲染文件摘要、步骤内容和审片版本控制执行次序和续做 |
| `full_size.py`、`photoshop_run.py` | 在代表照与批量阶段分别发出全尺寸复核清单，按显影版本、照片与副本身份、内容摘要和候选生成复核编号。当前对话逐张登记构图、同组色调与最终操作。见[本机精修](photoshop.md) |
| `portrait.py`、`skin.py`、`layers.py` | 限定各部位可用操作，核对凸多边形、取样与保护区。把单张复核动作编译成带稳定编号的图层和数值参数 |
| `photoshop.py`、`quality.py` | 核对 PSD 图层与 PNG，检查选区外变化、明暗、肤色、细节和边缘。可定位的异常带图层编号，其余错误保留现场 |
| `photoshop.ps1`、`retouch.jsx` | 用 [Photoshop 脚本接口](https://helpx.adobe.com/photoshop/using/scripting.html)在本机打开已核验的 PNG，执行点修、向内羽化的保纹理柔肤、颜色与明度分层调整，另存 PSD 和 PNG。脚本固定，方案文字不会作为代码执行 |
| `automatic.py`、`delivery.py` | [自动出片](automatic.md)串联报告筛选、扫描、联系表和已有的 Lightroom 打样与审片流程。只从同次执行的两阶段已核验结果编码并回读成片。每次另存使用独立目录 |
| `framing.py`、`frame_geometry.py` | 从对话逐人标注求解各比例候选和建议相册顺序。按显影像素重新核对保护区、面积和分辨率，精修后另存 |
| `frame_report.py`、`framing.js`、`frame_edits.py`、`frame_proofs.py` | 离线双图对照，手调 JSON 按审阅版本、原片完整路径和 UUID 导入新批次。实际样片按完整渲染摘要和裁剪参数缓存 |
| `scripts/adobe-connector.js` | 当前 Codex 对话调用已连接的 Adobe 工具，每次返回需实际检查的画面或异步任务进度。详见 [Adobe 执行说明](adobe-codex.md) |

## 版本和中断恢复

构图观察及求解结果独立记录在 `framing_revision`，包含逐张预览摘要。单张 `background_protect` 同时约束几何保护区和画面保留面积，最低取批次下限与 90% 中较高者。仅建议的方案保持显影 CSV 不变。交付裁剪时两份 CSV 使用显影版本和构图版本的组合摘要，避免新框复用旧样片认可。取景框只用于独立输出，Lightroom 中的「裁剪后暗角」只控制效果。实际批次核对交付构图版本、代表照样片及虚拟副本身份。手调报告导入独立目录，不继承运行记录。

本机精修记录 `photoshop/2` 将显影前候选与全尺寸决策分开。每次 `--assess` 只提交已看过的照片。逐张状态从 `full_size` 进入保留、待手工复核或待本机执行。每次调用均以同一份已核验显影图为输入。图层用复核序号和功能命名，如 `P2.light`。像素检查失败和当前对话的视觉反馈共用同一降档规则，每层相对强度只从 100% 降为 50% 或 0%，不会反复升降。各次 PSD、PNG、对照和原因记录在独立目录与 `photoshop.json`。

通过像素检查的尝试进入 `inspect`，只有当前对话看过对应文件才能登记采用。复核编号关联精修清单、尝试目录、输出摘要和各层强度。任何新尝试都产生新的对照编号。代表照完成逐张对照后才可请求用户审片，批量阶段仍使用相同的逐张流程。旧版已交付记录可读取，升级执行时重新逐张复核。

归一化 JSON 记录 `develop_revision` 和 `review_revision`。前者由完整原片身份、显影指纹、分组、代表照标记和实际要写入的滑块目标计算 SHA-256。缺少指纹但有滑块基线的清单使用所记录的基线。应用行按完整原片路径排序，备注或方案行顺序变化可沿用原来的应用文件。后者标识这版审阅内容，包括局部建议、Photoshop 候选及限幅说明。

Lightroom 仍比较两份 CSV 的全部代表行，用整份批量 CSV 的摘要查找目录中的副本记录。升级时，校验器在原输出目录核对旧版归一化 JSON 的摘要、两份 CSV 的版本、全部显影行和代表行。全部匹配会保留两个文件的原始字节，并在 JSON 中记录 `legacy_csv_revision`。证据不完整或应用内容变化时发布新版本。

同一输出目录的校验器通过 `.validate.lock` 依次发布结果。文件内容相同时沿用现有文件。遇到文件占用等写入错误时，已替换的输出会恢复到本次发布前的版本。

创建副本前写入待完成标记，验证返回对象是预期原片的虚拟副本，写入绝对值并回读，成功后记录副本 UUID。重试会定位已完成副本，或继续本版唯一的待完成副本。如发现有歧义的同名副本会指出原片。原片显影已改变时需重新导出。旧版 manifest 缺少的指纹无法事后还原。

插件 0.6 起，对代表照一并记录受支持滑块的实际回读值与其他设置的摘要。仅 `copies` 请求的 `sync` 阶段允许读取手调结果，在创建、续做副本或写入显影之前就返回。普通预览和批量仍核对原始指纹。手调回执 `sync.json` 通过摘要关联新方案与原清单，独立目录重新打样。偏好快照只参与本批审阅，后续更新本机档案不会改变已经生成的目标。

Lightroom 的显影接口具有版本差异。SDK 对虚拟副本、显影与写入事务的说明见 [Adobe SDK 入口](https://developer.adobe.com/lightroom-classic/) 和 [LrPhoto API 参考](https://lrc.mcor.dev/modules/LrPhoto.html)。

## 连拍对照

每个含两张以上照片的风格组按拍摄时间并排展示输入预览。全组时间戳均带时区时按绝对时间排序，混有相机本地时间时按记录的钟表时间排序。同一时刻按清单顺序排列，缺失或无效时间放到组末。对于同名文件，图下注明所在目录。

「调整幅度大」按有基线的滑块最终变化量判断。默认阈值是项目允许区间的四分之一，曝光为 0.50 EV。RAW 色温和色调阈值分别为 600 K 和 10，可在 `develop-settings.json` 的 `review_delta` 中调整。「触及限幅」标记被限制、因限幅跳过或调整到边界的照片。「原片 1:1 复核」来自该片的 `photoshop_review[].decision = check_original`。标记供摄影师定位需要比较的画面。
