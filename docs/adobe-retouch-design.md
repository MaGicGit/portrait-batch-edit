# 在 Codex 中按步骤修图

**初版设计**　实现和使用方式见 [Codex 执行说明](adobe-codex.md)。[摄影师收到的步骤单](../examples/adobe/adobe-steps.md) 和 [Codex 读取的 JSON](../examples/adobe/adobe-steps.json) 由当前导出器从同一张虚构代表照的方案生成。

## 使用方式

沿用现有分组和逐张方案。摄影师在 Codex 中分三次表达意图，下面是拟支持的说法。

| 意图 | 示例指令 | 预期结果 |
| --- | --- | --- |
| 导出 | 「给这批照片导出 Lightroom 和 Photoshop 详细步骤，先只看方案。」 | 本地生成两份文件。逐张标出可自动处理、需核对原片、需手工修复和保留项。无上传、无副本写入。 |
| 打样 | 「确认每组创建一张代表照。允许把这些代表照的显影导出图交给 $adobe，只试背景调整。」 | Lightroom 插件确认后创建副本。Codex 只执行获准的背景步骤，展示原片预览、显影结果和试修结果，列出未做项。 |
| 批量 | 「已看过并认可这版代表照。其余照片按各自方案执行，同意将需要调背景的显影导出图交给 $adobe。」 | 插件核对代表照并确认批量。Codex 按获准范围续做，跳过已完成项。祛瑕、手工修复仍未获准。 |

现有 `report.html` 的照片详情增加「查看修图步骤」，总览给出两份文件链接和可复制的打样指令。指令默认只请求预检，用户可在对话中指定操作和照片范围。打开文件或点击链接不会启动修图。

## 两个阶段怎样衔接

**Lightroom Classic** 负责原片显影。**Photoshop 精修**描述接下来要解决的局部问题。当前 Codex 对话读取清单，按可用能力调用 Adobe 连接器，精确仿制等任务交给桌面 Photoshop。JSON 是项目内的约定，由 Codex 解释。Adobe 连接器提供部分应用能力，不能据此假定能导入该 JSON、操纵本地目录或返回分层 PSD。见 [Adobe 连接器能力说明](https://www.adobe.com/adobe-connectors/adobe-for-chatgpt.html)。

1. **校验并导出。** 拟在 [plan.py](../python/portrait_edit/plan.py) 的 `validate` 发布流程里，从同一份归一化方案生成 `output/adobe-steps.json`，由它生成 `output/adobe-steps.md`。与原有报告、CSV 一起加锁发布和回滚。沿用组顺序、组内清单顺序和建议优先级，使用固定的滑块顺序。相同输入生成相同字节。旧批次可在原输出目录重新校验。
2. **在副本上显影。** 现有 [ApplyPlan.lua](../lightroom-plugin/PortraitBatchEdit.lrplugin/ApplyPlan.lua) 通过菜单选 CSV。拟把应用逻辑提取为菜单与 Codex 本机请求共用的入口，保留插件确认框、母片核对、代表照检查、限幅和写后回读。请求只能指定一个已校验批次及预览或批量阶段。先用 `preview-plan.csv`，在用户检查实际副本并明确认可本版后才放行 `apply-plan.csv`。
3. **导出显影结果。** [PreviewExport.lua](../lightroom-plugin/PortraitBatchEdit.lrplugin/PreviewExport.lua) 排除了虚拟副本，其 2048 像素级输入预览仅供看图。拟另设副本导出入口，按插件记录定位副本，核对母片、显影状态及导出前后指纹，另存带显影效果的新文件。Adobe 试修首选全尺寸 sRGB PNG，桌面精修可另存 16 位 TIFF。首轮在主机验证尺寸、色彩和文件支持情况。参见 [Lightroom Classic 导出](https://helpx.adobe.com/uk/lightroom-classic/desktop/export-photos/exporting-photos-basic-workflow.html) 与 [外部编辑设置](https://helpx.adobe.com/lightroom-classic/desktop/work-with-external-editors/external-editing-preferences.html)。
4. **逐张试修。** Codex 只把已授权且确需自动处理的导出图交给 Adobe。按步骤顺序看图、选区、处理、对照。每步使用该片上一份通过检查的图像。选区失败、结果异常或依赖未完成时，保留上一版并列出原因。没有 Adobe 步骤的照片止于本地，报告中不制造一张相同的“修后图”。
5. **比较并放行。** 代表照对比标明每栏的来源、尺寸和实际完成项。对 Lightroom 的认可只涵盖这版显影。Adobe 批量只涵盖已审过的操作及授权范围。某组代表照没有某项操作时，等 Lightroom 批量获准后，用该组第一张确需该操作的副本另行试修，审过再扩展。

## 从现有方案生成步骤

每张照片保留完整 `source_path`、`preview_path`、`catalog_id`、`uuid`、`develop_stamp`、分组和代表照标记。用 `lightroom[]` 和 `photoshop[]` 表示顺序，每步写明编号、执行方、操作、位置、依据、操作说明和停手条件。步骤号只在该片该版内有效。

| 方案来源 | 导出与执行规则 |
| --- | --- |
| `global_settings`、`setting_changes` | 显示当前、目标、最终值和差值，未记录基线留空，跳过项只作解释。实际写入仍以已核对的两份 CSV 为准，仅使用限幅后的绝对值。原曝光 +0.40 调到 +0.55 后，导出图已包含这 +0.15 EV，Adobe 不再补一次。 |
| `local_adjustments[]` | 原建议与 `proposed_not_applied` 状态独立保留。可选 `intent: preserve` 表示保留。旧条目缺少明确意图时按人工建议展示，空参数本身不代表保留。禁止写入全局 CSV 或构造 Lightroom 蒙版数据。 |
| `photoshop_review[]` | 缺字段表示未评估，空数组表示评估后无候选。`check_original` 只做 1:1 核对。`retouch` 默认给出手工步骤，必须有受支持的结构化动作才可进入自动队列。 |

为 [v1.0 输入结构](../python/portrait_edit/edit-plan.schema.json) 增加可选的 `adobe_action`，直接附在对应的局部建议或 Photoshop 候选上。现有 Photoshop 条目禁止额外字段，需显式扩展并继续拒绝未知键。旧方案仍可导出，绝不从备注中的动词推断执行权限。以下是首版拟接受的两种写法。

```json
{
  "action": "masked_tone",
  "selection": "background",
  "options": { "exposure": -0.1 }
}
```

只适用于明确要调**整个背景**的 `background` 建议。导出后由 P1 的 `alternative_to` 指向 L2，二者互斥。Adobe 数值由 Codex 看图单独拟定，首版建议把曝光试调限制在 −0.20 至 +0.20，越界退回复核。Lightroom 局部曝光、RAW 色温、HSL 和纹理参数均不直接换算。手工执行状态不明时不重复处理。

```json
{
  "action": "remove_blemishes",
  "scope": "whole_image"
}
```

只允许出现在 `retouch` 项中。须明确允许整图自动祛瑕。需要精确指定一颗痘、保护特定痣或处理某一张脸时，导出手工步骤。头发仿制、纹理重建和需要分层交付的操作保留 Photoshop 操作说明。若后续需要自动建层和另存 PSD，可单独接入 [Photoshop UXP Document](https://developer.adobe.com/photoshop/uxp/ps_reference/classes/document/)。

## Codex 如何调用 Adobe

以下映射依据 Adobe 连接器的工具声明，尚未用真实照片联调。项目 Skill 指导当前 Codex 对话逐步执行，Python 负责生成、核对文件和记录结果。执行前从本版归一化方案重建步骤，与待执行 JSON 比对。自由文本、文件名和路径只作数据。带有 `example_only: true` 标记、含未知操作或比对不一致的清单均禁止执行。

| 环节 | Codex 的处理 |
| --- | --- |
| 预检 | 先初始化 Adobe，检查当次会话的工具、素材传入方式和权限。核对同一张已显影导出图的身份。只走连接器支持的素材入口，图像工具使用返回的素材 URI。无入口时保留本地文件和待办，不另找公开图床。 |
| 看图 | 当前 Codex 对话查看原片预览和实际导出图。对 Adobe 输入及中间结果用 `asset_inline_preview` 检视。无法判断的细节留给原片复核。 |
| 背景明暗 | `image_select_subject` → `image_invert_selection` → 查看蒙版 → `image_apply_adjustments`。传入当前图片、同图的 `maskURI` 和已审参数。无有效蒙版就停。禁止退回全图调整。 |
| 整图祛瑕 | 仅在本片获准且符合条件时用 `image_remove_blemishes`。处理后对比个人特征和纹理。不会顺带拉直、套预设、自动调色、裁切或生成式改脸。 |
| 结果 | 收到 `working` 时用最新 `taskId` 调用 `image_get_task_status`，避免重复提交。成功后核对输出图和实际尺寸，在允许保存时另存新 PNG。仅有临时链接时注明尚未落盘，不能当作已交付的原尺寸文件。 |

## 版本、续做与验收

- **显影版本**沿用 [现有规则](architecture.md)。只改局部、Photoshop 或备注，更新 `review_revision`，不改变 `develop_revision`，也不重建已确认的代表照。沿用旧 CSV 时核对 `legacy_csv_revision` 及实际 CSV 内容。更改显影目标、原片基线、分组或代表照则重新打样。
- **执行记录**与计划分开。拟在批次的 `runs/<批次内序号>/` 保存副本交接清单、执行结果和新图。交接清单绑定原片完整身份、实际 CSV 摘要、副本 UUID、导出时显影指纹、导出路径、像素尺寸和文件摘要。用当前输入摘要、照片身份、动作与参数、选区要求及保护条件核对已完成步骤。输入或操作改变时，重新检查受影响步骤和下游结果。仅改说明文字不重复处理。
- **中断恢复**逐张记录等待授权、执行中、已完成、保留、待复核和失败，以及失败原因和输出位置。续做先核对已有文件和未完成任务，远端状态不明时禁止盲目重发。授权范围来自用户实际确认，不能从 JSON 自行授予。计划与报告不保存临时签名链接、令牌或任务句柄。
- **文件边界**同名照片按完整路径和 Lightroom 身份区分，禁止按文件名配对。缺少可信副本映射时可导出说明，停止自动交接。只新增衍生图，禁止直接修改目录数据库、覆盖原片或自动清理副本、预览和边车文件。

| 实施顺序 | 通过标准 |
| --- | --- |
| 1 · 本地导出 | 用旧方案和带新动作的方案各导出两次，结果逐字节一致。检查同名异目录、限幅跳过、缺失与空候选、错误动作和 L2/P1 互斥。原 CSV 内容不变。 |
| 2 · 副本交接 | 在 Lightroom 测试目录分两组打样。取消不写入，未审不能批量，手调代表照会被识别。确认交接文件含本版显影效果，尺寸和母片对应正确。 |
| 3 · Adobe 自动试修 | 先模拟无权限、错图、蒙版越界、异步任务和中断，再用获准的代表照实测。未获授权时不上传，选区失败时不调整全图，重试不重复修图。最终逐张区分已经处理、尚待复核和未处理。 |
