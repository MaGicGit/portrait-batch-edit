from __future__ import annotations

import argparse
import csv
import json

from . import adobe_run

from .scanner import scan_folder, scan_lightroom_manifest
from .contact_sheets import make_contact_sheets
from .lightroom_export import export_lightroom
from .plan import validate_and_export
from .ratings import inspect_ratings, select_ratings
from .report import write_report


def _rating_options(parser):
    parser.add_argument("--source-root", help="Originals root for standalone CSV or XMP files")
    parser.add_argument("--latest", action="store_true", help="Use the latest export in a culling job")
    parser.add_argument("--rating-source", choices=("final", "user"), help="Final ratings or manual ratings only")
    parser.add_argument("--stars", help="Exact levels, e.g. 4, 4,5 or all (1 through 5)")


def main() -> None:
    parser = argparse.ArgumentParser(prog="portrait-edit", description="Codex + Lightroom Classic portrait editing utilities")
    sub = parser.add_subparsers(dest="command", required=True)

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
    if args.command == "adobe":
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
