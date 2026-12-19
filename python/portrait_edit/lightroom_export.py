"""Request previews from the local Lightroom Classic plug-in and wait for publication."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import time
from itertools import count
from pathlib import Path

from .formats import digest
from .scanner import read_lightroom_manifest


def _new_workdir(workdir: str | Path | None, base: Path) -> Path:
    if workdir is not None:
        job = Path(workdir).expanduser().resolve()
        job.mkdir(parents=True, exist_ok=True)
        if any(job.iterdir()):
            raise FileExistsError(f"工作目录已有文件，请指定新的工作目录：{job}")
        return job
    for number in count(1):
        job = base / "jobs" / f"session-{number:03d}"
        try:
            job.mkdir(parents=True)
        except FileExistsError:
            continue
        return job


def _open_lightroom(url: str) -> None:
    if not hasattr(os, "startfile"):
        raise OSError("自动请求预览需要 Windows 和 Lightroom Classic")
    try:
        os.startfile(url)
    except OSError as exc:
        raise OSError("Windows 无法打开 Lightroom 链接，请检查 Lightroom Classic 的安装") from exc


def _wait_for_export(request: Path, job: Path, *, copies=False) -> Path:
    action = "copies" if copies else "export"
    url = f"lightroom://com.example.portraitbatchedit/{action}/{request.name}"
    pending = request / "pending.csv"
    start = time.monotonic()
    next_delivery = start
    while pending.is_file():
        now = time.monotonic()
        if now - start >= 90:
            raise TimeoutError("Lightroom 未接收导出请求。请打开相应目录，在增效工具管理器中启用或重新载入 Portrait Batch Edit 后重试。")
        if now >= next_delivery:
            # Classic may finish starting up after the first URL was delivered.
            _open_lightroom(url)
            next_delivery = now + 20
        else:
            time.sleep(0.5)

    manifest = job / ("copy-manifest.csv" if copies else "lightroom-manifest.csv")
    previews = job / ("rendered" if copies else "previews")
    last_change, previous_stamp = time.monotonic(), None
    while True:
        if (request / "failed").is_file():
            detail = request / "error.txt"
            message = detail.read_text(encoding="utf-8") if detail.is_file() else "请查看 Lightroom 的错误提示"
            raise RuntimeError(f"Lightroom 导出失败：{message}")
        if (request / "done").is_file():
            if manifest.is_file():
                return manifest
            raise RuntimeError(f"Lightroom 已返回，但未找到导出清单：{manifest}")
        # The exporter creates a new JPEG for each photo. Allow long batches while
        # detecting a host that quit or stopped responding during a thumbnail request.
        stamp = previews.stat().st_mtime_ns if previews.is_dir() else None
        if stamp != previous_stamp:
            last_change, previous_stamp = time.monotonic(), stamp
        if time.monotonic() - last_change >= (1800 if copies else 180):
            raise TimeoutError(f"Lightroom 已接收请求，但未见导出进度。请检查 Lightroom。工作目录：{job}")
        time.sleep(0.5)


def export_lightroom(workdir: str | Path | None = None, source_folder: str | Path | None = None,
                     *, selection: dict | None = None) -> Path:
    base = Path.home() / "PortraitBatchEdit"
    folder = ""
    if selection is not None:
        if source_folder is not None or not selection.get("photos") or selection.get("schema_version") != "selection/1":
            raise ValueError("星级筛选名单不能为空或与文件夹同时使用")
    if source_folder is not None:
        if not str(source_folder).strip():
            raise ValueError("请指定原片目录的路径")
        folder = str(Path(source_folder).expanduser().absolute())
    job = _new_workdir(workdir, base)
    if selection is not None:
        with (job / "selection.json").open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(selection, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    inbox = base / "requests"
    inbox.mkdir(parents=True, exist_ok=True)
    # Only control files live here. All JPEGs and the manifest belong to the job.
    with tempfile.TemporaryDirectory(dir=inbox, prefix="req-") as temp:
        request = Path(temp)
        if selection is not None:
            stamp = digest(selection)
            with (request / "targets.csv").open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("selection_id", "source_path"))
                writer.writerows((p["id"], p["source_path"]) for p in selection["photos"])
        with (request / "pending.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            if selection is None:
                writer.writerow(("workdir", "source_folder"))
                writer.writerow((str(job), folder))
            else:
                # No source_folder column: old plug-ins reject this instead of exporting the selection.
                writer.writerow(("workdir", "scope", "target_count", "selection_digest"))
                writer.writerow((str(job), "paths", len(selection["photos"]), stamp))
        try:
            manifest = _wait_for_export(request, job)
        except RuntimeError as exc:
            if selection is not None and any(s in str(exc) for s in ("无效的预览请求", "无效的导出请求")):
                raise RuntimeError("请更新并重新载入 Portrait Batch Edit 插件后再按星级导出") from exc
            raise
        if selection is not None:
            read_lightroom_manifest(manifest, stamp)
        return manifest


def request_copies(out: Path, dest: Path, phase: str, digest: str, revision: str, reviewed: list) -> Path:
    inbox = Path.home() / "PortraitBatchEdit" / "requests"
    inbox.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=inbox, prefix="req-") as temp:
        request = Path(temp)
        if phase == "batch":
            with (request / "reviewed.csv").open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("uuid", "copy_uuid"))
                writer.writerows((p["uuid"], p["copy_uuid"]) for p in reviewed)
        with (request / "pending.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("workdir", "plan_dir", "phase", "digest", "revision"))
            writer.writerow((str(dest), str(out), phase, digest, revision))
        return _wait_for_export(request, dest, copies=True)
