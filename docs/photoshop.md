# 本机 Photoshop 人像精修

用户只需告诉 Codex 照片范围和交付要求，确认创建虚拟副本，再看实际代表照、确认是否批量。默认自然轻修。用户也可以指定「精致人像」「商业精修」「只用 Lightroom」。下列命令供当前对话执行。需要 Windows、Lightroom Classic 项目插件，以及在有精修任务时可用的 Photoshop 桌面版。照片留在本机，不调用 Adobe 云端连接器。

## 逐张看图

按[自动出片](automatic.md)准备联系表和预览。逐张用 `view_image` 看实际画面，按[皮肤精修判断](../.agents/skills/portrait-batch-edit/references/skin-retouch.md)和[人像修图手册](../.agents/skills/portrait-batch-edit/references/portrait-details.md)比较整图和局部。相邻帧可以帮助识别稳定的个人特征。对每张照片写入 `photoshop_review`，在 `notes` 或每条建议的 `observation` 说明理由。不要用星级或分组推定是否需要精修。

| 看图判断 | 写入方案 | 实际处理 |
| --- | --- | --- |
| 已自然，或只需全局曝光、白平衡调整 | `[]`，全局调整留在 Lightroom 项目 | 保留显影图，跳过 Photoshop |
| 局部肤质、色差或脸部光影确需修正，边界可辨 | 每个安全区域一条 `retouch` 和 `skin_retouch` | 仅执行所选的柔肤、局部修色、明暗调整 |
| 可能是痣、雀斑、眼神光，或预览分辨率不足 | 保留，确需复核时写 `check_original` | 不修补，列出复核项 |
| 跨越五官、发际或轮廓，需要复杂重建 | `retouch` 加手工说明 | 保留显影图，列出未执行项 |
| 临时瑕疵或灰尘等干扰清晰可见，周围可准确取样 | 每个点写一条 `retouch` 和 `photoshop_action` | Photoshop 逐点仿制，当前对话检查前后对照 |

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

从预览左上角计，横向向右、纵向向下。将目标中心和取样中心各自的像素坐标除以画面宽、高，半径除以短边。只使用已核对方向和构图的单张照片，不能从联系表估计点位。取样和修补范围都要远离五官、毛发和材质边界。选择能包住干扰的最小半径，检查皮肤纹理方向和亮度。看不准时省略自动动作。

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

每张最多 12 个点，每点一个图层。半径限短边的 0.05% 至 1%，映射到显影图至少 2 像素。取样中心离目标中心至少 2.5 倍半径，至多短边的 10%。程序拒绝靠近图边、相互干扰、比例失配或同时指定整图祛瑕的方案。图层名称按点修顺序编号。局部建议、手工说明和 `adobe_action` 不触发本机脚本。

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

本机脚本只打开已核对的虚拟副本全尺寸 PNG。点修从底图取样，在独立层上平移至目标。柔肤层在副本上做高反差保留、约三分之一半径的高斯模糊和反相，再以低不透明度线性光混合。修色使用颜色混合模式，明暗使用明度模式曲线。每个功能单独成层，边缘向选区内部羽化。在 PSD 中可单独调节不透明度和可见性。另存分层 PSD 后才合并输出全尺寸 PNG。

程序核对文件、尺寸、图层数、每个目标的像素变化及范围外画面。皮肤检查排除点修区，检查平均亮度方向、色度变化和细节强度。取样修色后色度应更靠近参照。以亮度图和轻度模糊图的平均绝对差估算细节，原有细节足够时，修后与修前比值低于 0.8 则拦截。原图细节过少时禁止采用柔肤结果。该指标也可能包含噪声，仍须看图核验毛孔、肤色、表情和边缘。若 PSD 保留了原 ICC 配置而 PNG 丢失了它，程序按 [PNG 规范](https://www.w3.org/TR/png-3/#11iCCP)补入配置，原样复制压缩像素数据。每次尝试使用独立编号目录，保留中断和未采用的文件。

| 返回状态 | 当前对话接下来的动作 |
| --- | --- |
| `needs_photoshop_check` | 对 `photoshop` 中每个 `state=inspect` 的条目，打开 `input`、`output` 和 `proof`。有皮肤精修时，顶部总览用黄色边框和编号标出皮肤选区。下方原尺寸对照左为显影、右为精修，先列修补点，再列皮肤区中心。结合 `skin_checks` 和同组肤色对照检查全图，逐张登记。 |
| `photoshop_incomplete` | 查看 `failed` 的原因，核对本机环境或点位。处理能继续检查的其他照片，按下节续做或登记保留显影图。 |
| `awaiting_review` | 展示实际代表照、`comparison` 和未执行项。等待用户看过并明确认可本版代表照且确认批量。 |
| `ready_for_export` | 已完成批量和对照。直接执行下方 `auto export`。 |
| `delivered` | 返回成片目录、对照页、分层文件和交付清单。 |

对照时逐点检查原来的干扰是否确实减弱。出现重复纹理、亮暗接缝、误修个人特征、偏色、位置偏移或仍无法判断时不采用这张的修后图。不要一次性认可未经看图的队列。以下命令的 `$key` 来自当次结果的 `check_key`，按实际观察二选一。相同结论的已检查条目可同时传入多个编号。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --accept $key
& $pythonBin -X utf8 -m portrait_edit.cli auto photoshop @scope --reject $key
```

这里记录的是 Codex 的逐张质量检查。用户对实际代表照的审片仍须单独进行。

## 批量和续做

用户审片认可并确认批量后执行第一行。只会对本次其余照片中有明确修补点或皮肤选区的项目启动 Photoshop。返回待对照时按上表处理，直至 `ready_for_export` 再执行第二行。如果第一行已返回 `delivered`，无需再次导出。若在 finish 临时指定了格式、质量或目录，export 时一并传入相同选项。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto finish @scope --photoshop --reviewed
& $pythonBin -X utf8 -m portrait_edit.cli auto export @scope
```

- 查看进度用 `auto photoshop @scope`。恢复后先核对 `runs/<run>/photoshop.html` 和记录，禁止仅按编号大小选择批次。
- 点位、选区或力度不合适时更新对应方案并重新 `validate`。用 `auto photoshop @scope --apply` 执行新动作或重试已知失败。只改本机精修可以保留已有 Lightroom 副本。代表照步骤或力度改变后重新试修和审片。已有 Lightroom 批次首次启用本机精修时也用此命令，先试代表照，再经审片运行 finish。
- 本机 Photoshop 不可用、脚本超时或结果异常时保留文件，先检查主机和输出目录。确实无法采用时用 `--reject` 保留显影图并向用户列明原因。不得将失败或跳过计入精修。需要单独另存显影版可用 `auto export @scope --lightroom-only`。
- 导出默认复用已通过对照的精修图，其余照片采用 Lightroom 显影。核对 `delivery.json` 中的 `photoshop_count`、其中的 `skin_count`、`photoshop_states` 和逐张 `photoshop` 字段。未执行的其他步骤在 `remaining`，按步骤单编号查阅。分层文件在本机保存，不放进对外分享的 `photos` 文件夹。
