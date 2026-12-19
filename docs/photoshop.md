# 由当前 Codex 对话判断并自动点修

用户只需告诉 Codex 照片范围和交付要求，确认创建虚拟副本，再看实际代表照、确认是否批量。下列命令供当前对话执行。需要 Windows、Lightroom Classic 项目插件，以及在有点修任务时可用的 Photoshop 桌面版。照片留在本机，不调用 Adobe 云端连接器。

## 逐张看图

按[自动出片](automatic.md)准备联系表和预览。逐张用 `view_image` 看实际画面，按[人像修图手册](../.agents/skills/portrait-batch-edit/references/portrait-details.md)比较整图和局部。相邻帧可以帮助识别稳定的个人特征。对每张照片写入 `photoshop_review`，在 `notes` 或每条建议的 `observation` 说明理由。不要用星级或分组推定是否需要精修。

| 看图判断 | 写入方案 | 实际处理 |
| --- | --- | --- |
| 已自然，或只需调整曝光、白平衡、局部明暗 | `[]`，色调调整留在 Lightroom 项目 | 保留显影图，跳过 Photoshop |
| 可能是痣、雀斑、眼神光，或预览分辨率不足 | 保留，确需复核时写 `check_original` | 不修补，列出复核项 |
| 跨越五官、发际或轮廓，需要复杂重建 | `retouch` 加手工说明 | 保留显影图，列出未执行项 |
| 临时瑕疵或灰尘等干扰清晰可见，周围可准确取样 | 每个点写一条 `retouch` 和 `photoshop_action` | Photoshop 逐点仿制，当前对话检查前后对照 |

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

`$job` 是本次工作目录，`$pythonBin` 指向项目虚拟环境中的 Python。原片、预览、清单和 Lightroom 目录均不作为 Photoshop 写入目标。只做预检时省略 `--confirmed`，返回预估需要点修的张数和方案报告。获得用户对生成代表照的明确确认后才执行下列命令。

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$preview = & $pythonBin -X utf8 -m portrait_edit.cli auto preview --job $job --photoshop --confirmed | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请核对方案和 Lightroom 代表照' }
$run = $preview.run
$scope = @('--job', $job, '--run', $run)
$preview
```

本机脚本只打开已核对的虚拟副本全尺寸 PNG。从底图取样，羽化后在独立层上平移到对应点位，另存分层 PSD 和全尺寸 PNG。程序核对文件、尺寸、图层数、每个目标的像素变化及修补范围外的画面。若 PSD 保留了原 ICC 配置而 PNG 丢失了它，程序按 [PNG 规范](https://www.w3.org/TR/png-3/#11iCCP)补入配置，原样复制压缩像素数据。每次尝试使用独立编号目录，保留中断和未采用的文件。

| 返回状态 | 当前对话接下来的动作 |
| --- | --- |
| `needs_photoshop_check` | 对 `photoshop` 中每个 `state=inspect` 的条目，打开 `input`、`output` 和 `proof`。局部对照左为显影、右为点修，每行对应一个修补点。检查下方标准，登记通过或不采用。 |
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

用户审片认可并确认批量后执行第一行。只会对本次其余照片中有明确点位的项目启动 Photoshop。返回待对照时按上表处理，直至 `ready_for_export` 再执行第二行。如果第一行已返回 `delivered`，无需再次导出。若在 finish 临时指定了格式、质量或目录，export 时一并传入相同选项。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli auto finish @scope --photoshop --reviewed
& $pythonBin -X utf8 -m portrait_edit.cli auto export @scope
```

- 查看进度用 `auto photoshop @scope`。恢复后先核对 `runs/<run>/photoshop.html` 和记录，禁止仅按编号大小选择批次。
- 点位不合适时更新对应方案并重新 `validate`。用 `auto photoshop @scope --apply` 执行新动作或重试已知失败。只改点修保留已有 Lightroom 副本。代表照步骤改变后重新审片。已有 Lightroom 批次首次启用点修时也用此命令，先试代表照，再经审片运行 finish。
- 本机 Photoshop 不可用、脚本超时或结果异常时保留文件，先检查主机和输出目录。确实无法采用时用 `--reject` 保留显影图并向用户列明原因。不得将失败或跳过计入精修。需要单独另存显影版可用 `auto export @scope --lightroom-only`。
- 导出默认复用已通过对照的点修图，其余照片采用 Lightroom 显影。核对 `delivery.json` 中的 `photoshop_count`、`photoshop_states` 和逐张 `photoshop` 字段。未执行的其他步骤在 `remaining`，按步骤单编号查阅。分层文件在本机保存，不放进对外分享的 `photos` 文件夹。
