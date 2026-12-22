# 重新构图与审片

在当前对话按原片完整路径打开单张预览，联系表只用于分组。Python 用已给出的锚点和矩形求解裁剪框，不识别人脸、不推断人体位置。方案、预览和手调文件都不构成创建副本、批量或记忆授权。

## 入口与默认值

- 新批次沿用主技能的选片、导出、分组、参考图和手动确认流程。仅处理构图时每张 `global_settings: {}`、`local_adjustments: []`、`photoshop_review: []`，只走自动显影路线，省略 `--photoshop`。已有精修任务保持原路线。无需补拍或虚构缺失的景别。
- 普通新方案用 `suggest`，报告显示建议，交付完整画面。用户明确要求实际重裁、校平或多比例成片时用 `deliver`。用户只看方案时停在 `validate`。指定不动构图、旧批次换格式时不新加构图。社交和打印用途本身不改变画幅。
- 比例按宽比高书写。`original` 保持当前宽高比并允许优化取景，`full` 原样保留当前完整显影画面。支持 `3:2`、`2:3`、`4:3`、`3:4`、`4:5`、`1:1`、`9:16`、`16:9`、`2.39:1` 及 1:10～10:1 自定义比例，每批最多 16 种。未指定比例用 `["original"]`。同时需要未裁剪版时加 `"full"`。各比例均从完整画面求解。
- 自动取景默认保守。风格可在批次或单张指定 `auto` 智能、`natural` 自然纪实、`classic` 经典人像、`emotion` 情绪特写、`environment` 环境叙事、`cinema` 电影感、`minimal` 极简、`editorial` 杂志、`children` 儿童写真。单张优先。风格只引导取景，不能越过保护区或代替实际看图。
- 仅有普通 JPEG 文件夹，可用 `scan` + `sheets` + `validate` 生成审阅报告。实际自动交付需 Lightroom 完整身份，通过已确认的虚拟副本取得渲染图。不可直接处理原片或修改目录。

## 写入原始方案

在 `ai-edit-plan.json` 顶层加入下列 `framing`。数值按任务确定，示例中的画幅、像素与编排均可更换。可省略所有可选项。

```json
{
  "framing": {
    "mode": "deliver",
    "ratios": ["original", "4:5"],
    "style": "auto",
    "sync_strength": 0.8,
    "min_area": 0.5,
    "min_short_edge": 1080,
    "sequence": ["environment", "full", "interaction", "half", "close", "detail"]
  }
}
```

每张 `photos[]` 分别写自己的 `framing`。下例只展示一张照片的新增字段。禁止照抄样例的坐标。

```json
{
  "framing": {
    "shot": "interaction", "series": "草地牵手", "style": "children",
    "reason": "孩子向右看。保留牵手、鞋尖和右侧空间，试收左边的路人。",
    "anchor": [0.46, 0.32], "lead": "right",
    "guide": {"axis": "horizontal", "start": [0.08, 0.51], "end": [0.92, 0.52]},
    "edges": [{"label": "左缘路人", "box": [0, 0.45, 0.032, 0.86]}],
    "subjects": [
      {"id": "P1 左", "box": [0.19, 0.14, 0.53, 0.88],
       "protect": [{"label": "头部和发饰", "box": [0.24, 0.14, 0.39, 0.34]},
                   {"label": "牵手", "box": [0.44, 0.48, 0.53, 0.55]},
                   {"label": "鞋尖", "box": [0.2, 0.82, 0.41, 0.88]}],
       "caution": [{"label": "左肘", "box": [0.19, 0.4, 0.23, 0.47]}]},
      {"id": "P2 右", "box": [0.48, 0.28, 0.76, 0.87],
       "protect": [{"label": "头部", "box": [0.56, 0.28, 0.72, 0.45]},
                   {"label": "手指", "box": [0.48, 0.48, 0.53, 0.55]},
                   {"label": "双脚", "box": [0.54, 0.8, 0.75, 0.87]}]}
    ]
  }
}
```

### 标注规则

1. 以已正确显示方向的整张预览为准。左上为 (0,0)，右下为 (1,1)，点用 `[x,y]`，矩形用 `[左,上,右,下]`。原片已有的 Lightroom 裁切会被继承。不能恢复画面外的内容。主体位置或人物边界看不清时先获取更清晰的预览，不得编造标注。
2. 必填 `shot`、`reason`、`anchor` 和非空 `subjects`。景别取 `environment` 环境、`full` 全身、`half` 半身、`close` 特写、`interaction` 互动、`detail` 细节之一。视觉中心优先用双眼中点、多人视线中心或动作交汇点。交代保留理由和可去除的内容。无需裁剪时写 `preserve: true`，有意倾斜可只设 `guide.axis: intentional` 并提供端点，也可省略参照线。
3. 合照每个人都有独立的 `id`、可见人物范围 `box` 和至少一个具名 `protect` 区，编号和方位沿用逐人精修记录。强保护涵盖五官、下巴、手指、脚尖、头饰、服装轮廓及重要互动，必须完整保留。宠物、道具、倒影、留字区等可列入相关人物的保护区。没有人脸的细节照用主体编号和关键细节。对不宜穿过的手腕、膝肘、脚踝等用 `caution`，可以整体在框外，不能被切穿。为有意切额的特写留足眉眼空间。不把画面外不可见的部位算作新裁剪。
4. `lead` 取 `left/right/up/down/none`。结合侧脸、奔跑、跳跃和人物间视线留白。标注 `edges` 供求解器避开边缘杂物、亮点、路人。保留有叙事作用的背景，无法移出的干扰留作局部建议。只用可信的地平线、门窗等给 `guide` 两端和 `horizontal` 或 `vertical`。参照线太短或偏角超过 5° 时保留原倾角。透视汇聚、斜坡不能直接当作水平偏差。
5. 同一个光线组内，只给同场景、同主体且适宜统一的照片相同的 `series`。再按 `shot` 和比例拆分。优先用该组代表照，否则用清单顺序首张可用照片。传递视觉中心和人物联合高度占比，反向运动时镜像留白，逐张重算。同步权重 `sync_strength` 为 0～1，不统一时省略 `series` 或设权重 0。核对头顶、眼位、人物大小和方向，不为一致性牺牲动作。
6. `sequence` 是整套景别顺序，依次轮取现有照片，同景别按清单顺序，余片全部保留。`frame_sequence` 给出可用景别、建议相册顺序和缺项。按用户的故事线调整，可重复某种景别。只作为编排建议，不替换选片或强行将远景裁成特写。

### 特色背景保护

每张先判断人物和场景是否缺一不可。山脊、建筑轮廓、花海、窗影、倒影或独特的色彩层次值得保留时，无论人物景别如何都优先保住环境。在 `reason` 指出哪些内容构成这张照片的特点。环境本身就是构图重点时可用 `shot: "environment"`，半身照也可以独立保护背景。

- 完整画面最合适时用 `preserve: true`。无法可靠标注边界时优先保留。明确要求的其他画幅若会被略过，须逐项告知并确认取舍。
- 允许轻微校平或修边时，在这张的 `framing` 增加 `background_protect`。逐块圈出不可缺的景物，建议连同必要的呼吸空间一起标出。示意字段为 `"background_protect": [{"label":"右侧拱门与尽头的光","box":[0.68,0.08,0.96,0.86]}]`。仅使用实际看图得到的坐标。不要同时把它标成 `edges` 或背景清理对象。
- 标记后本片至少保留 90% 面积，沿用更严格的批次下限。每个紫色框必须完整保留。参考图、连拍、手动框、校平和所有交付比例均受限。不要为了人物放大而强行匹配。画幅冲突时列明被切的景物或面积，优先建议原比例完整画面。先解决冲突再交付，不能静默丢片。
- 以镜头校正、变换后的实际副本为准，比较边缘景物、人物比例和地平线。校正后位置可能偏移，不能只凭标注坐标判定已通过。按需修订方案再打样。

### 参考图与记忆

按项目 `docs/style.md` 冻结输入并打开每个 R 编号。照常填写 `style.observations` 和各片 `style_match`。只借构图时全局风格 `delta` 为空对象且调色 `memory_weight` 为 0。在批次 `framing.references` 按编号记录测量值，如 `{"R1":{"x":0.42,"y":0.34,"height":0.78}}`。x、y 是目标画面中视觉中心的位置，height 是所有入选主体联合外框高度除以画面高。按每张可见内容选择 `framing.reference: "R1"`，在 `reason` 说明取舍。环境和动作差异太大时放弃匹配。

用户明确要求保存已认可的代表照构图才运行以下命令。文字偏好沿用 `style remember --note`，查看、修改和忘记沿用原档案流程。

```powershell
& $pythonBin -X utf8 -m portrait_edit.cli style remember --job $job --run $run --group A --framing '4:5' --profile '默认' --confirmed
```

数值记忆仅保存该景别、画幅的中心和高度占比以及来源摘要。下次使用 `style prepare --preferences` 或 `auto start --preferences` 冻结档案后，按需在每张 `framing.memory_weight` 写 0～1，按同景别同画幅中位数混合。档案未含构图记忆时省略此字段。不要把认可样片、确认出片或导入文件视为保存偏好的许可。

## 看报告和改框

运行主技能的 `validate`。先打开 `output/report.html` 的「重新构图」，核对左右对照、备选构图、保护区、网格和整组景别。非交互查看时核对 `output/normalized-plan.json` 各片的 `frame_plan.variants` 中 `selected`、`alternatives`、`blocked` 及 `notes`。备选含强保护冲突时不得采用。

- 面积保留 ≥85% 为轻微优化，70%～85% 为常规，50%～70% 逐项复核细节、噪点与用途。低于 `min_area`（默认 0.5，只可上调）禁止交付。需要指定打印尺寸时按像素密度换算 `min_short_edge` 和 `min_long_edge`，注意输出缩放后的像素下限。预览尺寸为估算值，使用显影图复核。无法兼顾的比例要说明原因，改框、保留原图或经用户同意略过具体比例。禁止强行放大、补边或静默丢片。
- 手动调整可拖动或用方向键移动、缩放、校平、切换候选或撤销。原比例支持保留原图，其他比例可单独略过。全部略过时保留完整画面。对有 `series` 的代表照可选同步。点击「导出手调方案」后使用报告对应的原批次执行下列命令。输入文件严格核对审阅版本、完整路径和 UUID。不要点错同名照片。
- 返回 `needs_framing_changes` 时先修正风险，`needs_visual_review` 时检查新方案。以下命令不会创建虚拟副本。未导出的浏览器改动会随刷新消失。

```powershell
$edited = & $pythonBin -X utf8 -m portrait_edit.cli frame import --job $job --edits $edits | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '手调构图导入失败' }
$job = $edited.job
```

直接修订原始 JSON 时使用单张 `framing.overrides`，例如 `{"4:5":{"center":[0.48,0.5],"scale":0.93,"angle":-0.5,"sync":true}}`。角度顺时针为正，限 ±5°。中心相对绕画面中心旋转后的同尺寸画布，比例锁定，scale 是该目标宽高比最大内接框的边长倍数。仅有连拍组的代表照允许 `sync:true`。保留或略过用 `{"keep":true}`。不要编辑派生结果或将裁剪键放进显影滑块或局部蒙版。

### 同步 Lightroom 中手调的构图

```powershell
$sync = & $pythonBin -X utf8 -m portrait_edit.cli style sync --job $job --run $run --group A --framing | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw '请核对手调副本和原版打样' }
$job = $sync.job
```

使用项目插件。手动菜单创建的代表照省略 `--run`。按实际组传 `--group`，可重复。默认只取构图，需要同时同步指定滑块才附加 `--slider`。返回 `needs_framing_observation` 后，用当前对话打开每组 `samples` 下的原始打样（如有）、手调 `render_path`、对应预览和全部同组图。按真实样片在新方案的代表照填 `framing.hand_target`，如 `{"4:5":{"x":0.43,"y":0.35,"height":0.81}}`，并指定相同 `series`。目标比例需在批次中，移除该比例冲突的手调框或保留标记。缺少构图观察时先补齐全批。该方式按构图意图近似匹配，仍需对照核验。禁止直接复制未知的 Lightroom 参数。

## 打样、复核、交付

1. 先校验报告。自动模式用不带确认的 `auto preview` 查看 `framing.blocked`、`review`、`omitted`。交付构图必须使用自动路线，CSV 菜单只负责 Lightroom 滑块。创建代表照前取得明确授权。
2. 依主流程执行打样。逐一打开最新 `framing_proofs` 中每个 UUID 的各比例 `path`，与原显影图和用户的参考图对照。样片长边至多 1600 px，`spec.size` 表示缩放前实际裁剪像素。Photoshop 的 `input`、`--crop` 细节、蒙版、仿制、PSD 全部使用完整显影画面。验收、减弱或回退后用最新样片审片，向用户展示实际代表照及各比例，说明略过、保留及需复核项。等待用户明确认可本版并确认批量。
3. 按项目 `docs/automatic.md` 完成 `auto finish --reviewed`，本机精修继续按 `docs/photoshop.md` 全尺寸复核与导出。逐张检查实际输出。交付时分别报告 `photo_count` 原片数、`file_count` 成片数、略过比例、目录和清单。每个版本从已核验完整渲染独立裁剪，再缩放、锐化、编码。显影图、分层 PSD 和旧版本保留。交付构图、输入画幅或代表照变化后重新校验、获准打样、审片。不可沿用旧认可。
