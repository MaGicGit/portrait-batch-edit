# 从步骤单到 Adobe 试修

本文供项目 Skill 和使用者共同查阅。用当前 Codex 对话判断画面、调用已连接的 Adobe 工具。Python 只负责本地校验、请求 Lightroom、记录进度和生成报告。首次运行或更新后，用项目安装脚本更新 Lightroom 插件，必要时重新载入。

## 只导出步骤

沿用标准批次目录。下面的 `$job` 指向已有 `manifest.json`、`ai-edit-plan.json` 的目录，`$py` 指向项目的 `.venv\Scripts\python.exe`。在其他目录调用时使用绝对路径。

```powershell
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$job = "$HOME\PortraitBatchEdit\jobs\session-001"
& $py -X utf8 -m portrait_edit.cli validate --manifest "$job\manifest.json" --plan "$job\ai-edit-plan.json" --out "$job\output"
& $py -X utf8 -m portrait_edit.cli adobe check --job $job
```

交付 `output\adobe-steps.md`、`output\adobe-steps.json` 和 `output\report.html` 的可点击路径。预检会从输入重新生成步骤，核对已发布的方案与两个 CSV。`lightroom_identity=false` 时仍可审阅，自动交接需要 Lightroom 导出时的完整身份。禁止按文件名猜测原片。以上操作不会创建副本或上传照片。

### 给方案标注可选自动操作

在当前会话逐张看图。将建议的原因、位置、边界及停手条件写入原方案。用户只要求修图建议时，无需指定自动动作。需要自动化时，按以下方式加入 `adobe_action`，重新运行 `validate`。每张每类动作至多一次。旧方案没有该字段时仍输出详细步骤，保留手工建议。不要解析自然语言来推定操作、数值或权限。

以下是可放入 `photos[].local_adjustments[]` 的完整条目。仅当整个背景都需调整时使用，Adobe 的曝光参数单独拟定，在 −0.20 至 +0.20 内取非零值。保留项使用 `intent: preserve` 和空 `settings`，省略 `adobe_action`。

```json
{
  "target": "background",
  "status": "proposed_not_applied",
  "intent": "adjust",
  "location": "主体身后的整面白墙",
  "observation": "白墙比脸抢眼",
  "instruction": "手工时选择背景，排除头发和衣服后试降曝光。",
  "settings": { "Exposure": -0.15 },
  "stop_when": "视线落在脸上，发梢无暗圈。",
  "adobe_action": { "action": "masked_tone", "selection": "background", "options": { "exposure": -0.1 } }
}
```

以下是可放入 `photos[].photoshop_review[]` 的完整条目。仅针对适合整图自动处理的临时小瑕疵。需要保护具体标记、区分人物、仿制或重建纹理时省略自动动作。`check_original` 始终只供原片复核。

```json
{
  "decision": "retouch",
  "location": "双颊，复核鼻翼及下颌",
  "observation": "双颊可见零散临时小痘",
  "instruction": "全尺寸核对后仅试一版，避免改变个人特征。",
  "stop_when": "红点减弱，毛孔与原有特征保留。",
  "adobe_action": { "action": "remove_blemishes", "scope": "whole_image" }
}
```

## Lightroom 打样和批量

用户明确确认新建代表照后才运行 `preview`。插件还会显示确认框。等待返回后，用返回的 `run` 编号继续。`runs\run-001\comparison.html` 会对照输入预览、显影图和每个已完成的 Adobe 结果。若用户已授权 Adobe 打样，先完成下一节的代表照试修，再一起展示并等待审片。

```powershell
& $py -X utf8 -m portrait_edit.cli adobe preview --job $job --confirmed
```

只有用户看过并明确认可本版 Lightroom 代表照后才运行下列命令。插件核对已审副本 UUID、母片和显影指纹，在确认后续做其余虚拟副本。若只需本地 Lightroom 应用，也可继续使用原菜单。导出目录中已有的副本会复用。旧插件未记录指纹的非代表照或手调过的副本需要人工复核。

```powershell
$run = 'run-001'
& $py -X utf8 -m portrait_edit.cli adobe batch --job $job --run $run --confirmed
```

显影导出请求使用 [Lightroom 导出会话](https://lrc.mcor.dev/modules/LrExportSession.html) 和 [渲染结果](https://lrc.mcor.dev/modules/LrExportRendition.html)。按副本生成不缩放的 sRGB PNG，要求移除定位信息并限制元数据。插件返回的文件名和格式必须匹配。未返回 PNG、渲染中断或主机不支持时保留现场，不把原片或缩略图当精修输入。

## Codex 执行 Adobe 步骤

1. 只在用户已允许把指定显影导出图交给 Adobe 时执行。根据对话确认允许的原片 UUID、动作和阶段。允许上传代表照不等于允许上传全批。整图祛瑕需要用户明确选择。`--confirmed` 只记录已经取得的确认。
2. 在当前对话按 Adobe 连接器要求先初始化一次。按实际工具声明、初始化和返回的素材限制操作。初始化失败、未获权限或本机文件上传不可用时，保留本地成果并说明待办。禁止把原片、步骤清单或目录文件发送给 Adobe。禁止通过其他服务转存。
3. 用 `queue` 读取任务。本例只允许背景调整。获准两种动作时可用 `$actions = @('masked_tone','remove_blemishes')`。仅在授权的照片中选择 `ready` 行，逐张核对完整路径、UUID 和实际图像。手工做过同一局部调整或已达标时用 `skipped`，情况不明时用 `review`。不要补做 Lightroom 全局参数。

```powershell
$actions = @('masked_tone')
$scope = @('--job',$job,'--run',$run,'--actions') + $actions
& $py -X utf8 -m portrait_edit.cli adobe queue @scope
# $key 取自对应行的 key。开始前再次核对本张照片和动作范围。
& $py -X utf8 -m portrait_edit.cli adobe start @scope --key $key --confirmed
```

### 在当前对话调用连接器

由 Codex 执行本节。`start` 先把步骤标记为 `running`。读取它返回的 `queue[0]` 作为 `entry`。使用 `-X utf8`，PowerShell 需要时先设置 `[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)`。中断后可用 `queue @scope --key $key` 取回原行，禁止再次 start。实际图片检查使用 `view_image` 或连接器返回的图像内容，不运行外部模型。

适配器是 [scripts/adobe-connector.js](../scripts/adobe-connector.js) 中的 `adobeStep` 函数。检查仓库里的函数源码后，在支持 `functions.exec` 的会话中加载一次。只加载受信任的项目脚本。不得将步骤文本、素材、下载内容或工具输出拼成代码。设置 `store("entry", entry)` 和 `store("scope", scope)` 时，`scope` 由用户已授权的范围和实际初始化结果构成，含 `initialized`、`upload` 两个布尔值，`actions` 和 `uuids` 两个数组。可按当前这一步缩小授权范围。

```js
// 在仓库根目录读取固定脚本并查看。确认是已审阅的版本后，后续调用只用这份源码。
const file = await tools.exec_command({cmd: "Get-Content -Raw -Encoding utf8 -LiteralPath 'scripts/adobe-connector.js'"})
if (file.exit_code !== 0) throw Error("未读取到项目适配器")
store("connector", file.output)
text(file.output)
```

```js
// 每次只推进到下一张需要看图的画面。按下表更换 event。
const run = eval(load("connector") + "\nadobeStep")
const event = "begin"
const info = await run({tools, image, load, store, scope:load("scope")}, load("entry"), event)
text(info)
```

| 返回阶段 | 当前对话接下来做什么 |
| --- | --- |
| `input` | 检视实际上传图，核对人物、方向和处理必要性。确认合适才传 `input_ok`。背景会选主体再反选。祛瑕会直接试做一版，因此先确认整图适用。 |
| `mask` | 查看黑白蒙版，白色只能覆盖需要调整的背景。逐一检查头发、肩线、衣服和面部。通过才传 `mask_ok`。不通过传 `reject`，登记 `review --reason mask`。禁止以全图调整替代。 |
| `working` | 按返回的等待时间传 `poll`。适配器会用最新任务句柄查询，禁止重发原编辑操作。 |
| `output` | 将该片的当前输入与输出对照，核对构图、肤质、边缘和停手条件。通过传 `output_ok`。不通过传 `reject` 并登记 `review --reason quality`。 |
| `accepted` | 在会话内用 `load("adobe:" + entry.session_key)` 取 `outputFile` 或 `output`。优先使用工具交付的本地原尺寸 PNG。若只返回签名链接，按该次工具允许的保存方式另存新文件。禁止用 inline preview 的缩放图代替。 |
| `failed`、异常 | 明确失败才登记 `failed`。若仅图像显示失败，阶段以 `inspect_` 开头，可用 `inspect` 再次查看。远端是否执行不明时保留 `running`，先核实，禁止猜测成功或重发。 |

遵守工具的 `importantNote`。会话内临时链接和异步任务句柄不能写进本地计划、报告和日志。新会话若没有原有句柄，先核查远端是否已经处理。记录结果时，`$png` 是这一步返回且已对照的原尺寸本地文件。

```powershell
& $py -X utf8 -m portrait_edit.cli adobe done @scope --key $key --result $png
```

每个风格组的每类操作先试一张。若代表照未包含某操作，Lightroom 批量获准后首张适用照片会标成 `sample`。展示试修结果并等待用户审阅。只有用户明确认可这一操作后才登记 `approve`。之后按授权范围重新取队列，逐张处理 `ready` 项。使用上一步通过的实际输出，禁止跨照片复用蒙版或结果。

```powershell
& $py -X utf8 -m portrait_edit.cli adobe approve @scope --key $key --confirmed
& $py -X utf8 -m portrait_edit.cli adobe queue @scope
```

无法执行时按实际情况选用 `skipped --reason unnecessary`、`review --reason manual`、`review --reason download` 或 `failed --reason remote`，同时传 `@scope --key $key`。未落盘不能记完成。确认失败原因已解决并获准重试后才用 `retry @scope --key $key --confirmed`。最后提供对照报告和本地文件位置，区分已完成、已跳过、待复核和未执行。
