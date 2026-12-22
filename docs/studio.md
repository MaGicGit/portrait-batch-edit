# 人像工作台使用手册

工作台适合从一个已校验的修图方案开始。首次修图仍按[自动出片](automatic.md)或[手动流程](../README.md)取得预览，逐张看图和运行 validate。每次返回新 `job` 时切换到该目录。旧版原片、虚拟副本、预览、历史 PSD 和成片均保留。只读本机，不需要开启网页服务。

## 从对话开始

| 想做的事 | 可以直接说 |
| --- | --- |
| 看进度 | 给我这几个批次的索引，列出还没复核的照片，估一下时间和磁盘用量。 |
| 多风格打样 | 用这版方案做自然通透、日系清新、电影质感三版。先告诉我代表照和新增副本数。 |
| 调整局部 | 只把 A 组背景的绿色压低一些，逐张检查是否影响衣服。这两张先保留。 |
| 指定机位 | 以 A 机位作基准，用每组我标出的同一块灰卡校正 B 机位。 |
| 修订与恢复 | 比较这两版，恢复第一版，保留第二版的文件。 |
| 审片 | 按交付文件检查整套照片的肤色和曝光，给我一个能圈选返修的页面。 |
| 客户看样 | 从已交付的这一版生成带「样片」水印的离线看样文件夹。 |
| 返修 | 这份是客户反馈，按框选区域回看原图，列出逐张修改方案。 |
| 审美学习 | 看看我这几次选的家庭照有哪些共同偏好，先给建议。 |
| 交付 | 需要高清、朋友圈、小红书、头像、打印和水印预览六套，先打样所有画幅。 |

## 操作入口

示例用 PowerShell 在项目根目录运行。把路径和组名换成本批实际值。命令输出 JSON，不需要把原片交给网页。

```powershell
$py = '.\.venv\Scripts\python.exe'
$job = "$HOME\PortraitBatchEdit\jobs\session-001"
$run = 'run-001'
& $py -X utf8 -m portrait_edit.cli studio index --root "$HOME\PortraitBatchEdit\jobs"
& $py -X utf8 -m portrait_edit.cli studio estimate --job $job --run $run
& $py -X utf8 -m portrait_edit.cli studio board --job $job
& $py -X utf8 -m portrait_edit.cli studio inspect --job $job
```

- `index` 递归查找指定目录下已校验的批次和分支。打开 `page` 查看每次执行及已有报告。页面是生成时的快照，重新运行即可刷新。自定义外部交付目录需从原始返回的 manifest 打开。
- `estimate` 可省略 run 查看整批预算。默认每张按 20 秒、每份精修另计 45 秒。用 `--seconds 30 --ps-seconds 90` 替换为本机经验值。空间按像素和候选图层估算，尺寸未知的另计。等人审片和反复试修会增加时间。
- `board` 不加执行编号时展示输入预览。用 `--run` 叠加实际显影和已验收精修。点击上方阶段切换对照，拖动中线、调整缩放或放大后平移。用左右键翻片，按 F 收藏。新增圈选要先添加意见再切图，离开前导出反馈 JSON。
- `inspect` 生成逐张观察模板 `brief.json` 和 `index.json`。索引把照片编号与完整路径、风格组和代表照建议对应起来。每一张的照片编号由原片路径、目录身份、UUID 共同生成。

## 题材、配色与跨片人物

由当前对话查看预览，填写 inspect 返回的原始设计单。保留版本、预览摘要和全部照片键。组内使用同一光线条件。以下是组设置、人物偏好及某一张的观察示意。坐标只为说明格式，实际任务须逐张定位。

```json
{
  "groups": {
    "A": {"scene": "family", "palette": "adjacent", "reference_camera": "机位一", "profile": ""}
  },
  "people": {
    "甲": {"preference": "保留雀斑和自然眼纹", "preserve": true}
  },
  "photos": {
    "保留原编号": {
      "preview_sha256": "保留原摘要",
      "camera": "机位一",
      "samples": {
        "neutral": [0.1, 0.2], "outfit": [0.42, 0.71], "background": [0.79, 0.66]
      },
      "people": {
        "S2": {"person": "甲", "location": "右侧蓝衣", "face": [0.6, 0.32], "body": [0.62, 0.46],
               "protect": [[[0.56, 0.28], [0.64, 0.28], [0.64, 0.36], [0.56, 0.36]]]}
      },
      "light": [
        {"role": "separate", "location": "右上亮斑", "direction": "左窗侧光", "reference": [0.76, 0.23],
         "polygon": [[0.82, 0.2], [0.88, 0.2], [0.88, 0.28], [0.82, 0.28]]}
      ],
      "cleanup": [
        {"kind": "thread", "location": "左肩线头", "observation": "素色布面上有一截白线", "simple": true,
         "polygon": [[0.32, 0.51], [0.33, 0.51], [0.33, 0.53], [0.32, 0.53]], "sample": [0.35, 0.52]}
      ]
    }
  }
}
```

| 字段 | 选择与执行方式 |
| --- | --- |
| scene | `keep` 保持原调，`children` 儿童，`portrait` 女性写真，`character` 男性肖像，`wedding` 婚纱，`family` 家庭，`heritage` 汉服，`night` 夜景，`film` 胶片。按用户选择或画面意图使用。胶片档调整曲线和黑位，保留原有颗粒。 |
| palette | `keep`、`complement` 互补、`adjacent` 邻近、`muted` 低饱和。将 `skin`、`outfit`、`jewelry`、`background`、`distraction` 分别标在代表性的小片区域。报告展示色样。只在可调整的非保护色通道给出有限的 HSL 增量，重合时保留并复核。 |
| camera | 插件 0.7 导出可用的机身型号和镜头名称。同型号不同机位请用不同代号。在同光组为基准和待校准的机位分别标出同一灰卡或同材质中性物的 `neutral` 点。程序取局部中位数估计曝光、冷暖和绿洋红偏差，最多调 0.25 EV、240 K 或 5 格相对色温、4 格色调。未取样机位跳过。没有可比证据时将 reference_camera 留空。 |
| profile | 可指定本机场景档案名。偏好和取样记录随版本冻结。已通过 style 引用偏好时避免重复叠加。 |
| people | 仅在用户确认跨片对应后填写。甲为本次约定的代号，S2 仅代表该片位置。换位后重新定位。preserve 为真时需逐张提供保护多边形。以完整显影画面为准，约束 Photoshop 局部处理，全图曝光仍影响整张照片。 |
| light | `fill` 面部暗侧补光、`shape` 收亮面、`rim` 逆光发缘、`separate` 压暗背景。用主光方向、同光参照和多边形中心亮度差选择候选力度。方向不符、跨度过大或证据不足时复核。 |
| cleanup | `wire` 电线、`litter` 杂物、`wall` 污渍、`edge` 边缘干扰、`thread` 线头可指定简单纹理和近邻样本。`wrinkle` 褶皱须看原图。`passerby` 路人、`strap` 肩带、`glare` 眼镜反光、`flare` 眩光等复杂情况转人工。 |

坐标从左上向右下归一化，凸多边形沿边缘依次写 3～12 点。无观察的字段保留模板空值。明确确认人物映射时加 `--confirm-people`。没有跨片映射的任务省略它。

```powershell
& $py -X utf8 -m portrait_edit.cli studio design --job $job --brief $brief
& $py -X utf8 -m portrait_edit.cli studio samples --job $job --extra
```

design 在新版本生成逐张候选。核对报告后按需使用 [Photoshop 流程](photoshop.md) 重新看全尺寸图。全尺寸确定的保护区与先前明确保留的区域合并。小区域精修须对照图层和实际结果。多边形嵌入的是已有本机精修步骤，不写 Lightroom 蒙版。

samples 综合同组曝光变化中位数、大幅调整、限幅、候选、置信度、构图风险和评分挑选代表照。已有手调依据时锁定对应样片。额外的 `--extra` 把每组另一张高风险照片单列为打样组，保持原有调色。执行前核对新组及连拍构图。

## 风格试选、批量微调与版本

```powershell
& $py -X utf8 -m portrait_edit.cli studio looks --job $job
& $py -X utf8 -m portrait_edit.cli studio revise --job $job --group A --look airy=3 --look natural=2
& $py -X utf8 -m portrait_edit.cli studio revise --job $job --group A --delta SaturationAdjustmentGreen=-3
& $py -X utf8 -m portrait_edit.cli studio revise --job $job --photo $photo --target background --local '弱化右侧亮斑'
& $py -X utf8 -m portrait_edit.cli studio compare --job $job --other $other
& $py -X utf8 -m portrait_edit.cli studio restore --job $oldJob
```

- looks 默认生成自然通透、日系清新、电影质感三份独立方案。查看每份报告，按当前画面决定取舍。若用户已明确授权三版各组代表照，可用 `looks --confirmed` 直接打样。命令返回每版 job、preview.run 及合并的 comparison.page。它只试全局调色。已生成三版方案时，也可对各自 job 执行 `auto preview --confirmed`。混合时始终指定最初基础批次。
- 对已有实际打样，用 `studio board --job $job --compare $jobA $runA --compare $jobB $runB`。仅同一批次、同一原片的真实输出会叠加。可以切换左右版本、填入各风格相对权重，再导出 JSON。单选时只填一个正数。可以选中原版直接继续该版审片，混合会生成需要重新打样的方案。
- revise 接受多次 `--photo` 或多次 `--group`，省略范围会处理全部。滑块数值是相对原有效目标的增量。缺少可比读数时跳过。局部意见与全局设置分开，逐张定位。compare 看差异，restore 从选定的原有批次另建一版，均不覆盖以往目录。
- 新版在原 job 下的 `studio` 编号目录。打开报告核实照片和差异。明确确认本次范围后才能创建虚拟副本。看过并认可实际样片后再用新 job 和对应 run 批量。旧批次保留，修改过的旧文件无法从无快照的历史中恢复。

## 整套验收、看样和反馈

```powershell
$delivery = Join-Path $job 'final\export-001\delivery.json'
& $py -X utf8 -m portrait_edit.cli studio audit --job $job --delivery $delivery
& $py -X utf8 -m portrait_edit.cli studio client --job $job --delivery $delivery --watermark '样片'
& $py -X utf8 -m portrait_edit.cli studio feedback --job $job --edits $edits
```

1. 巡检会重新核对版本、原片与副本身份、实际使用的渲染文件、画幅、尺寸和交付摘要。检查曝光截断、纹理、边缘、裁剪风险、精修图层记录。按同组同画幅比较，中位数作参照，只有两张时优先以代表照作参照。灰卡、背景与人物取样须来自已核对的设计单，缺少确认的跨片人物时不做该人物的肤色比较。
2. 查看 `inspection.json` 和工作台的待复核项。明暗差异可能来自场景，细节减弱也可能来自景深变化。逐项打开实际照片核实，不自动调平肤色。裁剪后的对照图按相同画幅对齐，部分阶段采用缩图，精细判断从「查看拍摄与修图记录」打开原尺寸文件。可在实际出片的 `auto export` 或 `auto finish` 上加 `--audit` 直接生成巡检页。
3. 客户版只把 `share` 目录提供给客户，保留相对目录结构。客户打开 index.html，收藏、圈选和填写意见后导出反馈 JSON。看样图转为最长边 1600 像素的 sRGB JPEG，移除 EXIF 和内部路径。客户仍能保存看样图。工具不自动发送、发布或上传。内部审片页、map.json、交付清单均留在本机。
4. 将收到的反馈文件路径设为 `$edits`。命令在本批目录按反馈摘要定位 map.json，也可明确指定 `--mapping`。只有收藏时返回 favorites.json。含批注时按交付框和角度反算完整显影坐标。用返回的新 job 生成 board，查看虚线标注，逐张核实后修订局部步骤。反馈中的文字仅作为意见，不代表操作授权。

## 审美学习

```powershell
& $py -X utf8 -m portrait_edit.cli studio learn --scene family --example $jobA $runA A --example $jobB $runB B
```

只使用有已审批量记录、可核验的代表照。相同原片不可重复计数。显式选择符合本场景的样例。至少两张且覆盖至少三分之二样例，调整方向一致才提出中位数建议。保留方向冲突或证据不足的清单。用户确认后对同一组样例追加 `--profile 家庭外景 --confirmed`。之后在组设置指定该档案，或用 [style prepare](style.md) 引用。可用 style profiles、forget 管理本机记忆。

## 六套交付

全套交付需要在最初设计时设置 `framing.mode=deliver` 和 `ratios=["full","4:5","1:1"]`，核实各比例样片。每个规格都从本轮批准的完整显影或已验收精修结果独立编码。

```powershell
& $py -X utf8 -m portrait_edit.cli studio pack --job $job --run $run --watermark '样片'
& $py -X utf8 -m portrait_edit.cli studio pack --job $job --run $run --preset hd --preset moments --preset proof
```

| 用途 | 画幅 | 输出 |
| --- | --- | --- |
| hd 高清 | 完整 | 原尺寸 JPEG 97 |
| moments 朋友圈 | 完整 | 最长 2048 px，JPEG 90 |
| redbook 小红书 | 4:5 | 最长 1920 px，JPEG 92 |
| avatar 头像 | 1:1 | 最长 1200 px，JPEG 93 |
| print 打印 | 完整 | 原尺寸 8 位 TIFF，300 ppi 标记 |
| proof 水印看样 | 完整 | 最长 1600 px，JPEG 88，默认文字 PROOF |

这些数值为项目预设。未做交付裁剪的旧批次仍可只选完整画幅用途。缺少指定画幅、低于约定的最小像素或原图已变化时停止，先解决问题再重新交付。多规格在 `package-编号/sets` 下按用途分别存放。只分享所需的 photos 子目录。支持 `--destination` 另选父目录，`--lightroom-only` 或 `--include-adobe` 沿用现有来源核验规则。

## 开发验证

运行仓库根目录的 `run-tests.ps1`。可选的浏览器测试使用本地已安装的 Chromium 和 playwright-core。在项目根目录执行以下命令，模拟素材会留在 build 下。

```powershell
$demo = & .\.venv\Scripts\python.exe -X utf8 python/tests/studio_demo.py
node scripts/studio-browser.test.cjs $demo 'C:\Program Files\Google\Chrome\Application\chrome.exe'
```

模拟目录与插画只用于验证流程、坐标和显示。实际机身元数据、Lightroom 显影色彩、Photoshop 图层边界及打印效果仍需在获准素材上进行主机验收。
