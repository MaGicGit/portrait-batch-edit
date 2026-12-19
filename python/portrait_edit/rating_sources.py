"""Read exported portrait-photo-culling snapshots without opening HTML or a catalog."""

from __future__ import annotations

import csv
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path, PureWindowsPath

from .formats import load_json, path_key

RAW = set(".3fr .arw .cr2 .cr3 .crw .dng .erf .fff .iiq .kdc .mef .mos .mrw .nef .nrw "
          ".orf .pef .raf .raw .rw2 .rwl .sr2 .srf .srw .x3f".split())
JPEG = {".jpg", ".jpeg", ".jpe"}
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RATING = "{http://ns.adobe.com/xap/1.0/}Rating"
XMP_ERRORS = (ValueError, OSError, ET.ParseError, LookupError, RuntimeError)


class ChooseSnapshot(ValueError):
    def __init__(self, choices):
        self.choices = choices
        super().__init__("有多份选片报告，请指定导出目录，或明确选择最新一份")


def _export_time(path: Path) -> str | None:
    match = re.fullmatch(r"export-(\d{8}-\d{6})(?:-.+)?", path.parent.name)
    if match:
        try:
            return datetime.strptime(match[1], "%Y%m%d-%H%M%S").isoformat(sep=" ")
        except ValueError:
            pass
    return None


def _locate(path: Path, latest: bool) -> Path:
    if not path.exists():
        raise FileNotFoundError(path)
    if path.is_dir():
        if (path / "results.json").is_file():
            return path / "results.json"
        exports = sorted((p for p in path.glob("export-*/results.json") if p.is_file()),
                         key=lambda p: p.parent.name, reverse=True)
        if exports:
            # A random suffix on exports from the same second does not establish order.
            times = [_export_time(p) for p in exports]
            if len(exports) == 1 or (latest and all(times) and times[0] != times[1]):
                return exports[0]
            choices = []
            for p, stamp in zip(exports, times):
                choice = {"input": str(p), "exported_at": stamp}
                try:
                    choice["total"] = len(_report(p)["photos"])
                except (OSError, ValueError) as exc:
                    choice["error"] = str(exc)
                choices.append(choice)
            raise ChooseSnapshot(choices)
        if (path.name.endswith(".选片") or (path / "lightroom-manifest.csv").exists()
                or (path / "report.html").exists()):
            raise ValueError("未找到选片导出，请提供选片任务的 export-… 目录或 results.json")
        return path  # An explicit directory of sidecars.
    if path.name.lower() == "report.html":
        if (path.parent / "normalized-plan.json").exists():
            raise ValueError("这是修图审阅报告，请提供选片报告")
        companion = path.with_name("results.json")
        if not companion.is_file():
            raise ValueError("请补充选片报告同次导出的 results.json")
        return companion
    if path.suffix.lower() not in {".json", ".csv", ".xmp"}:
        raise ValueError("请提供选片 report.html、results.json、results.csv 或 XMP")
    return path


def _report(path: Path) -> dict:
    data = load_json(path)
    if (not isinstance(data.get("source"), str) or not Path(data["source"]).is_absolute()
            or not isinstance(data.get("photos"), list)
            or any(not isinstance(p, dict) or "stars" not in p for p in data["photos"])):
        raise ValueError(f"不是有效的选片结果 {path}")
    return data


def _relative(value: str) -> Path:
    if (not isinstance(value, str) or not value or PureWindowsPath(value).anchor
            or any(c in value for c in '\0\r\n:<>|"?*')):
        raise ValueError(f"无效的相对路径 {value!r}")
    parts = value.replace("\\", "/").split("/")
    if any(not part or part.endswith((" ", ".")) or _reserved(part) for part in parts):
        raise ValueError(f"相对路径越界或有歧义 {value!r}")
    return Path(*parts)


def _reserved(part: str) -> bool:
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _inside(root: Path, relative: Path) -> Path:
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"路径超出指定目录 {path}")
    return path


def _original(photo: dict, root: Path) -> Path:
    names = photo.get("files")
    if not isinstance(names, list) or not 1 <= len(names) <= 2:
        raise ValueError("原片文件列表缺失或不唯一")
    files = [_relative(name) for name in names]
    raws = [p for p in files if p.suffix.lower() in RAW]
    jpegs = [p for p in files if p.suffix.lower() in JPEG]
    if (len(raws) + len(jpegs) != len(files) or len(raws) > 1 or len(jpegs) > 1
            or len({str(p.with_suffix("")).casefold() for p in files}) != 1):
        raise ValueError("无法确认同一目录的 RAW 与 JPEG 配对")
    if photo.get("raw") is not None and [_relative(photo["raw"])] != raws:
        raise ValueError("RAW 路径与文件列表不符")
    return _inside(root, (raws or jpegs)[0])


def _rating(value, *, text=False, xmp=False) -> int:
    if text:
        value = value.strip()
        if value == "":
            return 0
        if value in ("-1", "0", "1", "2", "3", "4", "5"):
            value = int(value)
    if value is None:
        return 0
    if type(value) is not int or not (-1 if xmp else 0) <= value <= 5:
        raise ValueError(f"无效星级 {value!r}")
    return value


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("XMP 包含文档类型声明")


def _read_xmp(path: Path) -> int:
    root = ET.parse(path, parser=ET.XMLParser(target=_NoDoctype())).getroot()
    rdf = root if root.tag == RDF + "RDF" else root.find(RDF + "RDF")
    if rdf is None:
        raise ValueError("缺少 XMP RDF")
    values = set()
    for desc in rdf.findall(RDF + "Description"):
        if any(desc.get(RDF + key) for key in ("about", "nodeID", "ID")):
            continue
        if RATING in desc.attrib:
            values.add(_rating(desc.get(RATING), text=True, xmp=True))
        for node in desc.findall(RATING):
            if len(node) or node.attrib:
                raise ValueError("无法识别复杂的 XMP 星级")
            values.add(_rating(node.text or "", text=True, xmp=True))
    if len(values) > 1:
        raise ValueError("XMP 星级冲突")
    return next(iter(values), 0)


def _ids(photos: list[dict]) -> dict:
    result = {}
    for row in photos:
        ident = row.get("id")
        if not isinstance(ident, str) or not ident.strip() or ident in result or any(c in ident for c in "\r\n\0"):
            raise ValueError(f"选片编号缺失、重复或无效 {ident!r}")
        result[ident] = row
    return result


def _csv_photos(path: Path, companion: dict | None) -> list[dict]:
    by_id = _ids(companion["photos"]) if companion else {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        header = reader.fieldnames or []
        if len(set(header)) != len(header) or not {"文件", "编号", "星级"} <= set(header):
            raise ValueError("选片 CSV 须包含唯一的编号、文件和星级列")
        photos = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"CSV 第 {reader.line_num} 行字段数异常")
            names, ident = row["文件"], row["编号"]
            if companion:
                photo = by_id.get(ident)
                if (not photo or not isinstance(photo.get("files"), list)
                        or not all(isinstance(f, str) for f in photo["files"])):
                    raise ValueError(f"CSV 编号与配套报告不符 {ident}")
                expected = " | ".join(photo["files"])
                # The culling writer protects spreadsheet formula prefixes.
                if expected.lstrip().startswith(("=", "+", "-", "@")):
                    expected = "'" + expected
                if names != expected:
                    raise ValueError(f"CSV 原片路径与配套报告不符 {ident}")
            else:
                if names.startswith("'") and names[1:].lstrip().startswith(("=", "+", "-", "@")):
                    raise ValueError(f"{ident} 文件名含表格转义，请提供配套 results.json 核对")
                kind = {"包围曝光": "bracket", "全景拼接": "panorama"}.get(row.get("组类型"))
                photo = {"id": ident, "files": names.split(" | "), "group_kind": kind, "group": row.get("组")}
            item = {**photo, "stars": row["星级"]}
            item.pop("user_stars", None)
            if "我的评分" in header:
                item["user_stars"] = row["我的评分"]
            photos.append(item)
    return photos


def _entry(photo: dict, root: Path | None, kind: str) -> dict:
    result = {"id": photo["id"], "source_path": "", "stars": None, "user_stars": None}
    if photo.get("group_kind") in ("bracket", "panorama") and photo.get("group"):
        result.update(group_kind=photo["group_kind"], group=str(photo["group"]))
    try:
        if kind != "xmp":
            result["stars"] = _rating(photo["stars"], text=kind == "csv")
            if "user_stars" in photo:
                result["user_stars"] = _rating(photo["user_stars"], text=kind == "csv")
    except ValueError as exc:
        result["rating_error"] = str(exc)
    if root is None:
        return result
    try:
        path = _original(photo, root)
        result["source_path"] = str(path)
        hashes = photo.get("source_hashes") or {}
        if not isinstance(hashes, dict):
            raise ValueError("无法核对原片摘要")
        for name, expected in hashes.items():
            if expected is not None and path_key(name) == path_key(str(path)):
                if (not isinstance(expected, str) or not re.fullmatch("[0-9a-fA-F]{64}", expected)
                        or expected.lower() != result.get("sha256", expected.lower())):
                    raise ValueError("原片摘要无效或冲突")
                result["sha256"] = expected.lower()
    except (ValueError, OSError, RuntimeError) as exc:
        result["path_error"] = str(exc)
    return result


def _xmp_index(report: dict, directory: Path) -> dict:
    index = {}
    for photo in report["photos"]:
        if not photo.get("xmp"):
            continue
        relative = _relative(photo["xmp"])
        raw = _relative(photo.get("raw"))
        if (raw.suffix.lower() not in RAW or raw.suffix.lower() == ".dng"
                or path_key(str(relative.with_suffix(".xmp"))) != path_key(str(Path("xmp") / raw.with_suffix(".xmp")))
                or relative.suffix.lower() != ".xmp"):
            raise ValueError(f"旁车路径与原片不符 {relative}")
        key = path_key(str(_inside(directory, relative)))
        if key in index:
            raise ValueError(f"旁车路径重复 {relative}")
        index[key] = photo
    return index


def _sidecars(path: Path):
    if path.is_file():
        return [path]
    files = []

    def fail(exc):
        raise exc

    for folder, dirs, names in os.walk(path, onerror=fail):
        for name in dirs + names:
            child = Path(folder) / name
            if child.is_symlink() or getattr(child, "is_junction", lambda: False)():
                raise ValueError(f"请排除旁车目录中的链接 {child}")
        files.extend(Path(folder) / n for n in names if Path(n).suffix.lower() == ".xmp")
    if not files:
        raise ValueError(f"未找到 XMP 星级文件 {path}")
    return sorted(files, key=lambda p: (path_key(str(p)), str(p)))


def _xmp_entries(path: Path, root: Path | None, index: dict, paired: bool) -> list[dict]:
    base = path if path.is_dir() else path.parent
    folders = {}
    rows = []
    for file in _sidecars(path):
        rel = file.relative_to(base)
        photo = index.get(path_key(str(file)))
        row = (_entry(photo, root, "xmp") if photo else
               {"id": rel.as_posix(), "stars": None, "user_stars": None, "source_path": ""})
        if not photo and root is not None:
            try:
                if paired:
                    raise ValueError("配套报告中无此旁车")
                folder = _inside(root, rel.parent)
                if folder not in folders:
                    names = defaultdict(list)
                    for p in folder.iterdir():
                        if p.suffix.lower() in RAW and p.is_file():
                            names[p.stem.casefold()].append(p)
                    folders[folder] = names
                matches = folders[folder][file.stem.casefold()]
                if len(matches) != 1:
                    raise ValueError(f"同目录匹配到 {len(matches)} 个 RAW，无法唯一定位 {file}")
                row["source_path"] = str(_inside(root, matches[0].relative_to(root)))
            except (ValueError, OSError, RuntimeError) as exc:
                row["path_error"] = str(exc)
        row["xmp"] = str(file)
        try:
            row["stars"] = _read_xmp(file)
        except XMP_ERRORS as exc:
            row["rating_error"] = f"{file} · {exc}"
        rows.append(row)
    return rows


def _coverage(report: dict, values: dict) -> dict:
    rated = {p["id"]: p["stars"] for p in report["photos"]
             if type(p["stars"]) is int and 1 <= p["stars"] <= 5}
    covered = {i for i, n in values.items() if n is not None and n > 0}
    return {"report_rated": len(rated), "missing_from_xmp": len(rated.keys() - covered),
            "rating_differences": sum(n is not None and max(n, 0) != rated.get(i, 0)
                                      for i, n in values.items())}


def _compare_sidecars(report: dict, directory: Path) -> dict:
    # A missing, moved or malformed companion must never change a report's own selection.
    values = {}
    for photo in report["photos"]:
        if not photo.get("xmp"):
            continue
        try:
            relative = _relative(photo["xmp"])
            if relative.suffix.lower() != ".xmp" or relative.parts[0].lower() != "xmp":
                raise ValueError("无效的 XMP 相对路径")
            values[photo["id"]] = _read_xmp(_inside(directory, relative))
        except XMP_ERRORS:
            values[photo["id"]] = None
    return {**_coverage(report, values), "unreadable_xmp": sum(n is None for n in values.values())}


def read_source(source, *, source_root=None, latest=False, compare=False) -> tuple[dict, list[dict]]:
    """Return metadata and one record per capture, never an HTML preview or a guessed basename."""
    if not str(source).strip() or (source_root is not None and not str(source_root).strip()):
        raise ValueError("请指定选片报告或 XMP 路径")
    path = _locate(Path(source).expanduser().absolute(), latest)
    kind = "xmp" if path.is_dir() else path.suffix.lower()[1:]
    companion = None
    if kind == "xmp":
        base = path if path.is_dir() else path.parent
        for ancestor in (base, *base.parents):
            if ancestor.name.lower() == "xmp":
                companion = ancestor.parent / "results.json"
                break
    elif kind == "csv":
        companion = path.with_name("results.json")
    else:
        companion = path
    report = _report(companion) if companion and companion.is_file() else None
    root = Path(source_root).expanduser().absolute() if source_root else None
    info = {"input": str(path), "kind": kind}
    if report:
        _ids(report["photos"])
        if root and path_key(str(root)) != path_key(report["source"]):
            raise ValueError("原片根目录与报告不符，请刷新选片任务后重新导出")
        root = Path(report["source"])
        info.update({k: report[k] for k in ("job_id", "generation") if k in report})
        info["report"] = str(companion)
    if root is None and kind == "xmp" and path.is_file():
        root = path.parent
    info["source_root"] = str(root) if root is not None else None
    if kind == "xmp":
        index = _xmp_index(report, companion.parent) if report else {}
        rows = _xmp_entries(path, root, index, bool(report))
        info["manual_available"] = False
    else:
        photos = _csv_photos(path, report) if kind == "csv" else report["photos"]
        _ids(photos)
        rows = [_entry(p, root, kind) for p in photos]
        info["manual_available"] = bool(photos) and all("user_stars" in p for p in photos)
    _ids(rows)
    if report:
        totals = Counter(str(p.get("group")) for p in report["photos"])
        for row in rows:
            if row.get("group"):
                row["group_size"] = totals[row["group"]]
        if kind == "xmp":
            info.update(_coverage(report, {r["id"]: r["stars"] for r in rows}))
        elif compare and (companion.parent / "xmp").is_dir():
            info.update(_compare_sidecars(report, companion.parent))
    return info, rows
