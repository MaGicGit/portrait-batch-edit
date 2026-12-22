# 本机 Photoshop 人像精修

用户只需告诉 Codex 照片范围和交付要求，确认创建虚拟副本，再看实际代表照、确认是否批量。默认自然轻修。用户也可以指定「精致人像」「商业精修」「只用 Lightroom」。下列命令供当前对话执行。需要 Windows、Lightroom Classic 项目插件，以及在有精修任务时可用的 Photoshop 桌面版。照片留在本机，不调用 Adobe 云端连接器。

## 逐张看图

按[自动出片](automatic.md)准备联系表和预览。当前对话按[分部位精修与验收](../.agents/skills/portrait-batch-edit/references/portrait-retouch.md)和[皮肤精修判断](../.agents/skills/portrait-batch-edit/references/skin-retouch.md)逐张用 `view_image` 检查预览，在方案的 `photoshop_review` 记录候选。显影后逐张查看全尺寸 PNG，再写本张的最终操作清单。两次用相同的动作结构，只有第二次确认的本机动作会执行。相邻帧帮助辨认固定特征，禁止照抄点位。

按[分龄策略与多人合照](../.agents/skills/portrait-batch-edit/references/age-and-groups.md)区分每个人的修图重点。合照在预览的 `notes` 和全尺寸复核的 `observation` 中都写明每个人的取舍。用 `location` 标明人物编号、方位和部位，例如「S3 后排右侧灰衣 · 画面右眼眉骨下方」。S3 是本张中的人物。减弱或回退时，按当前步骤的位置找到对应的图层名，如 `P1.light`。

| 看图判断 | 写入方案 | 实际处理 |
| --- | --- | --- |
| 已自然，或只需全局曝光、白平衡调整 | `[]`，全局调整留在 Lightroom 项目 | 保留显影图，跳过 Photoshop |
| 局部肤质、色差或脸部光影确需修正，边界可辨 | 每个安全区域一条 `retouch` 和 `skin_retouch` | 仅执行所选的柔肤、局部修色、明暗调整 |
| 可能是痣、雀斑、眼神光，或预览分辨率不足 | 保留，确需复核时写 `check_original` | 不修补，列出复核项 |
| 跨越五官、发际或轮廓，需要复杂重建 | `retouch` 加手工说明 | 保留显影图，列出未执行项 |
| 临时瑕疵或灰尘等干扰清晰可见，周围可准确取样 | 每个点写一条 `retouch` 和 `photoshop_action` | Photoshop 逐点仿制，当前对话检查前后对照 |
| 眼部、唇齿、妆容、光影、头发、衣物和背景有局部问题 | `portrait_detail` | 按选区和功能分别建层 |
| 飞发、干皮、粉块、衣物或背景小杂物，周围纹理连续 | `clone_region` | 从同张同材质取样，分段仿制 |

## 人像细节与分区仿制

`portrait_detail` 使用 `area`、`polygon`、`adjustments`。每个多边形 3～12 个不重复顶点，沿凸边界依次填写。在全尺寸图上从左上角算起，点坐标为 `[x/宽, y/高]`。每张最多 24 块细节和分区仿制选区，合计不超过画面一半。不能与其他选区、点修、取样或保护区相交。单块上限因部位而异。被拒绝时按实际轮廓缩小或列为人工项。

| area | 允许的 adjustments |
| --- | --- |
| `iris` | `light`、`contrast`、`sharpen` |
| `sclera`、`teeth` | 正 `light`、负 `warmth`、`desaturate`。眼白还可用负 `red` |
| `lashes`、`brow` | `sharpen` |
| `face` | `light`，沿受光和阴影分开做 Dodge 与 Burn |
| `lips`、`makeup` | `light`、`red`、`tint`、`warmth`、`desaturate`。妆面还可用 `denoise` |
| `reflection` | `red`、`tint`、`warmth`、`desaturate` |
| `hair`、`clothing` | `light`、`contrast`、`sharpen`、`denoise`。衣物还可用 `desaturate` |
| `background` | 负 `light`、`desaturate`、`denoise`、`blur` |
| `skin` | `denoise` 或 `frequency_low`、`frequency_high` |

明暗和颜色取 ±1～±3，符号同下方皮肤设置。其他均为正 1～3 级。降噪不能同时叠加锐化、模糊或分频。修色三个通道合为一个颜色层。明暗用提亮、压暗曲线处理副本像素，按明度混合。锐化用小半径 USM，降噪用低不透明度灰尘与划痕滤镜，景深只在所选背景内部轻微模糊。

分频仅适用于 `refined`、`commercial` 档的近景。在动作上标 `face_width`，取脸宽像素除以画面短边，范围 0.25～1，实际脸宽至少 480 像素。分离半径按脸宽的 0.8% 取整，限制在 4～24 像素。原图保留完整频段，独立修正层分别施加低频图中不均匀的色块与明暗残差，以及高频纹理残差的反向补偿。高频只处理极小区域，单块不超过画面 0.6%。图层可分别减弱和撤回。

`clone_region` 适用于 `flyaway`、`clothing`、`background`、`lips`、`makeup`。用 `polygon` 标目标，用 `sample` 标同形取样区的中心（对应目标各顶点坐标的算术平均值）。单块至多占画面 1%，平移量至多短边 12%。下面仅示意 `photoshop_action` 结构，不能复制坐标。

```json
{"action":"clone_region","area":"flyaway","polygon":[[0.41,0.26],[0.42,0.26],[0.43,0.30],[0.42,0.30]],"sample":[0.46,0.28]}
```

## 皮肤精修

在 `ai-edit-plan.json` 顶层用 `retouch_strength` 选力度。省略时默认 `natural`。每张按画面写参数，未写的操作不会执行。只有换力度时才需改这个顶层字段，已生成的 Lightroom 显影参数保持不变。

| 力度 | 柔肤层不透明度，按 1、2、3 级 | 每级明暗曲线偏移 | 每级色彩平衡偏移 | 取样修色层不透明度 |
| --- | --- | --- | --- | --- |
| 自然轻修 `natural` | 8%、10%、12% | 2 | 4 | 16% |
| 精致人像 `refined` | 11%、14%、17% | 3 | 6 | 24% |
| 商业精修 `commercial` | 14%、19%、24% | 4 | 8 | 32% |

以下为一个 `photoshop_review` 条目，仅示意结构。坐标不能套用到其他照片。

```json
{
  "decision": "retouch",
  "location": "画面左侧人物受光面的颊部，避开眼下和鼻翼",
  "observation": "同光的邻近皮肤较均匀，这一小块更红，明暗起伏在交付尺寸仍明显。",
  "instruction": "仅在标出的颊部轻减红色、柔化粗糙过渡，避开下睑、唇缘和脸侧碎发。",
  "stop_when": "红斑融入周围皮肤，仍能辨认毛孔和颧骨起伏。",
  "photoshop_action": {
    "action": "skin_retouch",
    "area": "cheek",
    "polygon": [[0.26, 0.42], [0.31, 0.41], [0.32, 0.45], [0.28, 0.47]],
    "adjustments": {"smooth": 1, "red": -1}
  }
}
```

- `area` 可选 `cheek` 面颊、`forehead` 额头、`nose` 鼻部、`chin` 下巴、`under_eye` 眼下、`smile_line` 鼻唇沟、`neck` 颈部、`shoulder` 肩部、`arm` 手臂。眼下与鼻唇沟禁用柔肤。
- `polygon` 沿皮肤内部边界依次写 3～12 个顶点。每点为从左上角计的 `[横坐标 / 图宽, 纵坐标 / 图高]`。只接受不相接的凸多边形，每张最多 12 块，单块最多占画面 8%，合计最多 20%。向内羽化，避开五官、毛发与个人特征。逐人逐张重定坐标。
- `adjustments` 至少选一项。柔肤 `smooth` 取 1～3。其余数值取 ±1、±2、±3，先从最轻的有效调整开始。正 `light` 提亮，负值压光。正 `red` 增红，正 `warmth` 增暖，正 `tint` 增洋红。负值分别往青、蓝、绿方向调。只提亮眼下时可仅填 `{"light": 1}`。
- `match` 接受同张同人、同光线且未修区域的一处归一化坐标。只取周围小块的中位颜色，低不透明度混合，保留目标亮度。可与 `smooth`、`light` 合用，与 `red`、`warmth`、`tint` 互斥。取样混杂、贴边或颜色相差过大时重新核实。跨张协调由当前对话对照同组画面后逐张定参数。
- 同一位置的操作合并。已交由 Photoshop 的局部修正不要再建议手工叠加。照片可同时有独立点修。禁止与 Adobe 整图祛瑕同时指定。选一张确实需要同类精修的照片作该组代表照。

## 邻近取样点修

从显影图左上角计，横向向右、纵向向下。将目标中心和取样中心各自的像素坐标除以画面宽、高，半径除以短边。只使用已核对方向和构图的单张照片，不能从联系表估计点位。取样和修补范围都要远离五官、毛发和材质边界。选择能包住干扰的最小半径，检查皮肤纹理方向和亮度。看不准时省略自动动作。

以下为单个 `photoshop_review` 条目的格式示例。坐标仅用于说明。

```json
{
  "decision": "retouch",
  "location": "画面左侧肩膀外的浅灰墙面",
  "observation": "单个黑点在交付尺寸下仍明显，右侧墙面光照和纹理连续。",
  "instruction": "从右侧墙面取样，只修这个黑点，避开肩线。",
  "stop_when": "黑点消失，墙面没有亮边或重复纹理，肩线保持原样。",
  "photoshop_action": {
    "action": "clone_patch",
    "target": [0.236, 0.612],
    "sample": [0.254, 0.612],
    "radius": 0.003
  }
}
```

每张最多 12 个点，每点一个图层。半径限短边的 0.05% 至 1%，映射到显影图至少 2 像素。取样中心离目标中心至少 2.5 倍半径，至多短边的 10%。程序拒绝靠近图边、相互干扰、比例失配或同时指定整图祛瑕的方案。图层名称沿用复核动作编号。局部建议、手工说明和 `adobe_action` 不触发本机脚本。

## 打样和对照

`$job` 是本次工作目录，`$pythonBin` 指向项目虚拟环境中的 Python。原片、预览、清单和 Lightroom 目录均不作为 Photoshop 写入目标。只做预检时省略 `--confirmed`，返回预估精修张数和方案报告。有皮肤精修时还返回 `retouch_strength`、`skin_photos` 和 `skin_regions`。获得用户对生成代表照的明确确认后才执行下列命令。

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$preview = & $pythonBin -X utf8 -m portrait_edit.cli auto preview --job $job --photoshop --confirmed | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请核对方案和 Lightroom 代表照' }
$run = $preview.run
$scope = @('--job', $job, '--run', $run)
$preview
```

### 显影后逐张定稿

代表照和批量阶段都会返回 `needs_full_size_review`。逐张打开 `photoshop` 中 `state=full_size` 的 `input`，包含候选为空的照片。查看实际显影图与同组参考图。查看器缩放了画面时，用下方命令生成原尺寸裁片。编号后接 1～16 对全图像素中心 X Y。每块最大 1024 × 1024，`box` 为左、上、右、下全图像素坐标，右下不包含在裁片内。用 `view_image` 打开返回的每个 `input` 和已有的 `output`。裁片位置要加回左、上偏移再归一化。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --crop $reviewKey $x $y
```

由当前对话在批次目录新建 UTF-8 JSON 文件，如 `full-size-preview-001.json`，用 `$assessment` 表示其路径。按已查看的照片逐张记录。可分多次提交，每份只包含本轮实际看过的条目。以下为结构示意，替换成当前照片的实际 `review_key`、观察和坐标。

```json
{
  "photos": [{
    "review_key": "替换为该张的64位编号",
    "composition": "头顶留白足够，窗框垂直，人物比例与手肘裁切自然。",
    "tone": "同组侧光，颊部明暗和白衣冷暖与代表照一致。",
    "observation": "全尺寸看皮肤已经自然，只有左侧眼睛下半段虹膜细节略闷。",
    "protect": [[[0.42,0.39],[0.43,0.39],[0.43,0.40],[0.42,0.40]]],
    "references": [{"face":[0.45,0.47],"body":[0.49,0.61]}],
    "photoshop_review": [{
      "decision": "retouch",
      "location": "画面左眼的下方虹膜弧段",
      "observation": "合焦且有纹理，低于相邻弧段的亮度。",
      "instruction": "仅略提暗部，避开瞳孔、眼神光和下眼睑。",
      "stop_when": "纹理可辨，双眼明暗仍服从主光。",
      "photoshop_action": {
        "action": "portrait_detail", "area": "iris",
        "polygon": [[0.42,0.403],[0.43,0.403],[0.429,0.407],[0.421,0.407]],
        "adjustments": {"light": 1}
      }
    }]
  }]
}
```

- 每张必须填写 `review_key`、`composition`、`tone`、`observation`、`photoshop_review`。实际清单完整替换候选，可增加、删除或重定位。请把仍需人工复核的事项也写入。无需操作时用 `[]`。本机复核禁止附带 `adobe_action`，不改 Lightroom 全局方案。
- `protect` 可列出最多 48 个保护区凸多边形，覆盖靠近操作的五官与稳定特征。程序检查选区相交和保护区像素差。`references` 可列出最多 12 对同人同光下的脸与颈、肩或手臂取样点。选在需要监测的肤色区域内。无合适参照时省略并在观察里说明。
- 看过哪些就提交哪些。有效操作会自动调用本机 Photoshop。复核为空时直接保留显影图。没有看图能力时保留待复核状态。

```powershell
$state = & $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --assess $assessment | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请检查全尺寸复核记录' }
$state
```

### 检查分层结果

本机脚本只打开已核对的虚拟副本全尺寸 PNG。点修从底图取样，在独立层上平移至目标。柔肤层在副本上做高反差保留、约三分之一半径的高斯模糊和反相，再以低不透明度线性光混合。修色使用颜色混合模式，明暗使用明度模式曲线。每个功能单独成层，边缘向选区内部羽化。在 PSD 中可单独调节不透明度和可见性。另存分层 PSD 后才合并输出全尺寸 PNG。

程序核对文件、尺寸、图层数、每个目标的像素变化及范围外画面。皮肤检查排除点修区，检查平均亮度方向、色度变化和细节强度。取样修色后色度应更靠近参照。以亮度图和轻度模糊图的平均绝对差估算细节，原有细节足够时，修后与修前比值低于 0.8 则拦截。原图细节过少时禁止采用柔肤结果。该指标也可能包含噪声，仍须看图核验毛孔、肤色、表情和边缘。若 PSD 保留了原 ICC 配置而 PNG 丢失了它，程序按 [PNG 规范](https://www.w3.org/TR/png-3/#11iCCP)补入配置，原样复制压缩像素数据。每次尝试使用独立编号目录，保留中断和未采用的文件。

| 返回状态 | 当前对话接下来的动作 |
| --- | --- |
| `needs_full_size_review` | 继续逐张看 `full_size` 显影图并提交 `--assess`。可同时核验已完成的 `inspect`，不能跳过剩余照片。 |
| `needs_photoshop_check` | 对每个 `inspect` 打开 `input`、`output` 和 `proof`。总览用黄框和 P 编号标出选区，青框标保护区，F/B 标同人的脸与身体参照点。下方原尺寸对照左为显影、右为精修。结合 `skin_checks`、`detail_checks`、`reference_checks` 和同组对照检查全图，逐张登记。 |
| `photoshop_incomplete` | 查看 `failed` 的原因，核对本机环境或点位。处理能继续检查的其他照片，按下节续做或登记保留显影图。 |
| `awaiting_review` | 展示实际代表照、`comparison` 和未执行项。等待用户看过并明确认可本版代表照且确认批量。 |
| `ready_for_export` | 已完成批量和对照。直接执行下方 `auto export`。 |
| `delivered` | 返回成片目录、对照页、分层文件和交付清单。 |

### 自动降强度与分层回退

程序按图层检查可归因的异常，包括亮度方向、局部偏色、纹理损失、锐化过度、边缘突变和高反差仿制重复。提供可比取样时，脸相对身体的亮度差较修前增加超过 5 级，或结合色度减弱估算的变白量超过 9 级，会触发检查。指标是保守筛查，不能判定审美或识别人脸。

可定位的异常自动把对应层从方案强度的 100% 降至 50%，再次异常撤到 0%。每轮都从未修改的显影图重新生成独立 PSD，不叠加上轮结果。其他层的参数不变。所有层撤回则保留显影图。`layers` 记录相对强度，`history` 记录旧目录、原因与变化。主机、文件、色彩配置、保护区和无法定位的边界异常会停止该张并保留现场。

当前对话看图发现不自然时，主动执行下方对应命令。`$key` 是当次 `check_key`，图层名从 `layers` 取。每次减弱或回退后，旧编号失效，须重新打开新图对照。示例中的两行是不同选择。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --reduce $key P1.light --reason '眼下提亮形成亮圈'
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --rollback $key P2.clone --reason '发缘纹理重复'
```

位置错、取样不可靠或误伤特征时直接撤掉该层。需要重定坐标时对 `inspect` 或 `failed` 重新提交该张的完整复核记录。对已经 `accepted` 的照片也可按最新编号降低强度或回退。代表照一旦重修，须重新对照并等待用户认可，已有虚拟副本可复用。检查通过后才用最新编号登记采用。整张无法采用时登记拒绝。相同结论的已检查条目可同时传入多个编号。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --accept $key
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --reject $key
```

这里记录的是 Codex 的逐张质量检查。用户对实际代表照的审片仍须单独进行。

## 批量和续做

用户审片认可并确认批量后执行第一行。对其余每张显影图重复全尺寸复核、按需精修、对照和逐层回退。直至 `ready_for_export` 再执行第二行。如果第一行已返回 `delivered`，无需再次导出。若在 finish 临时指定了用途、长边、格式、质量或目录，export 时一并传入相同选项。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto finish @scope --photoshop --reviewed
& $pythonBin -X utf8 -m portrait_edit.cli auto export @scope
```

- 查看进度用 `auto photoshop @scope`。恢复后先核对 `runs/<run>/photoshop.html` 和记录，禁止仅按编号大小选择批次。「减弱与回退前的版本」可打开旧版 PSD，仅供对照。
- 已认可的照片需要改变方案时，更新对应候选或力度，重新 `validate`。用 `auto photoshop @scope --apply` 进入新版全尺寸复核，或重试已登记的失败动作。只改本机精修可以保留已有 Lightroom 副本。代表照步骤或力度改变后重新试修和审片。已有 Lightroom 批次首次启用本机精修时也用此命令。旧版已交付批次仅换规格可直接 export，旧版继续精修须先用 --apply 升级并复核。
- 本机 Photoshop 不可用、脚本超时或结果异常时保留文件，先检查主机和输出目录。确实无法采用时用 `--reject` 保留显影图并向用户列明原因。不得将失败或跳过计入精修。需要单独另存显影版可用 `auto export @scope --lightroom-only`。
- 导出默认复用已通过对照的精修图，其余照片采用 Lightroom 显影。核对 `delivery.json` 中的 `full_size_count`、`photoshop_count`、`revised_count` 和 `photoshop_states`。逐张 `photoshop.assessment` 保存显影后判断，`applied` 仅列实际采用的动作，`layers` 和 `history` 记录相对强度和回退。手工项 `remaining` 按复核数组中的 P 序号定位。分层文件在本机保存，不放进对外分享的 `photos` 文件夹。
