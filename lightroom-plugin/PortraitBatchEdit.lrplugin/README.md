# Portrait Batch Edit 插件

从仓库根目录运行 `.\scripts\install-lightroom-plugin.ps1` 安装，也可在 Lightroom Classic 增效工具管理器中添加本目录。插件声明最低 SDK 11.0。

- 在 Codex 中调用 `$portrait-batch-edit` 并指定当前选区或已导入的原片文件夹，插件会将 JPEG 预览与 `lightroom-manifest.csv` 写入本批工作目录。按文件夹导出包含子目录里的原片。
- 从 0.5 版起，Codex 也可以按[选片星级](../../docs/culling-rating-design.md)请求导出。插件按完整路径逐张核对，原片缺失、离线、重复或匹配到视频和虚拟副本时，在请求预览前停止。原片无须在图库选中，也无须同步 XMP。保留批次里的 `selection.json` 供续做核对。
- 在 Lightroom 图库的 Plug-in Extras 菜单使用 `Export Selected Previews` 可手工导出选区并选择工作目录。
- 0.8 版逐张读取机身、镜头和两个镜头开关。新 CSV 强制 `AutoLateralCA=1`、`LensProfileEnable=1`、`LensProfileSetup=LensDefaults`。沿用 Adobe 自带的「镜头 + 色差校正」预设语义，由各虚拟副本独立匹配。禁止从方案传入镜头配置文件名。仅同步手调可读取旧 CSV，新显影先重新校验并打样。
- 镜头校正回读会区分普通配置、内置配置及需复核项。手动菜单在结果中提示，自动模式会在 `copy-manifest.csv` 写入 `lens_status` 和 `lens_detail`。两个开关都明确被拒绝且未报告内置配置时，不登记完成，可排查后继续。未确认匹配时检查 Lightroom 的「镜头校正」面板，特别是机内处理过的 JPEG。
- 从 0.7 版起，预览清单另带可用的机身型号和镜头名称，供[工作台](../../docs/studio.md)区分拍摄机位。缺失时可在设计单指定本批机位代号。
- 从 0.6 版起，代表照创建成功时记录滑块实际读数。手动修改后，Codex 可通过 `style sync` 读取前后差异并导出代表照 PNG。插件按原版 CSV、目录、母片与副本身份定位，无需重新选片。此操作不创建副本、不写显影、不批准批量。旧版副本只能估算初始读数。见[手调同步](../../docs/style.md)。
- `Apply Plan to Virtual Copies` 接受 `preview-plan.csv` 和 `apply-plan.csv`，两份文件须位于同一目录。预览只创建每组代表照；用户认可后，批量入口续做该版本其余照片。同名副本的创建、进度和错误都会在 Lightroom 中显示。

局部精修建议保存在 Python 生成的 HTML 报告与 CSV 中。

0.4 版支持 `adobe preview` 和 `adobe batch` 的本机请求。两者均通过 `CopyPlan.lua` 检查计划并显示确认框。`CopyExport.lua` 仅导出核对完成的本版虚拟副本，在新目录中生成 PNG 和 `copy-manifest.csv`。插件不连接云端。具体指令见 [Codex 执行说明](../../docs/adobe-codex.md)。
