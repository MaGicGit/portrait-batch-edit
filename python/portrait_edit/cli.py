from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from . import adobe_run, automatic, photoshop_run
from .contact_sheets import make_contact_sheets
from .delivery import ALIASES, EXTENSIONS
from .lightroom_export import export_lightroom
from .plan import validate_and_export
from .ratings import inspect_ratings, select_ratings
from .report import write_report
from .scanner import scan_folder, scan_lightroom_manifest


def _rating_options(parser):
    parser.add_argument("--source-root", help="Originals root for standalone CSV or XMP files")
    parser.add_argument("--latest", action="store_true", help="Use the latest export in a culling job")
    parser.add_argument("--rating-source", choices=("final", "user"), help="Final ratings or manual ratings only")
    parser.add_argument("--stars", help="Exact levels, e.g. 4, 4,5 or all (1 through 5)")


def _output_options(parser, *, default=None):
    parser.add_argument("--format", dest="file_format", default=default, type=str.lower,
                        choices=(*EXTENSIONS, *ALIASES), help="成片格式，默认 JPEG")
    parser.add_argument("--quality", type=int, help="JPEG 或 WebP 质量 1～100，默认 92。PNG、TIFF 请省略")
    parser.add_argument("--profile", choices=("original", "social", "print"), help="原尺寸、社交平台或打印")
    parser.add_argument("--long-edge", type=int, help="限制长边像素，只缩小，不放大")
    parser.add_argument("--destination", help="成片父目录，每次新建 export-编号/photos，默认在批次的 final 下")


def _auto_commands(sub):
    auto = sub.add_parser("auto", help="从选片报告自动准备、打样、审片后批量出片")
    stages = auto.add_subparsers(required=True)
    start = stages.add_parser("start", help="选择星级和成片规格，导出预览并准备联系表")
    start.set_defaults(handler=automatic.start)
    start.add_argument("--input", dest="source", required=True, help="选片报告、导出目录、CSV、JSON 或 XMP")
    _rating_options(start)
    start.set_defaults(rating_source="final")
    start.add_argument("--snapshot", help="核对之前展示的 inspect-ratings 快照")
    start.add_argument("--skip", nargs=2, action="append", default=[], metavar=("ID", "REASON"))
    start.add_argument("--workdir", help="新的或空的工作目录")
    _output_options(start, default="jpeg")

    preview = stages.add_parser("preview", help="校验当前对话生成的方案，用户确认后创建代表照")
    preview.set_defaults(handler=automatic.preview)
    preview.add_argument("--job", required=True)
    preview.add_argument("--confirmed", action="store_true", help="用户已明确确认创建代表照虚拟副本")
    preview.add_argument("--photoshop", action="store_true", help="代表照显影后，逐张全尺寸复核再按需精修")
    retouch = stages.add_parser("photoshop", help="查看本机精修对照，续做或登记当前对话的逐张检查")
    retouch.set_defaults(handler=photoshop_run.execute)
    retouch.add_argument("--job", required=True)
    retouch.add_argument("--run", required=True)
    retouch.add_argument("--reason", default="", help="逐层降强度或回退的看图依据")
    operation = retouch.add_mutually_exclusive_group()
    operation.add_argument("--apply", action="store_true", help="本机执行尚未完成的精修，保留已有结果")
    operation.add_argument("--assess", metavar="JSON", help="登记已逐张看过的显影图，按全尺寸复核结果精修")
    operation.add_argument("--crop", nargs="+", default=(), metavar="VALUE", help="复核编号及像素中心 X Y，生成 1:1 裁片")
    operation.add_argument("--reduce", nargs="+", default=(), metavar="VALUE", help="check_key 和图层编号，减半，已减半则回退")
    operation.add_argument("--rollback", nargs="+", default=(), metavar="VALUE", help="check_key 和需直接回退的图层编号")
    operation.add_argument("--accept", nargs="+", default=(), metavar="KEY", help="Codex 已看图通过的 check_key")
    operation.add_argument("--reject", nargs="+", default=(), metavar="KEY", help="保留 Lightroom 效果的 check_key")
    for name, handler, help_text in (("finish", automatic.finish, "审片认可后批量显影并导出成片"),
                                     ("export", automatic.export, "从已完成的批次另存成片，无需重做显影")):
        stage = stages.add_parser(name, help=help_text)
        stage.set_defaults(handler=handler)
        stage.add_argument("--job", required=True)
        stage.add_argument("--run", required=True, help="已审的执行编号，如 run-001")
        _output_options(stage)
        if name == "finish":
            stage.add_argument("--reviewed", action="store_true", help="用户已看过并明确认可本版代表照，确认批量")
            stage.add_argument("--photoshop", action="store_true", help="对其余照片逐张全尺寸复核，按需精修")
        else:
            source = stage.add_mutually_exclusive_group()
            source.add_argument("--include-adobe", action="store_true", help="采用已通过审片的 Adobe 连接器结果")
            source.add_argument("--lightroom-only", action="store_true", help="仅另存 Lightroom 显影版")


def main() -> None:
    # On Windows Python otherwise uses the local ANSI code page for a PowerShell JSON pipe.
    if os.name == "nt" and "PYTHONIOENCODING" not in os.environ:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="portrait-edit", description="Codex + Lightroom Classic portrait editing utilities")
    sub = parser.add_subparsers(dest="command", required=True)
    _auto_commands(sub)

    p_scan = sub.add_parser("scan", help="Scan a folder of rendered images and RAW filenames")
    p_scan.add_argument("--input", required=True)
    p_scan.add_argument("--workdir", required=True)

    p_lr = sub.add_parser("scan-lightroom", help="Convert Lightroom plugin export manifest to project manifest")
    p_lr.add_argument("--manifest", required=True)
    p_lr.add_argument("--workdir", required=True)

    p_ratings = sub.add_parser("inspect-ratings", help="Count ratings without opening Lightroom")
    p_ratings.add_argument("--input", required=True, help="Culling report, export, CSV, JSON or XMP path")
    _rating_options(p_ratings)

    p_export = sub.add_parser("export-lightroom", help="Request and wait for previews from Lightroom Classic")
    scope = p_export.add_mutually_exclusive_group()
    scope.add_argument("--source-folder", help="Imported folder including its subfolders (default: current selection)")
    scope.add_argument("--ratings", help="Same culling report or XMP input used by inspect-ratings")
    _rating_options(p_export)
    p_export.add_argument("--snapshot", help="Snapshot digest returned by inspect-ratings")
    p_export.add_argument("--skip", nargs=2, action="append", default=[], metavar=("ID", "REASON"),
                          help="Omit an explicitly approved exception from a rating selection, repeatable")
    p_export.add_argument("--workdir", help="New or empty output folder (default: a new numbered session)")

    p_sheets = sub.add_parser("sheets", help="Create contact sheets from a manifest")
    p_sheets.add_argument("--manifest", required=True)
    p_sheets.add_argument("--out", required=True)
    p_sheets.add_argument("--batch-size", type=int, default=20)
    p_sheets.add_argument("--columns", type=int, default=4)

    p_validate = sub.add_parser("validate", help="Export Lightroom CSVs, Adobe steps (JSON/Markdown) and review")
    p_validate.add_argument("--manifest", required=True)
    p_validate.add_argument("--plan", required=True)
    p_validate.add_argument("--out", required=True)

    p_report = sub.add_parser("report", help="Generate HTML report from an AI edit plan")
    p_report.add_argument("--plan", required=True)
    p_report.add_argument("--out", required=True)

    adobe = sub.add_parser("adobe", help="Check steps, request Lightroom copies or track Codex Adobe edits")
    adobe.add_argument("command_name", choices=("check", "preview", "batch", "queue", "start", "done",
                                               "approve", "skipped", "review", "failed", "retry"))
    adobe.add_argument("--job", required=True, help="Directory containing manifest.json, ai-edit-plan.json and output/")
    adobe.add_argument("--run", help="Existing run number, e.g. run-001")
    adobe.add_argument("--actions", nargs="+", choices=adobe_run.ACTIONS, default=[])
    adobe.add_argument("--key", help="Step key returned by the current queue")
    adobe.add_argument("--confirmed", action="store_true", help="Only after explicit user confirmation")
    adobe.add_argument("--result", help="Adobe PNG inspected by Codex")
    adobe.add_argument("--reason", choices=adobe_run.REASONS)

    args = parser.parse_args()
    if args.command == "auto":
        try:
            options = {k: v for k, v in vars(args).items() if k not in ("command", "handler")}
            data = args.handler(**options)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, csv.Error) as exc:
            parser.exit(1, f"自动出片未完成\n{exc}\n")
        print(json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False))
    elif args.command == "adobe":
        try:
            data = adobe_run.execute(args.job, args.command_name, run=args.run, actions=args.actions,
                                     key=args.key, confirmed=args.confirmed, result=args.result, reason=args.reason)
            if args.key and "queue" in data:
                data["queue"] = [e for e in data["queue"] if e["key"] == args.key]
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, csv.Error) as exc:
            parser.exit(1, f"Adobe 任务未完成\n{exc}\n")
        print(json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False))
    elif args.command == "scan":
        print(scan_folder(args.input, args.workdir))
    elif args.command == "scan-lightroom":
        try:
            print(scan_lightroom_manifest(args.manifest, args.workdir))
        except (OSError, ValueError, csv.Error) as exc:
            parser.exit(1, f"Lightroom 清单核对失败\n{exc}\n")
    elif args.command in ("inspect-ratings", "export-lightroom"):
        try:
            options = dict(stars=args.stars, source_root=args.source_root, latest=args.latest,
                           rating_source=args.rating_source or "final")
            if args.command == "inspect-ratings":
                print(json.dumps(inspect_ratings(args.input, **options), ensure_ascii=False,
                                 sort_keys=True, allow_nan=False))
                return
            selection = None
            if args.ratings is not None:
                if not args.snapshot or not args.stars:
                    raise ValueError("请先运行 inspect-ratings，按星级导出需要 --snapshot 和 --stars")
                selection = select_ratings(args.ratings, snapshot=args.snapshot, skip=args.skip, **options)
            elif (args.stars is not None or args.source_root is not None or args.latest or args.skip
                  or args.snapshot is not None or args.rating_source):
                raise ValueError("筛选星级需指定 --ratings，未请求当前选区")
            print(export_lightroom(args.workdir, args.source_folder, selection=selection))
        except (OSError, ValueError, RuntimeError, csv.Error) as exc:
            parser.exit(1, f"{exc}\n")
    elif args.command == "sheets":
        for path in make_contact_sheets(args.manifest, args.out, args.batch_size, args.columns):
            print(path)
    elif args.command == "validate":
        try:
            outputs = validate_and_export(args.manifest, args.plan, args.out)
        except (OSError, ValueError, csv.Error) as exc:
            parser.exit(1, f"方案校验或发布失败\n{exc}\n")
        for name, path in outputs.items():
            print(f"{name}: {path}")
    elif args.command == "report":
        print(write_report(args.plan, args.out))


if __name__ == "__main__":
    main()
