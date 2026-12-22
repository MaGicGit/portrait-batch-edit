"""Command-line entry points for the offline portrait studio."""
from __future__ import annotations

from . import desk, direction, feedback, learning, library, packages, versions


def commands(sub):
    studio = sub.add_parser("studio", help="本地工作台、题材方案、对照、巡检、返修及多规格交付")
    stages = studio.add_subparsers(required=True)

    def stage(name, handler, help_text, *, job=True):
        parser = stages.add_parser(name, help=help_text, description=help_text)
        parser.set_defaults(handler=handler)
        if job:
            parser.add_argument("--job", required=True, help="已完成 validate 的批次目录")
        return parser

    stage("inspect", direction.inspect, "列出建议打样、题材和配色选项，生成逐张观察模板")
    design = stage("design", direction.design, "应用逐张题材、配色、布光与清理观察，另建待审方案")
    design.add_argument("--brief", required=True, help="填写好的 brief.json")
    design.add_argument("--confirm-people", action="store_true", help="用户明确确认本批人物对应关系")
    samples = stage("samples", versions.samples, "按曝光、风险、评分和置信度选择代表照")
    samples.add_argument("--extra", action="store_true", help="为每组额外挑一张风险照单独打样")
    looks = stage("looks", versions.variants, "生成自然、日系、电影三套方案")
    looks.add_argument("--group", action="append", default=[])
    looks.add_argument("--confirmed", action="store_true", help="用户已明确授权为三版各组创建代表照虚拟副本")
    revise = stage("revise", versions.revise, "按组或指定照片修改滑块、混合风格或生成局部建议")
    scope = revise.add_mutually_exclusive_group()
    scope.add_argument("--group", action="append", default=[])
    scope.add_argument("--photo", action="append", default=[], help="inspect 返回的照片编号，可重复")
    revise.add_argument("--delta", action="append", default=[], help="滑块增量，如 Exposure2012=0.1")
    revise.add_argument("--look", action="append", default=[], help="风格与权重，如 airy=3 或 cinema=2")
    revise.add_argument("--target", choices=("subject", "background", "facial_skin", "hair", "iris_pupil"),
                        default="subject")
    revise.add_argument("--local", help="逐张定位执行的局部建议，独立于全局滑块")
    stage("restore", versions.restore, "从指定旧版恢复为独立的待审批次")
    stage("compare", versions.compare, "逐张比较同批不同版本的调整").add_argument("--other", required=True)
    learn = stage("learn", learning.learn, "汇总已审样例，确认后保存本机场景偏好", job=False)
    learn.add_argument("--example", nargs=3, metavar=("JOB", "RUN", "GROUP"), action="append", required=True)
    learn.add_argument("--scene", required=True)
    learn.add_argument("--profile")
    learn.add_argument("--confirmed", action="store_true", help="用户明确同意保存本次学习建议")
    for name, handler, label in (("index", library.index, "生成可浏览的批次和版本索引"),
                                 ("estimate", library.describe, "估计进度、待办、时间和空间")):
        cmd = stage(name, handler, label, job=name != "index")
        if name == "index":
            cmd.add_argument("--root", required=True, help="批次父目录或单个批次")
        else:
            cmd.add_argument("--run")
        cmd.add_argument("--seconds", type=int, default=20)
        cmd.add_argument("--ps-seconds", type=int, default=45)
    board = stage("board", desk.board, "生成联动对照和圈选批注工作台")
    board.add_argument("--run", help="实际打样或批量执行编号")
    board.add_argument("--compare", action="append", nargs=2, default=[], metavar=("JOB", "RUN"),
                       help="另一个版本的实际打样，可重复")
    for name, label in (("audit", "对已交付文件逐张巡检并生成对照页"), ("client", "生成可独立分享的客户缩图看样页")):
        cmd = stage(name, desk.board, label)
        cmd.add_argument("--delivery", required=True, help="交付目录中的 delivery.json")
        if name == "client":
            cmd.set_defaults(client=True)
            cmd.add_argument("--watermark", help="在缩图上加文字水印")
    request = stage("feedback", feedback.feedback, "导入工作台反馈，定位原片并另建待审方案")
    request.add_argument("--mapping", help="本机 map.json，默认在本批工作台按反馈摘要匹配")
    request.add_argument("--edits", required=True, help="工作台或客户页面导出的反馈 JSON")
    pack = stage("pack", packages.pack, "从已审版本生成独立的多规格交付目录")
    pack.add_argument("--run", required=True)
    pack.add_argument("--preset", action="append", choices=list(packages.PRESETS), default=[], help="可重复，默认全部")
    pack.add_argument("--destination")
    pack.add_argument("--watermark", default="PROOF")
    mode = pack.add_mutually_exclusive_group()
    mode.add_argument("--lightroom-only", action="store_true")
    mode.add_argument("--include-adobe", action="store_true")
