import csv
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from portrait_edit import automatic
from portrait_edit.cli import main
from portrait_edit.delivery import output_settings
from portrait_edit.ratings import inspect_ratings, select_ratings


def write_xmp(path, attrs="", content=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'''<x:xmpmeta xmlns:x="adobe:ns:meta/">
<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:s="http://ns.adobe.com/xap/1.0/">
<r:Description r:about="other" s:Rating="1"/>
<r:Description r:about="" {attrs}>{content}</r:Description></r:RDF></x:xmpmeta>''', encoding="utf-8")


class RatingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "人像, 外景"
        self.job = Path(temp.name) / "外景.选片"
        self.export = self.job / "export-20261201-093030-12345678"
        self.export.mkdir(parents=True)
        self.path = self.export / "results.json"
        self.html = self.export / "report.html"
        self.html.write_text("<html>not the rating source</html>", "utf-8")
        self.rows = []
        for i, (name, stars, user) in enumerate([
                ("A/同名.arw", 4, 4), ("B/同名.ARW", 4, None), ("B/独立.JPG", 5, None),
                ("C/人像.dng", 1, 1), ("C/未读.jpg", None, None)], 1):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = name.encode()
            path.write_bytes(data)
            raw = name if path.suffix.lower() in (".arw", ".dng") else None
            self.rows.append({"id": f"P{i:05}", "files": [name], "raw": raw,
                              "source_hashes": {str(path): hashlib.sha256(data).hexdigest()},
                              "stars": stars, "user_stars": user, "suggested_stars": 5 if i == 1 else stars,
                              "pick_rank": None, "delivery_rank": None,
                              "xmp": f"xmp/{name[0]}/同名.xmp" if i <= 2 else None})
        self.rows[0]["files"].append("A/同名.jpg")
        (self.root / "A/同名.jpg").write_bytes(b"paired")
        self.save()

    def save(self, path=None):
        (path or self.path).write_text(json.dumps({"source": str(self.root), "job_id": "shoot",
                                                   "generation": 7, "photos": self.rows},
                                                  ensure_ascii=False), encoding="utf-8")

    def select(self, stars="all", source=None, **options):
        source = source or self.html
        snapshot = inspect_ratings(source, **{k: v for k, v in options.items() if k != "skip"})["snapshot"]
        return select_ratings(source, stars=stars, snapshot=snapshot, **options)

    def test_auto_requires_explicit_scope_and_valid_settings_before_lightroom(self):
        with patch("portrait_edit.automatic.export_lightroom") as request:
            stats = automatic.start(self.html, rating_source="user")
            self.assertEqual((stats["status"], stats["rated"]), ("choose_stars", 2))
            with self.assertRaisesRegex(ValueError, "快照"):
                automatic.start(self.html, snapshot=stats["snapshot"], stars="4")
            with self.assertRaisesRegex(ValueError, "没有命中"):
                automatic.start(self.html, stars="3")
            for fmt, quality in (("raw", None), ("jpeg", True), ("jpeg", 0), ("webp", 101),
                                 ("jpeg", 72.5), ("png", 100), ("tiff", 80)):
                with self.subTest(fmt=fmt, quality=quality), self.assertRaises(ValueError):
                    automatic.start(self.html, stars="4", file_format=fmt, quality=quality)
            with self.assertRaisesRegex(ValueError, "被文件占用"):
                automatic.start(self.html, stars="4", destination=self.path)
            request.assert_not_called()
        self.assertEqual(output_settings("JPEG", 1)["quality"], 1)
        self.assertEqual(output_settings("jpg", 100)["quality"], 100)
        self.assertIsNone(output_settings("PNG")["quality"])

    def test_report_scope_no_pick_requirement_or_double_count(self):
        summary = inspect_ratings(self.path)
        for source in (self.html, self.export, self.job):
            self.assertEqual(inspect_ratings(source), summary)
        self.assertEqual(summary["counts"], {"1": 1, "2": 0, "3": 0, "4": 2, "5": 1})
        self.assertEqual((summary["manual"], summary["unrated"], summary["rated"]), (2, 1, 4))
        chosen = self.select("4")
        self.assertEqual([r["source_path"] for r in chosen["photos"]],
                         [str(self.root / p) for p in ("A/同名.arw", "B/同名.ARW")])
        self.assertEqual(self.select("4,5"), self.select("5,4"))
        self.assertEqual(self.select("4,5")["matched"], 3)
        self.assertEqual(self.select()["matched"], 4)
        self.assertEqual(self.select("4", rating_source="user")["matched"], 1)
        self.assertEqual(self.select(rating_source="user")["matched"], 2)
        with self.assertRaisesRegex(ValueError, "快照"):
            select_ratings(self.path, stars="4", snapshot=summary["snapshot"], rating_source="user")
        self.assertEqual(self.select("5")["photos"][0]["id"], "P00003")
        with self.assertRaisesRegex(ValueError, "没有命中"):
            self.select("3")
        for stars in ("", "0", "6", "-1", "1.5", "4,", "1,,2"):
            with self.subTest(stars=stars), self.assertRaises(ValueError):
                self.select(stars)

    def test_selection_example_all_star_levels(self):
        self.rows = []
        for level, count in enumerate((4, 7, 18, 45, 34, 12)):
            for i in range(count):
                ident = f"P{level}-{i}"
                name = f"{ident}.jpg"
                (self.root / name).write_bytes(b"test")
                self.rows.append({"id": ident, "files": [name], "stars": level})
        self.save()
        self.assertEqual([len(self.select(s)["photos"]) for s in ("4", "4,5", "all")], [34, 46, 116])
        with self.assertRaisesRegex(ValueError, "人工"):
            self.select(rating_source="user")

    def test_stale_ratings_and_changed_raw_are_detected(self):
        before = inspect_ratings(self.path)
        self.rows[0].update(user_stars=5, stars=5)
        self.save()
        with self.assertRaisesRegex(ValueError, "快照"):
            select_ratings(self.html, stars="4", snapshot=before["snapshot"])
        self.rows[0]["source_hashes"][str(self.root / "A/同名.arw")] = "0" * 64
        self.save()
        with self.assertRaisesRegex(ValueError, "内容已变化"):
            self.select("5")
        self.assertEqual(self.select("4")["matched"], 1)

    def test_ambiguous_missing_and_outside_sources_do_not_fall_back(self):
        self.rows[0].update(files=["A/丢失.ARW", "A/丢失.jpg"], raw="A/丢失.ARW")
        (self.root / "A/丢失.jpg").write_bytes(b"paired")
        self.save()
        with self.assertRaisesRegex(ValueError, "丢失.ARW"):
            self.select("4")
        chosen = self.select("4", skip=[("P00001", "缺片")])
        self.assertEqual(chosen["skipped"][0]["reason"], "缺片")
        self.assertEqual(chosen["photos"][0]["id"], "P00002")
        with self.assertRaisesRegex(ValueError, "跳过项"):
            self.select("4", skip=[("P00003", "范围外")])
        for name in ("../other.jpg", r"A\..\other.jpg", r"C:\evil.jpg", "//server/share/other.jpg"):
            self.rows[0].update(files=[name], raw=None)
            self.save()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "路径"):
                self.select("4")
        self.rows[0].update(files=["B/同名.ARW"], raw="B/同名.ARW")
        self.save()
        with self.assertRaisesRegex(ValueError, "同一原片"):
            self.select("4")
        self.rows[0]["id"] = "P00002"
        self.save()
        with self.assertRaisesRegex(ValueError, "编号"):
            inspect_ratings(self.html)

    def test_composite_frames_counted_without_expanding_scope(self):
        for photo in self.rows[:3]:
            photo.update(group_kind="panorama", group="全景 01")
        self.save()
        expected = [{"kind": "panorama", "group": "全景 01", "selected": 2, "total": 3}]
        self.assertEqual(inspect_ratings(self.html, stars="4")["composite_groups"], expected)
        self.assertEqual(self.select("4")["composite_groups"], expected)

    def test_multiple_exports_and_detached_html(self):
        newer = self.job / "export-20261201-094000-11111111"
        newer.mkdir()
        self.save(newer / "results.json")
        options = inspect_ratings(self.job)
        self.assertEqual(options["status"], "choose_snapshot")
        self.assertEqual([x["total"] for x in options["snapshots"]], [5, 5])
        self.assertEqual(options["snapshots"][0]["exported_at"], "2026-12-01 09:40:00")
        self.assertEqual(inspect_ratings(self.job, latest=True)["input"], str(newer / "results.json"))
        tied = self.job / "export-20261201-094000-22222222"
        tied.mkdir()
        self.save(tied / "results.json")
        self.assertEqual(inspect_ratings(self.job, latest=True)["status"], "choose_snapshot")
        other = self.job / "report.html"
        other.write_text("<html></html>", "utf-8")
        with self.assertRaisesRegex(ValueError, "同次导出"):
            inspect_ratings(other)
        (self.job / "normalized-plan.json").write_text("{}", "utf-8")
        with self.assertRaisesRegex(ValueError, "修图审阅"):
            inspect_ratings(other)

    def test_csv_standalone_and_verified_pairing(self):
        path = self.export / "results.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(("编号", "文件", "星级", "我的评分"))
            for p in self.rows:
                writer.writerow((p["id"], " | ".join(p["files"]), p["stars"], p["user_stars"]))
        single = self.job / path.name
        single.write_bytes(path.read_bytes())
        summary = inspect_ratings(single)
        self.assertEqual((summary["status"], summary["rated"], summary["snapshot"]), ("need_source_root", 4, None))
        with self.assertRaisesRegex(ValueError, "source-root"):
            self.select(source=single)
        self.assertEqual(self.select("4", source=path, rating_source="user")["photos"],
                         self.select("4", source=single, source_root=self.root, rating_source="user")["photos"])
        self.rows[0]["files"] = ["A/different.arw"]
        self.save()
        with self.assertRaisesRegex(ValueError, "CSV 原片路径"):
            inspect_ratings(path)

    def test_xmp_rating_authority_coverage_and_single_file(self):
        a, b = (self.export / p["xmp"] for p in self.rows[:2])
        write_xmp(a, 's:Rating="5"')
        write_xmp(b, content="<s:Rating>4</s:Rating>")
        xmp = self.export / "xmp"
        data = inspect_ratings(xmp)
        self.assertEqual((data["rated"], data["rating_differences"], data["missing_from_xmp"]), (2, 1, 2))
        report = inspect_ratings(self.html)
        self.assertEqual((report["rated"], report["rating_differences"], report["missing_from_xmp"]), (4, 1, 2))
        self.assertEqual(self.select("5", source=xmp)["photos"], self.select("5", source=a)["photos"])
        self.assertEqual(self.select("4", source=xmp)["photos"][0]["id"], "P00002")
        self.assertEqual(self.select("4", source=self.html)["matched"], 2)
        with self.assertRaisesRegex(ValueError, "人工"):
            self.select(source=xmp, rating_source="user")
        write_xmp(a, 's:Rating="3"')
        with self.assertRaisesRegex(ValueError, "快照"):
            select_ratings(xmp, snapshot=data["snapshot"], stars="all")

    def test_standalone_xmp_preserves_subfolders_and_refuses_ambiguity(self):
        directory = self.job / "独立星级"
        write_xmp(directory / "B/同名.XMP", 's:Rating="4"')
        summary = inspect_ratings(directory)
        self.assertEqual((summary["status"], summary["counts"]["4"]), ("need_source_root", 1))
        with self.assertRaisesRegex(ValueError, "source-root"):
            self.select(source=directory)
        chosen = self.select("4", source=directory, source_root=self.root)
        self.assertEqual(chosen["photos"][0]["source_path"], str(self.root / "B/同名.ARW"))
        sidecar = self.root / "B/同名.xmp"
        write_xmp(sidecar, 's:Rating="5"')
        self.assertEqual(self.select("5", source=sidecar)["matched"], 1)
        (self.root / "B/同名.CR3").write_bytes(b"another")
        with self.assertRaisesRegex(ValueError, "2 个 RAW"):
            self.select("5", source=sidecar)

    def test_bad_xmp_rdf_dtd_rejected_unrated_and_non_integer(self):
        directory = self.job / "独立星级"
        for i, rating in enumerate(("-1", "0", "6", "2.5", "abc")):
            write_xmp(directory / f"{i}.xmp", f's:Rating="{rating}"')
        write_xmp(directory / "missing.xmp")
        write_xmp(directory / "conflict.xmp", 's:Rating="3"', "<s:Rating>1</s:Rating>")
        (directory / "invalid.xmp").write_bytes(b"<broken")
        (directory / "doctype.xmp").write_bytes(b"<!DOCTYPE x [<!ENTITY a 'foo'>]><x/>")
        result = inspect_ratings(directory, source_root=self.root)
        self.assertEqual((result["unrated"], result["rejected"], result["invalid"], result["rated"]), (2, 1, 6, 0))
        self.assertTrue(any("文档类型" in i["reason"] for i in result["issues"]))
        for p, value in zip(self.rows, (True, "4", -1, 6, 3.5)):
            p["stars"] = value
        self.save()
        self.assertEqual(inspect_ratings(self.html)["invalid"], 5)

    def test_cli_never_defaults_to_lightroom_on_missing_or_invalid_scope(self):
        with patch("portrait_edit.cli.export_lightroom") as export:
            output = io.StringIO()
            inspect = ["portrait-edit", "inspect-ratings", "--input", str(self.job), "--rating-source", "user"]
            with patch("sys.argv", inspect), redirect_stdout(output):
                main()
            snapshot = json.loads(output.getvalue())["snapshot"]
            for args in (["--ratings", str(self.html)], ["--stars", "5"], ["--snapshot", snapshot],
                         ["--ratings", str(self.html), "--stars", "all", "--snapshot", "old"],
                         ["--ratings", str(self.html), "--source-folder", str(self.root)]):
                with patch("sys.argv", ["portrait-edit", "export-lightroom", *args]), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as exc:
                        main()
                    self.assertNotEqual(exc.exception.code, 0)
            export.assert_not_called()
            args = ["--ratings", str(self.job), "--snapshot", snapshot, "--stars", "4", "--rating-source", "user"]
            with patch("sys.argv", ["portrait-edit", "export-lightroom", *args]), redirect_stdout(io.StringIO()):
                main()
            self.assertEqual(export.call_args.kwargs["selection"]["photos"][0]["id"], "P00001")
