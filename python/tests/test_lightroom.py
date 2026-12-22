import base64
import csv
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from itertools import count
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from portrait_edit import automatic, memory, optics, style, style_sync
from portrait_edit import photoshop_run
from portrait_edit.layers import LayerIssue
from portrait_edit.adobe_run import _render, _load_phase, execute
from portrait_edit.cli import main
from portrait_edit.formats import load_json
from portrait_edit.lightroom_export import export_lightroom
from portrait_edit.plan import BOUNDS, CSV_FIELDS, validate_and_export, verified_steps
from portrait_edit.ratings import inspect_ratings, select_ratings
from portrait_edit.scanner import scan_lightroom_manifest

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None

PLUGIN = Path(__file__).resolve().parents[2] / "lightroom-plugin/PortraitBatchEdit.lrplugin"


@unittest.skipUnless(LuaRuntime, "Install the test extra for Lua 5.1 SDK simulation")
class LightroomWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.g = self.lua.globals()
        self.g.WIN_ENV = os.name == "nt"
        self.g.encodeHexAsBase64 = lambda value: base64.b64encode(bytes.fromhex(value)).decode("ascii")
        self.g.fileSize = lambda path: Path(path).stat().st_size if Path(path).is_file() else None
        self.g.package.path = str(PLUGIN / "?.lua")
        self.g.md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
        self.g.leaf = lambda p: Path(p).name
        self.g.parent = lambda p: str(Path(p).parent)
        self.g.child = lambda a, b: str(Path(a) / b)
        self.g.isAbsolute = lambda p: Path(p).is_absolute()
        self.g.read = lambda p: Path(p).read_bytes().decode("utf-8")
        self.g.exists = lambda p: Path(p).exists()
        def mkdir(p):
            try:
                Path(p).mkdir(parents=True)
            except FileExistsError:
                return True, False
            return True, True

        self.g.mkdir = mkdir
        self.g.move = lambda a, b: bool(Path(a).rename(b))
        self.g.tempDir = str(self.job)
        self.g.requestHome = str(self.job / "测试用户")
        self.g.sourceFolder = str(self.job / "中文, 原片")
        self.g.sourcePath = lambda i: str(Path(self.g.sourceFolder) / str(i) / "同名,人像.ARW")
        jpg = io.BytesIO()
        Image.new("RGB", (20, 40)).save(jpg, format="JPEG")
        self.g.jpegBytes = jpg.getvalue()
        def save_render(path, exposure):
            with Path(path).open("xb") as f:
                Image.new("RGB", (20, 40), (round(90 + exposure * 60), 20, 30)).save(f, format="PNG")
        self.g.saveRender = save_render
        self.lua.execute(Path(__file__).with_name("catalog_fixture.lua").read_text("utf-8"))
        self.g.chosenPath = str(self.job)
        self.execute("ExportPreviews")
        self.assertIsNone(self.g.lastError)
        path = scan_lightroom_manifest(self.job / "lightroom-manifest.csv", self.job)
        self.manifest = json.loads(path.read_text("utf-8"))
        self.plan = {"schema_version": "1.0", "style_groups": [
            {"id": g, "style_name": g, "rationale": "测试"} for g in ("A","B")], "photos": []}
        for i, source in enumerate(self.manifest["photos"]):
            self.plan["photos"].append({**{k: source[k] for k in ("source_path","preview_path")},
                                        "style_group": "A" if i < 2 else "B",
                                        "global_settings": {"Exposure2012": i / 3}})
        self.compile_plan()

    def compile_plan(self):
        plan = self.job / "ai-edit-plan.json"
        plan.write_text(json.dumps(self.plan), encoding="utf-8")
        validate_and_export(self.job / "manifest.json", plan, self.job / "output")

    def execute(self, script):
        self.g.lastError = None
        self.lua.execute((PLUGIN / (script + ".lua")).read_text("utf-8"))

    def apply(self, mode):
        self.g.chosenPath = str(self.job / "output" / (mode + "-plan.csv"))
        self.execute("ApplyPlan")
        return self.g.lastError or ""

    def counts(self):
        return [self.g.copyCount(i) for i in range(1, 4)]

    def request_export(self, **kwargs):
        info = self.lua.execute((PLUGIN / "Info.lua").read_text("utf-8"))
        handler = self.lua.execute((PLUGIN / info.URLHandler).read_text("utf-8")).URLHandler

        def deliver(url):
            self.assertTrue(url.startswith(f"lightroom://{info.LrToolkitIdentifier}/export/"))
            handler(url)
            handler(url)  # A duplicate delivery must not export a second time.
            self.assertIsNone(self.g.lastError)

        with patch.object(Path, "home", return_value=Path(self.g.requestHome)), \
             patch("portrait_edit.lightroom_export._open_lightroom", side_effect=deliver):
            return export_lightroom(**kwargs)

    def test_prompt_exports_selection_without_dialogs_then_catalog_folder(self):
        self.lua.execute('c=import("LrApplication").activeCatalog(); c:setSelectedPhotos(c:findPhotoByUuid("id-2"), {})')
        panels = self.g.panelCount
        self.g.lastMessage = None
        manifest = self.request_export()
        self.assertEqual(manifest.parent.name, "session-001")
        with manifest.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["source_path"] for r in rows], [self.g.sourcePath(2)])
        self.assertTrue(Path(rows[0]["preview_path"]).is_file())
        self.assertEqual(self.counts(), [0, 0, 0])
        self.assertEqual(self.g.panelCount, panels)
        self.assertIsNone(self.g.lastMessage)

        self.lua.execute('c:createVirtualCopies("fixture"); c:findPhotoByUuid("id-3").video=true')
        manifest = self.request_export(source_folder=self.g.sourceFolder)
        self.assertEqual(manifest.parent.name, "session-002")
        with manifest.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["source_path"] for r in rows], [self.g.sourcePath(1), self.g.sourcePath(2)])
        self.assertEqual(self.counts(), [0, 1, 0])

    def rating_scope(self, stars="5", skip=()):
        report = self.job / "results.json"
        rows = []
        root = Path(self.g.sourceFolder)
        for i in range(1, 4):
            path = Path(self.g.sourcePath(i))
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_bytes(b"mock catalog source")
            rows.append({"id": f"P{i}", "files": [path.relative_to(root).as_posix()],
                         "stars": 4 if i == 2 else 5, "user_stars": 5 if i == 1 else None})
        report.write_text(json.dumps({"source": str(root), "photos": rows}), "utf-8")
        return select_ratings(report, snapshot=inspect_ratings(report)["snapshot"], stars=stars, skip=skip)

    def test_ratings_target_exact_paths_and_resume_after_new_snapshot(self):
        self.lua.execute('c=import("LrApplication").activeCatalog(); c:setSelectedPhotos(c:findPhotoByUuid("id-2"), {})')
        selection = self.rating_scope()
        self.g.thumbnailCount = 0
        path = self.request_export(selection=selection)
        self.assertEqual(self.g.thumbnailCount, 2)
        self.assertEqual(self.lua.eval("c:getTargetPhoto().uuid"), "id-2")
        self.assertEqual(self.counts(), [0, 0, 0])
        job = path.parent
        self.assertEqual(json.loads((job / "selection.json").read_bytes()), selection)
        # A change to the source report cannot redirect an in-progress edit.
        (self.job / "results.json").write_text("{}", "utf-8")
        manifest = scan_lightroom_manifest(path, job)
        photos = json.loads(manifest.read_bytes())["photos"]
        self.assertEqual([p["uuid"] for p in photos], ["id-1", "id-3"])
        self.assertEqual([p["culling"]["id"] for p in photos], ["P1", "P3"])
        self.assertTrue(all(p["current_settings"]["Texture"] == 3 for p in photos))
        plan = job / "ai-edit-plan.json"
        items = [{"source_path": p["source_path"], "preview_path": p["preview_path"],
                  "style_group": "A", "global_settings": {}, "culling": {"id": "fake"}} for p in photos]
        plan.write_text(json.dumps({"schema_version": "1.0", "photos": items,
                                    "style_groups": self.plan["style_groups"][:1]}), "utf-8")
        outputs = validate_and_export(manifest, plan, job / "output")
        report = outputs["report"].read_text("utf-8")
        self.assertIn("报告最终星级 · 5 星 · 命中 2 张", report)
        self.assertIn("选片 P1 · 5 星 · 人工评分", report)
        self.assertIn("选片 P3 · 5 星 · 建议评分", report)
        self.assertNotIn("fake", report)
        with outputs["apply_csv"].open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(list(rows[0]), CSV_FIELDS)
        self.assertEqual([r["source_path"] for r in rows], [self.g.sourcePath(1), self.g.sourcePath(3)])
        self.assertEqual(self.counts(), [0, 0, 0])
        changed = json.loads(manifest.read_bytes())
        changed["photos"][0]["culling"]["stars"] = 1
        manifest.write_text(json.dumps(changed), "utf-8")
        with self.assertRaisesRegex(ValueError, "批次清单"):
            validate_and_export(manifest, plan, job / "output")

    def test_rating_preflight_checks_entire_catalog_before_first_thumbnail(self):
        self.lua.execute('''c=import("LrApplication").activeCatalog()
            c:findPhotoByUuid("id-2").offline=true
            c:findPhotoByUuid("id-3").path="moved.ARW"''')
        self.g.thumbnailCount = 0
        out = self.job / "核对异常"
        with self.assertRaises(RuntimeError) as exc:
            self.request_export(workdir=out, selection=self.rating_scope("all"))
        self.assertIn("P2 · 原片离线", str(exc.exception))
        self.assertIn("P3 · 未导入", str(exc.exception))
        self.assertEqual(self.g.thumbnailCount, 0)
        self.assertFalse((out / "previews").exists())
        self.assertFalse((out / "lightroom-manifest.csv").exists())
        self.assertEqual(self.counts(), [0, 0, 0])
        reasons = [("P2", "离线"), ("P3", "未导入")]
        retry = self.request_export(selection=self.rating_scope("all", skip=reasons))
        self.assertEqual(self.g.thumbnailCount, 1)
        manifest = json.loads(scan_lightroom_manifest(retry, retry.parent).read_bytes())
        self.assertEqual([s["reason"] for s in manifest["selection"]["skipped"]], ["离线", "未导入"])
        self.assertEqual(manifest["photos"][0]["uuid"], "id-1")

    def test_ratings_refuse_video_copy_duplicate_empty_or_mixed_request(self):
        self.g.thumbnailCount = 0
        self.lua.execute('''c=import("LrApplication").activeCatalog()
            c:findPhotoByUuid("id-1").video=true
            c:findPhotoByUuid("id-3").master=c:findPhotoByUuid("id-2")''')
        scope = self.rating_scope()
        with self.assertRaisesRegex(RuntimeError, "虚拟副本或视频"):
            self.request_export(selection=scope)
        self.lua.execute('''c:findPhotoByUuid("id-1").video=false
            c:findPhotoByUuid("id-3").master=nil
            c:findPhotoByUuid("id-3").localIdentifier=1''')
        with self.assertRaisesRegex(RuntimeError, "重复引用"):
            self.request_export(selection=scope)
        with self.assertRaises(ValueError):
            self.request_export(selection=scope, source_folder=self.g.sourceFolder)
        with self.assertRaises(ValueError):
            self.request_export(selection={**scope, "photos": []})
        self.assertEqual(self.g.thumbnailCount, 0)

    def test_culling_handoff_rejects_missing_extra_duplicate_changed_or_swapped_sources(self):
        path = self.request_export(selection=self.rating_scope())
        with path.open(encoding="utf-8", newline="") as f:
            a, b = list(csv.DictReader(f))
        for rows in ([a], [a, b, {**a, "source_path": self.g.sourcePath(2)}],
                     [{**a, "source_path": b["source_path"]}, {**b, "source_path": a["source_path"]}],
                     [a, {**b, "uuid": a["uuid"]}], [a, {**b, "selection_digest": "0" * 64}],
                     [a, {**b, "preview_path": a["preview_path"]}],
                     [a, {**b, "catalog_id": "other"}], [a, {**b, "source_path": a["source_path"]}]):
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=a)
                writer.writeheader()
                writer.writerows(rows)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                scan_lightroom_manifest(path, path.parent)
            self.assertFalse((path.parent / "manifest.json").exists())

    def test_old_plugin_rejects_ratings_request_instead_of_exporting_current_selection(self):
        def legacy(url):
            request = Path(self.g.requestHome) / "PortraitBatchEdit/requests" / url.rsplit("/", 1)[1]
            pending = request / "pending.csv"
            with pending.open(encoding="utf-8", newline="") as f:
                row, = csv.DictReader(f)
            self.assertNotIn("source_folder", row)
            self.assertEqual(row["scope"], "paths")
            (request / "error.txt").write_text("无效的预览请求", "utf-8")
            pending.rename(request / "failed")

        with patch.object(Path, "home", return_value=Path(self.g.requestHome)), \
             patch("portrait_edit.lightroom_export._open_lightroom", side_effect=legacy):
            with self.assertRaisesRegex(RuntimeError, "重新载入"):
                export_lightroom(selection=self.rating_scope())

    def with_plugin(self, fn, *args, **kwargs):
        handler = self.lua.execute((PLUGIN / "ExportRequest.lua").read_text("utf-8")).URLHandler
        def deliver(url):
            self.assertRegex(url, r"/(copies|export)/req-")
            handler(url)
            handler(url)

        with patch.object(Path, "home", return_value=Path(self.g.requestHome)), \
             patch("portrait_edit.lightroom_export._open_lightroom", side_effect=deliver):
            return fn(*args, **kwargs)

    def request_render(self, phase, reviewed=()):
        return self.with_plugin(_render, self.job.resolve(), self.job.resolve(), phase, *verified_steps(self.job), reviewed)

    def adobe(self, command, **options):
        if command not in ("preview", "check"):
            options.setdefault("run", "run-001")
        options.setdefault("actions", ["masked_tone"])
        return self.with_plugin(execute, self.job, command, **options)

    def adobe_plan(self):
        for p in self.plan["photos"][:2]:
            p["local_adjustments"] = [dict(target="background", status="proposed_not_applied",
                location="墙", observation="亮", instruction="暗一些", stop_when="脸部不变",
                adobe_action=dict(action="masked_tone", selection="background", options=dict(exposure=-0.1)))]
        self.plan["photos"][1]["photoshop_review"] = [dict(decision="retouch", location="脸颊",
            observation="散在小痘", instruction="整图试修", stop_when="保留毛孔",
            adobe_action=dict(action="remove_blemishes", scope="whole_image"))]
        self.compile_plan()

    def auto_cli(self, *args):
        out = io.StringIO()
        with patch("sys.argv", ["portrait-edit", "auto", *map(str, args)]), redirect_stdout(out):
            self.with_plugin(main)
        return json.loads(out.getvalue())

    def test_auto_report_to_final_uses_rendered_copies_and_saved_options(self):
        self.rating_scope("all")
        report = self.job / "report.html"
        report.write_text("offline", "utf-8")
        root = self.job / "成片, 输出"
        stats = self.auto_cli("start", "--input", report)
        self.assertEqual(stats["status"], "choose_stars")
        self.assertEqual(stats["counts"]["5"], 2)
        inputs = {Path(self.g.sourcePath(i)): Path(self.g.sourcePath(i)).read_bytes() for i in range(1, 4)}
        prepared = self.auto_cli("start", "--input", report, "--snapshot", stats["snapshot"], "--stars", "5",
                                 "--format", "JPG", "--quality", "83", "--destination", root)
        job = Path(prepared["job"])
        self.assertEqual(prepared["status"], "needs_visual_plan")
        self.assertEqual(json.loads(Path(prepared["index"]).read_bytes())["photo_count"], 2)
        self.assertFalse(root.exists())
        with self.assertRaisesRegex(ValueError, "逐张"):
            automatic.preview(job, confirmed=True)
        # Supply the same JSON that the active conversation would write after inspecting these previews.
        photos = json.loads(Path(prepared["manifest"]).read_bytes())["photos"]
        self.assertEqual([p["uuid"] for p in photos], ["id-1", "id-3"])
        self.plan["photos"] = [dict(source_path=p["source_path"], preview_path=p["preview_path"],
                                    style_group="A", global_settings={"Exposure2012": i * 0.5})
                               for i, p in enumerate(photos)]
        self.plan["style_groups"] = self.plan["style_groups"][:1]
        Path(prepared["plan"]).write_text(json.dumps(self.plan), "utf-8")
        self.assertEqual(self.auto_cli("preview", "--job", job)["status"], "awaiting_preview_confirmation")
        self.assertEqual(self.counts(), [0, 0, 0])
        reviewed = self.auto_cli("preview", "--job", job, "--confirmed")
        self.assertEqual(reviewed["status"], "awaiting_review")
        self.assertTrue(Path(reviewed["comparison"]).is_file())
        self.assertEqual(self.counts(), [1, 0, 0])
        run = reviewed["run"]
        with self.assertRaisesRegex(ValueError, "明确认可"):
            automatic.finish(job, run)
        with self.assertRaisesRegex(ValueError, "审阅代表照"):
            automatic.export(job, run)
        self.assertFalse(root.exists())
        self.assertEqual(self.counts(), [1, 0, 0])
        self.g.answer = "cancel"
        with self.assertRaisesRegex(RuntimeError, "取消"):
            self.with_plugin(automatic.finish, job, run, reviewed=True)
        self.assertFalse(root.exists())
        self.g.answer = "ok"
        result = self.auto_cli("finish", "--job", job, "--run", run, "--reviewed")
        self.assertEqual(self.counts(), [1, 0, 1])
        self.assertEqual((result["status"], result["format"], result["quality"]), ("delivered", "jpeg", 83))
        delivery = json.loads(Path(result["manifest"]).read_bytes())
        folder = Path(result["directory"])
        self.assertEqual(folder, root / "export-001" / "photos")
        self.assertEqual(len(list(folder.iterdir())), 2)
        self.assertEqual([p["representative"] for p in delivery["photos"]], [True, False])
        self.assertEqual([p["uuid"] for p in delivery["photos"]], ["id-1", "id-3"])
        for i, p in enumerate(delivery["photos"]):
            path = folder / p["file_name"]
            self.assertEqual(p["source_path"], self.g.sourcePath(1 + 2 * i))
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), p["sha256"])
            with Image.open(path) as image:
                self.assertEqual((image.format, image.size), ("JPEG", (20, 40)))
                self.assertAlmostEqual(image.getpixel((0, 0))[0], 90 + i * 30, delta=3)
        self.assertEqual(inputs, {p: p.read_bytes() for p in inputs})
        repeat = self.auto_cli("export", "--job", job, "--run", run)
        self.assertNotEqual(repeat["directory"], result["directory"])
        self.assertEqual(Path(repeat["manifest"]).read_bytes(), Path(result["manifest"]).read_bytes())
        alternate = self.auto_cli("export", "--job", job, "--run", run, "--format", "PNG")
        self.assertIsNone(alternate["quality"])
        self.assertEqual(Path(alternate["directory"]), root / "export-003" / "photos")
        self.assertEqual(json.loads((job / "auto.json").read_bytes())["output"]["quality"], 83)
        self.assertEqual(self.counts(), [1, 0, 1])

    def framing_plan(self, mode="deliver"):
        self.plan["framing"] = {"mode": mode, "ratios": ["original", "1:1", "full"]}
        for photo in self.plan["photos"]:
            photo["framing"] = dict(shot="half", series="室内", reason="保留脸和手",
                                    anchor=[.5,.4], subjects=[dict(id="P1", box=[.2,.18,.8,.9],
                                        protect=[dict(label="脸", box=[.4,.29,.6,.48])])])
        self.compile_plan()

    def test_framing_real_proofs_delivery_versions_and_repeat(self):
        self.framing_plan()
        before = self.auto_cli("preview", "--job", self.job)
        self.assertFalse(before["framing"]["blocked"])
        self.assertEqual(self.counts(), [0, 0, 0])
        preview = self.auto_cli("preview", "--job", self.job, "--confirmed")
        self.assertEqual(self.counts(), [1, 0, 1])
        self.assertIn("裁剪样片", Path(preview["comparison"]).read_text("utf-8"))
        proofs = preview["framing_proofs"]["id-1"]
        self.assertEqual(len(proofs), 3)
        self.assertEqual(proofs[1]["spec"]["size"], [20, 20])
        for proof in proofs:
            with Image.open(proof["path"]) as img:
                self.assertEqual(list(img.size), proof["spec"]["size"])
        with self.assertRaisesRegex(ValueError, "明确认可"):
            automatic.finish(self.job, preview["run"])
        self.assertFalse((self.job / "final").exists())
        result = self.auto_cli("finish", "--job", self.job, "--run", preview["run"], "--reviewed", "--format", "png")
        self.assertEqual((result["photo_count"], result["file_count"]), (3, 9))
        photos = load_json(result["manifest"])["photos"]
        self.assertEqual(len({p["file_name"] for p in photos}), 9)
        self.assertEqual([p["framing"]["ratio"] for p in photos[:3]], ["original", "1:1", "full"])
        for item, proof in zip(photos, proofs):
            self.assertEqual(item["framing"], proof["spec"])
            with Image.open(Path(result["directory"]) / item["file_name"]) as img:
                self.assertEqual(list(img.size), proof["spec"]["size"])
        self.assertEqual(photos[2]["sha256"], photos[2]["input_sha256"])
        self.assertIsNone(self.g.settings(1, True).CropTop)
        self.assertEqual(self.counts(), [1, 1, 1])
        self.assertEqual(Path(automatic.export(self.job, preview["run"], file_format="png")["manifest"]).read_bytes(),
                         Path(result["manifest"]).read_bytes())
        self.plan["photos"][1]["framing"]["anchor"] = [.53, .41]
        self.compile_plan()
        with self.assertRaisesRegex(ValueError,"构图已改变"):
            automatic.export(self.job, preview["run"])
        self.assertIn("代表照", self.apply("apply"))

    def test_studio_lua_delivery_inspection_client_scope_and_integrity(self):
        from portrait_edit.studio import desk, feedback, library, packages
        from portrait_edit.formats import digest
        self.framing_plan()
        self.plan["framing"]["ratios"] = ["full", "4:5", "1:1"]
        self.compile_plan()
        preview = self.with_plugin(automatic.preview, self.job, confirmed=True)
        run = preview["run"]
        self.assertEqual(desk.board(self.job, run=run)["count"], 2)
        with self.assertRaisesRegex(ValueError, "审阅"):
            packages.pack(self.job,run)
        output = self.with_plugin(automatic.finish, self.job, run, reviewed=True)
        self.assertEqual(library.describe(self.job,run=run)["done"],3)
        result = packages.pack(self.job,run,watermark="P")
        self.assertEqual(result["file_count"],18)
        for preset, values in result["sets"].items():
            path = Path(result["directory"]) / values["manifest"]
            rows = load_json(path)["photos"]
            self.assertEqual(len(rows),3)
            self.assertTrue(all(p["framing"]["ratio"] == values["ratio"] for p in rows))
            if preset == "proof":
                self.assertEqual(load_json(path)["watermark"], "P")
            if preset == "print":
                self.assertEqual(desk.board(self.job,delivery=path)["count"],3)
        result = desk.board(self.job, delivery=output["manifest"])
        self.assertEqual(len(load_json(result["inspection"])["findings"]),9)
        gallery = desk.board(self.job, delivery=output["manifest"], client=True)
        page = Path(gallery["page"]).read_text("utf-8")
        for leak in (str(self.job), "file://", "同名", "id-1", "测试用户", "catalog_id"):
            self.assertNotIn(leak, page)
        self.assertEqual(len(list(Path(gallery["share"]).rglob("*"))),11)
        with Image.open(Path(gallery["share"]) / "images/001.jpg") as proof:
            self.assertFalse(proof.getexif())
        mapping = load_json(gallery["mapping"])
        token = next(k for k, row in mapping["photos"].items() if row["uuid"]=="id-2" and row["ratio"]=="1:1")
        data = dict(schema_version="studio-feedback/1", board=digest(mapping), mix={},
                    photos=[dict(id=token, favorite=True, notes=[dict(box=[.2,.3,.4,.5],text="再暗一点")])])
        edits = self.job / "edits.json"
        edits.write_text(json.dumps(data),"utf-8")
        out = feedback.feedback(self.job, edits, mapping=gallery["mapping"])
        self.assertEqual(out["favorites"][0]["source_path"], self.g.sourcePath(2))
        self.assertAlmostEqual(out["requests"][0]["polygon"][2][1]-out["requests"][0]["polygon"][0][1], .1)
        self.assertEqual(self.counts(), [1,1,1])
        index = library.index(self.job)
        self.assertEqual(index["count"],2)
        overview = Path(index["page"]).read_text("utf-8")
        self.assertIn("客户看样", overview)
        self.assertIn("成片巡检", overview)
        changed = load_json(output["manifest"])
        changed["photos"][0]["file_name"] = "../unrelated.jpg"
        Path(output["manifest"]).write_text(json.dumps(changed), "utf-8")
        with self.assertRaisesRegex(ValueError, "不匹配"):
            desk.board(self.job, delivery=output["manifest"], client=True)

    def test_studio_partial_delivery_and_unknown_metadata_do_not_grant_approval(self):
        from portrait_edit.studio import packages
        self.lua.execute("""
          local p = import("LrApplication").activeCatalog():findPhotoByUuid("id-1")
          local old = p.getRawMetadata
          function p:getRawMetadata(k)
              if k == "lens" then error("unsupported") end
              if k == "cameraModel" then return "机身, A" end
              return old(self, k)
          end
        """)
        path = self.request_export()
        rows = load_json(scan_lightroom_manifest(path,path.parent))["photos"]
        self.assertEqual(rows[0]["camera_model"], "机身, A")
        self.assertNotIn("lens",rows[0])
        first = self.with_plugin(automatic.preview,self.job,confirmed=True)
        with patch("portrait_edit.studio.desk.board",side_effect=ValueError("模拟巡检错误")):
            final = self.with_plugin(automatic.finish,self.job,first["run"],reviewed=True,audit=True)
        self.assertEqual(final["status"], "delivered")
        self.assertIn("巡检错误",final["inspection_error"])
        self.assertTrue(Path(final["directory"]).is_dir())
        with self.assertRaisesRegex(ValueError, "打样"):
            packages.pack(self.job,first["run"],preset=["hd","avatar"])
        self.assertFalse(list((self.job/"final").glob("package-*")))
        with self.assertRaisesRegex(ValueError, "水印"):
            packages.pack(self.job,first["run"],preset=["proof"],watermark="")
        self.assertEqual(packages.pack(self.job,first["run"],preset=["hd"])["file_count"],3)

    def test_studio_lua_variants_mix_and_learning_confirmation(self):
        from portrait_edit.studio import desk, feedback, learning, versions
        from portrait_edit.formats import digest
        options = self.with_plugin(versions.variants, self.job, confirmed=True)["versions"]
        self.assertEqual(self.counts(), [3,0,3])
        comparisons = [(o["job"], o["preview"]["run"]) for o in options]
        board = desk.board(self.job,compare=comparisons)
        mapping = load_json(board["mapping"])
        self.assertEqual(set(mapping["mix"]["A"]),{"natural","airy","cinema"})
        changes = dict(schema_version="studio-feedback/1", board=digest(mapping), photos=[],
                       mix={"A":{"natural":1,"airy":1}})
        edits = self.job / "mix.json"
        edits.write_text(json.dumps(changes),"utf-8")
        result = feedback.feedback(self.job,edits)
        updated = versions.Project(result["job"])
        self.assertAlmostEqual(updated.normal["photos"][0]["global_settings"]["Exposure2012"], .12)
        self.assertEqual(self.counts(), [3,0,3])
        version, run = comparisons[0]
        sample = [(version,run,"A"),(version,run,"B")]
        with self.assertRaisesRegex(ValueError, "审阅"):
            learning.learn(example=sample, scene="family")
        self.with_plugin(automatic.finish, version, run, reviewed=True)
        with patch.object(Path, "home", return_value=Path(self.g.requestHome)):
            suggestion = learning.learn(example=sample, scene="family")
            self.assertAlmostEqual(suggestion["deltas"]["Exposure2012"], .08)
            self.assertFalse(memory.profiles()["profiles"])
            with self.assertRaisesRegex(ValueError, "不同原片"):
                learning.learn(example=sample*2, scene="family")
            saved = learning.learn(example=sample, scene="family", profile="家庭", confirmed=True)
            self.assertEqual(saved["status"], "saved")
            self.assertAlmostEqual(memory.profile_summary("家庭")["deltas"]["Exposure2012"], .08)

    def test_framing_blocks_risks_and_changed_proofs_before_batch(self):
        self.framing_plan()
        self.plan["photos"][1]["framing"]["overrides"] = {"original":dict(center=[.5,.5],scale=.45,angle=0)}
        self.compile_plan()
        self.assertEqual(automatic.preview(self.job)["status"], "needs_framing_changes")
        with self.assertRaisesRegex(ValueError, "保留面积"):
            self.with_plugin(automatic.preview, self.job, confirmed=True)
        self.assertEqual(self.counts(), [0,0,0])
        self.framing_plan()
        sample = self.with_plugin(automatic.preview, self.job, confirmed=True)
        Path(sample["framing_proofs"]["id-1"][0]["path"]).write_bytes(b"corrupt test sample")
        with self.assertRaisesRegex(ValueError, "样片已改变"):
            self.with_plugin(automatic.finish, self.job, sample["run"], reviewed=True)
        self.assertEqual(self.counts(), [1,0,1])

    def test_framing_suggestion_never_crops_delivery(self):
        prior = (self.job / "output/apply-plan.csv").read_bytes()
        self.framing_plan("suggest")
        self.assertEqual(prior, (self.job / "output/apply-plan.csv").read_bytes())
        preview = self.with_plugin(automatic.preview, self.job, confirmed=True)
        self.assertNotIn("framing_proofs", preview)
        result = self.with_plugin(automatic.finish, self.job, preview["run"], reviewed=True, file_format="png")
        items = load_json(result["manifest"])["photos"]
        self.assertEqual(len(items), 3)
        self.assertTrue(all(p["size"] == [20,40] and p["sha256"] == p["input_sha256"] for p in items))

    def test_framing_desktop_coordinates_and_approved_render(self):
        self.framing_plan()
        args = self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=self.mock_desktop_render):
            preview = self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop")
            self.assertEqual(preview["photoshop"][0]["size"], [20,40])
            review = self.review_renders(preview)
            first = review["photoshop"][0]
            approved = self.auto_cli("photoshop", *args, "--accept", first["check_key"])
            with Image.open(approved["framing_proofs"]["id-1"][1]["path"]) as image:
                self.assertEqual(image.getpixel((10,10)), (122,17,16))
            batch = self.review_renders(self.auto_cli("finish", *args, "--reviewed", "--photoshop"))
            self.auto_cli("photoshop", *args, "--reject", batch["photoshop"][1]["check_key"])
            done = self.auto_cli("export", *args, "--format", "png")
        self.assertEqual((done["photoshop_count"], done["full_size_count"], done["file_count"]), (1,3,9))
        items = load_json(done["manifest"])["photos"]
        for i, expected in ((1,(122,17,16)),(4,(110,20,30))):
            with Image.open(Path(done["directory"]) / items[i]["file_name"]) as image:
                self.assertEqual(image.getpixel((10,10)), expected)
                self.assertEqual(image.size, (20,20))

    def test_framing_memory_and_hand_crop_only(self):
        self.framing_plan()
        review = self.with_plugin(automatic.preview, self.job, confirmed=True)
        with patch.object(Path, "home", return_value=Path(self.g.requestHome)):
            self.assertFalse(memory.profiles()["profiles"])
            memory.remember(profile="构图", job=self.job, group="A", framing="original",
                            run=review["run"], confirmed=True)
            info = memory.profiles(profile="构图")
            self.assertIn("original", info["framing"]["half"])
            self.assertNotIn("source_path", str(info))
            self.assertFalse(info["deltas"])
            frozen = style.prepare(self.job, preferences="构图")
            memory.forget(profile="构图", reset=True, confirmed=True)
        self.plan["style"] = {"input_key":frozen["input_key"],"observations":{}}
        for p in self.plan["photos"]:
            p["framing"]["memory_weight"] = .7
            p["style_match"] = dict(references=[], reason="仅构图", memory_weight=0, delta={})
        self.compile_plan()
        normalized = load_json(self.job / "output/normalized-plan.json")
        self.assertIn("同景别构图偏好", str(normalized["photos"][0]["frame_plan"]))
        self.g.settings(1,True).CropTop = .05
        self.g.settings(1,True).Texture = 9
        self.framing_plan()
        result = self.with_plugin(style_sync.sync, self.job, run=review["run"], group=["A"], framing=True)
        self.assertEqual(result["status"], "needs_framing_observation")
        new = Path(result["job"])
        with self.assertRaisesRegex(ValueError, "hand_target"):
            automatic.preview(new)
        raw = load_json(result["plan"])
        raw["photos"][0]["framing"]["hand_target"] = {"original": dict(x=.49, y=.38, height=.84)}
        Path(result["plan"]).write_text(json.dumps(raw),"utf-8")
        before = automatic.preview(new)
        self.assertEqual(before["status"],"awaiting_preview_confirmation")
        prepared = load_json(new / "output/normalized-plan.json")
        self.assertNotIn("Texture",prepared["photos"][0]["global_settings"])
        self.assertIn("同步同景别",str(prepared["photos"][1]["frame_plan"]))
        self.assertEqual(self.counts(), [1,0,1])
        sample = self.with_plugin(automatic.preview, new, confirmed=True)
        self.assertEqual(sample["status"], "awaiting_review")
        self.assertEqual(self.counts(), [2,0,2])
        # A subsequent slider-only sync must retain the approved geometry and not reuse the old receipt.
        self.lua.execute('local c=import("LrApplication").activeCatalog(); '
                         'c:findPhotoByUuid("id-1").copies[2].settings.Texture=5')
        sync = self.with_plugin(style_sync.sync, new, run=sample["run"], group=["A"], slider=["Texture"])
        after = load_json(Path(sync["job"]) / "output/normalized-plan.json")
        for a,b in zip(prepared["photos"], after["photos"]):
            self.assertEqual(a["frame_plan"]["variants"]["original"]["selected"]["box"],
                             b["frame_plan"]["variants"]["original"]["selected"]["box"])

    def test_auto_export_formats_quality_and_failure_recovery(self):
        preview = self.with_plugin(automatic.preview, self.job, confirmed=True)
        run = preview["run"]
        with self.assertRaisesRegex(ValueError, "无损"):
            self.with_plugin(automatic.finish, self.job, run, reviewed=True, file_format="png", quality=92)
        self.assertEqual(self.counts(), [1, 0, 1])
        with patch("portrait_edit.delivery._encode", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.with_plugin(automatic.finish, self.job, run, reviewed=True)
        failed = self.job / "final/export-001"
        self.assertTrue((failed / "photos.partial").is_dir())
        self.assertFalse((failed / "photos").exists())
        self.assertFalse((failed / "delivery.json").exists())
        self.assertEqual(self.counts(), [1, 1, 1])
        self.g.failRender = True
        tables = []
        for fmt, quality in (("jpeg", 30), ("jpg", 98), ("png", None), ("tif", None), ("webp", 85)):
            options = () if quality is None else ("--quality", quality)
            result = self.auto_cli("export", "--job", self.job, "--run", run, "--format", fmt, *options)
            self.assertEqual((result["photo_count"], result["quality"]), (3, quality))
            manifest = json.loads(Path(result["manifest"]).read_bytes())
            self.assertEqual(len({p["file_name"] for p in manifest["photos"]}), 3)
            for p in manifest["photos"]:
                with Image.open(Path(result["directory"]) / p["file_name"]) as image:
                    self.assertEqual(image.format, result["format"].upper())
                    self.assertEqual(image.size, (20, 40))
                    if image.format == "JPEG":
                        tables.append(image.quantization)
                    if image.format == "PNG":
                        self.assertEqual(p["input_sha256"], p["sha256"])
                    if image.format == "TIFF":
                        self.assertEqual(image.info["compression"], "tiff_lzw")
        self.assertNotEqual(tables[0], tables[3])
        self.assertTrue((failed / "photos.partial").is_dir())
        self.assertEqual(self.counts(), [1, 1, 1])

    def test_auto_export_rejects_changed_render_or_plan(self):
        self.adobe("preview", confirmed=True)
        self.adobe("batch", confirmed=True)
        folder = self.job / "runs/run-001"
        for phase in ("preview", "batch"):
            path = Path(json.loads((folder / (phase + ".json")).read_bytes())["photos"][0]["render_path"])
            original = path.read_bytes()
            Image.new("RGB", (20, 40), (2, 3, 4)).save(path)
            with self.assertRaisesRegex(ValueError, "已更改"):
                automatic.export(self.job, "run-001")
            path.write_bytes(original)
        self.plan["photos"][0]["global_settings"]["Exposure2012"] = 0.9
        self.compile_plan()
        with self.assertRaisesRegex(ValueError, "显影版本"):
            automatic.export(self.job, "run-001")
        self.assertFalse((self.job / "final").exists())

    def test_auto_all_representatives_still_needs_review(self):
        for i, p in enumerate(self.plan["photos"]):
            p["style_group"] = str(i)
        self.plan["style_groups"] = [dict(id=str(i), style_name="光线", rationale="测试") for i in range(3)]
        self.compile_plan()
        self.adobe("preview", confirmed=True)
        self.assertEqual(self.counts(), [1, 1, 1])
        with self.assertRaisesRegex(ValueError, "审阅代表照"):
            automatic.export(self.job, "run-001")
        result = self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True)
        self.assertEqual((result["photo_count"], result["quality"]), (3, 92))
        self.assertEqual(self.counts(), [1, 1, 1])

    def test_auto_export_adobe_requires_review_and_uses_last_verified_result(self):
        self.adobe_plan()
        task, = self.adobe("preview", confirmed=True)["queue"]
        self.adobe("start", key=task["key"], confirmed=True)
        png = self.job / "result.png"
        Image.new("RGB", (20, 40), (151, 22, 8)).save(png)
        self.adobe("done", key=task["key"], result=png)
        self.adobe("batch", confirmed=True)
        args = ("export", "--job", self.job, "--run", "run-001", "--format", "png")
        self.assertEqual(self.auto_cli(*args)["adobe_count"], 0)
        with self.assertRaisesRegex(ValueError, "尚未认可"):
            automatic.export(self.job, "run-001", include_adobe=True)
        queue = self.adobe("approve", key=task["key"], confirmed=True)["queue"]
        self.adobe("skipped", key=queue[1]["key"], reason="unnecessary")
        with self.assertRaisesRegex(ValueError, "未完成"):
            automatic.export(self.job, "run-001", include_adobe=True)
        self.adobe("skipped", key=queue[2]["key"], actions=["remove_blemishes"], reason="unnecessary")
        result = self.auto_cli(*args, "--include-adobe")
        self.assertEqual(result["adobe_count"], 1)
        first = json.loads(Path(result["manifest"]).read_bytes())["photos"][0]
        self.assertEqual(first["actions"], ["masked_tone"])
        self.assertEqual((Path(result["directory"]) / first["file_name"]).read_bytes(), png.read_bytes())

    def desktop_plan(self):
        for i, photo in enumerate(self.plan["photos"]):
            photo["photoshop_review"] = []
            if i < 2:
                photo["photoshop_review"].append(dict(
                    decision="retouch", location="背景", observation="孤立灰点", instruction="取旁边的墙面",
                    stop_when="看不到重复图案", photoshop_action=dict(
                        action="clone_patch", target=[0.4 + 0.1*i, 0.5], sample=[0.44 + 0.1*i, 0.5], radius=0.005)))
        self.compile_plan()
        return ("--job", self.job, "--run", "run-001")

    def mock_desktop_render(self, row, preview, steps, folder):
        self.assertNotEqual(row["render_path"], preview)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["executor"], "photoshop")
        png, psd, proof = folder / "retouch.png", folder / "retouch.psd", folder / "proof.png"
        Image.new("RGB", tuple(row["size"]), (122, 17, 16)).save(png)
        psd.write_bytes(b"mock layered file")
        proof.write_bytes(png.read_bytes())
        return {key: hashlib.sha256(path.read_bytes()).hexdigest()
                for key, path in (("sha256", png), ("psd_sha256", psd), ("proof_sha256", proof))}

    def assessment(self, entry, items=None):
        photo = next(p for p in self.plan["photos"] if p["source_path"] == entry["source_path"])
        return dict(review_key=entry["review_key"], composition="构图完整", tone="同光线组未见偏移",
                    observation="测试显影图复核", photoshop_review=photo["photoshop_review"] if items is None else items)

    def submit(self, decisions):
        path = self.job / "full-size.json"
        path.write_text(json.dumps({"photos": decisions}), "utf-8")
        return self.auto_cli("photoshop", "--job", self.job, "--run", "run-001", "--assess", path)

    def review_renders(self, state):
        self.assertEqual(state["status"], "needs_full_size_review")
        return self.submit([self.assessment(e) for e in state["photoshop"] if e["state"] == "full_size"])

    def test_photoshop_review_gates_separate_preview_and_batch_and_use_verified_png(self):
        args = self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=self.mock_desktop_render) as render:
            self.assertEqual(self.auto_cli("preview", "--job", self.job, "--photoshop")["photoshop_planned"], 2)
            render.assert_not_called()
            preview = self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop")
            self.assertEqual(preview["counts"], {"full_size": 2})
            render.assert_not_called()
            with self.assertRaisesRegex(ValueError, "尚未完成对照"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
            preview = self.review_renders(preview)
            self.assertEqual(preview["status"], "needs_photoshop_check")
            self.assertEqual(preview["counts"], {"inspect": 1, "keep": 1})
            first = preview["photoshop"][0]
            self.assertEqual(first["source_path"], self.g.sourcePath(1))
            self.assertIn("打开分层 PSD", Path(preview["comparison"]).read_text("utf-8"))
            with self.assertRaisesRegex(ValueError, "尚未完成对照"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
            with self.assertRaisesRegex(ValueError, "保留 --photoshop"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True)
            self.assertEqual(self.counts(), [1, 0, 1])
            review = self.auto_cli("photoshop", *args, "--accept", first["check_key"])
            self.assertEqual(review["status"], "awaiting_review")
            self.auto_cli("photoshop", *args, "--apply")
            self.assertEqual(render.call_count, 1)
            with self.assertRaisesRegex(ValueError, "明确认可"):
                self.with_plugin(automatic.finish, self.job, "run-001", photoshop=True)
            batch = self.auto_cli("finish", *args, "--reviewed", "--photoshop")
            self.assertEqual(self.counts(), [1, 1, 1])
            self.assertEqual(render.call_count, 1)
            with self.assertRaisesRegex(ValueError, "尚未完成对照"):
                automatic.export(self.job, "run-001")
            batch = self.review_renders(batch)
            self.assertEqual(batch["status"], "needs_photoshop_check")
            self.assertEqual(render.call_count, 2)
            second = batch["photoshop"][1]
            self.assertEqual(second["source_path"], self.g.sourcePath(2))
            self.assertNotEqual(second["check_key"], first["check_key"])
            with self.assertRaisesRegex(ValueError, "尚未完成对照"):
                automatic.export(self.job, "run-001")
            self.assertFalse((self.job / "final").exists())
            result = self.auto_cli("photoshop", *args, "--reject", second["check_key"])
            self.assertEqual(result["status"], "ready_for_export")
            final = self.auto_cli("export", *args, "--format", "png", "--audit")
            self.assertEqual(final["inspection"]["count"], 3)
            self.assertIn("精修", Path(final["inspection"]["page"]).read_text("utf-8"))
            self.assertEqual((final["photoshop_count"], final["adobe_count"]), (1, 0))
            photos = json.loads(Path(final["manifest"]).read_bytes())["photos"]
            self.assertEqual([p["photoshop"]["state"] for p in photos], ["accepted", "rejected", "keep"])
            self.assertEqual([p["actions"] for p in photos], [["clone_patch"], [], []])
            for p, original in zip(photos, [first["output"], second["input"], batch["photoshop"][2]["input"]]):
                self.assertEqual((Path(final["directory"]) / p["file_name"]).read_bytes(), Path(original).read_bytes())
            self.assertEqual(render.call_count, 2)
            self.assertEqual(self.auto_cli("export", *args)["photoshop_count"], 1)
            Path(first["output"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "点修结果"):
                automatic.export(self.job, "run-001")
            self.assertNotIn("photoshop_count", self.auto_cli("export", *args, "--lightroom-only"))

    def test_skin_strength_requires_new_proof_and_only_reviewed_layers_ship(self):
        args = self.desktop_plan()
        first, second, _ = self.plan["photos"]
        for i, photo in enumerate([first, second]):
            photo["photoshop_review"][0].update(location="面颊", photoshop_action=dict(
                action="skin_retouch", area="cheek", polygon=[[0.25, 0.45], [0.33, 0.42], [0.32, 0.51]],
                adjustments=dict(light=1+i)))
        self.compile_plan()
        def render(row, preview, steps, folder):
            self.assertEqual(steps[0]["action"], "skin_retouch")
            self.assertEqual(steps[0]["strength"], self.plan.get("retouch_strength", "natural"))
            checks = [dict(area="cheek", strength=steps[0]["strength"], detail_ratio=0.98,
                           light_delta=1.5, color_delta=0.35)]
            return dict(self.mock_desktop_render(row, preview, steps, folder), skin_checks=checks)

        with patch("portrait_edit.photoshop.render", side_effect=render) as host:
            preflight = self.auto_cli("preview", "--job", self.job, "--photoshop")
            self.assertEqual(preflight["retouch_strength"], "natural")
            self.assertEqual((preflight["skin_photos"], preflight["skin_regions"]), (2, 2))
            host.assert_not_called()
            run = self.auto_cli("preview", "--job", self.job, "--photoshop", "--confirmed")
            run = self.review_renders(run)
            old = run["photoshop"][0]["check_key"]
            self.auto_cli("photoshop", *args, "--accept", old)
            self.plan["retouch_strength"] = "refined"
            self.compile_plan()
            with self.assertRaisesRegex(ValueError, "重新试修"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
            self.assertEqual(self.counts(), [1, 0, 1])
            changed = self.review_renders(self.auto_cli("photoshop", *args, "--apply"))["photoshop"][0]
            self.assertNotEqual(changed["check_key"], old)
            self.auto_cli("photoshop", *args, "--accept", changed["check_key"])
            batch = self.auto_cli("finish", *args, "--reviewed", "--photoshop")
            batch = self.review_renders(batch)
            self.assertEqual(batch["status"], "needs_photoshop_check")
            page = Path(batch["comparison"]).read_text("utf-8")
            for term in ("同组肤色对照", "精致人像", "面颊", "细节强度比 0.98"):
                self.assertIn(term, page)
            self.auto_cli("photoshop", *args, "--reject", batch["photoshop"][1]["check_key"])
            delivery = self.auto_cli("export", *args, "--format", "png")
            self.assertEqual(delivery["skin_count"], 1)
            photos = json.loads(Path(delivery["manifest"]).read_bytes())["photos"]
            self.assertEqual([p["actions"] for p in photos], [["skin_retouch"], [], []])
            self.assertEqual(photos[0]["photoshop"]["skin_checks"][0]["strength"], "refined")
            self.assertEqual(photos[0]["photoshop"]["psd"], changed["psd"])
            self.assertEqual(host.call_count, 3)

    def test_photoshop_never_executes_missing_empty_manual_or_check_original(self):
        with patch("portrait_edit.photoshop.render") as render:
            with self.assertRaisesRegex(ValueError, "尚未评估"):
                self.with_plugin(automatic.preview, self.job, confirmed=True, photoshop=True)
            self.assertEqual(self.counts(), [0, 0, 0])
            for photo, decision in zip(self.plan["photos"], ["check_original", "retouch", None]):
                photo["photoshop_review"] = [dict(decision=decision, location="皮肤", observation="不确定",
                    instruction="Photoshop 去痘", stop_when="保留细节")] if decision else []
            self.compile_plan()
            preview = self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop")
            preview = self.review_renders(preview)
            self.assertEqual(preview["status"], "awaiting_review")
            done = self.auto_cli("finish", "--job", self.job, "--run", "run-001", "--photoshop", "--reviewed")
            self.assertEqual(self.review_renders(done)["status"], "ready_for_export")
            done = self.auto_cli("export", "--job", self.job, "--run", "run-001")
            self.assertEqual(done["status"], "delivered")
            self.assertEqual(done["photoshop_states"], {"keep": 1, "manual": 2})
            render.assert_not_called()

    def test_photoshop_failed_retry_and_changed_recipe_cannot_reuse_a_check(self):
        args = self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=RuntimeError("host unavailable")):
            failed = self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop")
            failed = self.review_renders(failed)
        self.assertEqual(failed["status"], "photoshop_incomplete")
        from portrait_edit.photoshop_run import execute as desktop
        old_key = failed["photoshop"][0]["check_key"]
        with self.assertRaisesRegex(ValueError, "尚无可采用"):
            desktop(self.job, "run-001", accept=[old_key])
        with patch("portrait_edit.photoshop.render", side_effect=self.mock_desktop_render):
            retry = self.auto_cli("photoshop", *args, "--apply")["photoshop"][0]
            self.assertNotEqual(retry["check_key"], old_key)
            self.auto_cli("photoshop", *args, "--accept", retry["check_key"])
            self.plan["photos"][0]["photoshop_review"][0]["photoshop_action"]["radius"] = 0.007
            self.compile_plan()
            with self.assertRaisesRegex(ValueError, "重新试修"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
            changed = self.review_renders(self.auto_cli("photoshop", *args, "--apply"))["photoshop"][0]
            self.assertEqual(changed["state"], "inspect")
            self.assertNotEqual(changed["output"], retry["output"])
            self.assertTrue(Path(retry["output"]).is_file())
            with self.assertRaisesRegex(ValueError, "已失效"):
                desktop(self.job, "run-001", accept=[retry["check_key"]])

    def test_full_size_can_discard_and_add_candidates_but_never_cross_photos(self):
        args = self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=self.mock_desktop_render) as host:
            run = self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop")
            first, other = run["photoshop"]
            self.assertNotEqual(first["review_key"], other["review_key"])
            self.assertEqual(first["size"], [20, 40])
            self.assertEqual(first["steps"][0]["action"], "clone_patch")
            self.assertFalse(other["steps"])
            crop = self.auto_cli("photoshop", *args, "--crop", first["review_key"], 10, 21)["crops"][0]
            self.assertEqual(crop["box"], [0, 0, 20, 40])
            with Image.open(crop["input"]) as image, Image.open(first["input"]) as original:
                self.assertEqual(image.tobytes(), original.tobytes())
            result = self.submit([self.assessment(first, [])])
            self.assertEqual(result["counts"], {"keep": 1, "full_size": 1})
            host.assert_not_called()
            with self.assertRaisesRegex(ValueError, "尚未完成"):
                self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
            action = dict(action="portrait_detail", area="iris", adjustments=dict(light=1),
                          polygon=[[.25, .3], [.28, .3], [.28, .35], [.25, .35]])
            item = dict(self.plan["photos"][0]["photoshop_review"][0], photoshop_action=action, location="虹膜")
            assessment = self.assessment(other, [item])
            saved = self.job / "invalid.json"
            for rejected in ([assessment]*2, [dict(assessment, tone=" ")], [self.assessment(first)],
                             [dict(assessment, review_key="a"*64)], [dict(assessment, reviewed=True)]):
                saved.write_text(json.dumps(dict(photos=rejected)), "utf-8")
                with self.assertRaises(ValueError):
                    photoshop_run.execute(self.job, "run-001", assess=saved)
            host.assert_not_called()
            result = self.submit([assessment])
            self.assertEqual(host.call_args.args[0]["render_path"], other["input"])
            self.assertEqual(result["photoshop"][1]["layers"], {"P1.light": 100})
            self.assertEqual(result["photoshop"][1]["steps"][0]["strength"], "natural")
            with self.assertRaisesRegex(ValueError, "已更改"):
                Path(other["input"]).write_bytes(Path(first["input"]).read_bytes())
                photoshop_run.execute(self.job, "run-001", accept=[result["photoshop"][1]["check_key"]])

    def test_automatic_and_visual_layer_fallback_preserve_unrelated_edits(self):
        args = self.desktop_plan()
        self.plan["photos"][0]["photoshop_review"][0]["photoshop_action"] = dict(
            action="skin_retouch", area="cheek", adjustments=dict(smooth=2, light=1, red=-1),
            polygon=[[.2,.3], [.3,.3], [.3,.4], [.2,.4]])
        self.compile_plan()
        calls = []
        def worker(row, preview, steps, folder):
            calls.append((row["sha256"], steps[0]["_opacity"], steps[0].get("adjustments", {})))
            result = self.mock_desktop_render(row, preview, steps, folder)
            if "smooth" in steps[0].get("adjustments", {}):
                raise LayerIssue("P1.smooth", "纹理损失")
            return result
        with patch("portrait_edit.photoshop.render", side_effect=worker):
            preview = self.review_renders(self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop"))
            first = preview["photoshop"][0]
            self.assertEqual([c[1]["smooth"] for c in calls], [100, 50, 0])
            self.assertEqual(len({c[0] for c in calls}), 1)
            self.assertEqual(calls[-1][2], {"red": -1, "light": 1})
            self.assertEqual(first["state"], "inspect")
            with self.assertRaisesRegex(ValueError, "图层编号"):
                photoshop_run.execute(self.job, "run-001", reduce=[first["check_key"], "P1.smooth"])
            half = self.auto_cli("photoshop", *args, "--reduce", first["check_key"], "P1.color",
                                 "--reason", "脸色偏淡")["photoshop"][0]
            self.assertNotEqual(first["check_key"], half["check_key"])
            with self.assertRaisesRegex(ValueError, "已失效"):
                photoshop_run.execute(self.job, "run-001", accept=[first["check_key"]])
            revised = self.auto_cli("photoshop", *args, "--reduce", half["check_key"], "P1.color")
            last = revised["photoshop"][0]
            self.assertEqual(last["layers"], {"P1.light": 100, "P1.color": 0, "P1.smooth": 0})
            self.assertEqual(calls[-1][2], {"light": 1})
            self.assertEqual(len(last["history"]), 4)
            page = Path(revised["comparison"]).read_text("utf-8")
            for step in last["history"]:
                psd = self.job / "runs/run-001" / step["folder"] / "retouch.psd"
                self.assertTrue(psd.is_file())
                self.assertEqual(str(psd), step["psd"])
                self.assertIn(psd.as_uri(), page)
            self.auto_cli("photoshop", *args, "--accept", last["check_key"])
            batch = self.review_renders(self.auto_cli("finish", *args, "--reviewed", "--photoshop"))
            remaining = batch["photoshop"][1]
            result = self.auto_cli("photoshop", *args, "--rollback", remaining["check_key"], "P1.patch")
            self.assertEqual(result["status"], "ready_for_export")
            self.assertEqual(result["photoshop"][1]["state"], "rejected")
            delivery = self.auto_cli("export", *args, "--profile", "social")
            self.assertEqual((delivery["full_size_count"], delivery["revised_count"]), (3, 2))
            photos = json.loads(Path(delivery["manifest"]).read_bytes())["photos"]
            self.assertEqual(photos[0]["photoshop"]["applied"][0]["adjustments"], {"light": 1})
            self.assertEqual(photos[1]["actions"], [])
            self.assertEqual(photos[0]["photoshop"]["psd"], last["psd"])

    def test_failure_without_layer_identity_stops_without_guessing(self):
        self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=ValueError("色彩配置已更改")) as worker:
            preview = self.review_renders(self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop"))
            self.assertEqual(worker.call_count, 1)
            self.assertEqual(preview["photoshop"][0]["state"], "failed")
            self.assertFalse(preview["photoshop"][0]["history"])
            self.assertEqual(self.counts(), [1, 0, 1])

    def test_revising_a_reviewed_representative_revokes_batch_without_new_copies(self):
        args = self.desktop_plan()
        with patch("portrait_edit.photoshop.render", side_effect=self.mock_desktop_render):
            trial = self.review_renders(self.auto_cli("preview", "--job", self.job, "--confirmed", "--photoshop"))
            first = trial["photoshop"][0]["check_key"]
            self.auto_cli("photoshop", *args, "--accept", first)
            batch = self.review_renders(self.auto_cli("finish", *args, "--reviewed", "--photoshop"))
            self.auto_cli("photoshop", *args, "--accept", batch["photoshop"][1]["check_key"])
            changed = self.auto_cli("photoshop", *args, "--reduce", first, "P1.patch")
            self.assertEqual(changed["status"], "needs_photoshop_check")
            self.assertEqual(len(changed["photoshop"]), 2)
            key = changed["photoshop"][0]["check_key"]
            state = self.auto_cli("photoshop", *args, "--accept", key)
            self.assertEqual(state["status"], "awaiting_review")
            with self.assertRaisesRegex(ValueError, "请审阅"):
                automatic.export(self.job, "run-001")
            done = self.auto_cli("finish", *args, "--reviewed", "--photoshop")
            self.assertEqual(done["photoshop_count"], 2)
            self.assertEqual(self.counts(), [1,1,1])

    def test_previous_completed_desktop_job_allows_export_but_requires_new_visual_checks_to_edit(self):
        args = self.desktop_plan()
        for p in self.plan["photos"]:
            p["photoshop_review"] = []
        self.compile_plan()
        self.adobe("preview", confirmed=True)
        self.adobe("batch", confirmed=True)
        folder = self.job / "runs/run-001"
        rows = {r["uuid"]:r for phase in ("preview", "batch")
                for r in json.loads((folder / f"{phase}.json").read_bytes())["photos"]}
        data = dict(schema_version="photoshop/1", records={}, batch=True)
        tasks = photoshop_run._tasks(verified_steps(self.job)[0], rows, folder, data)
        data["preview"] = photoshop_run._preview_version(tasks)
        (folder/"photoshop.json").write_text(json.dumps(data), "utf-8")
        self.assertEqual(self.auto_cli("export", *args)["photoshop_states"], {"keep": 3})
        with self.assertRaisesRegex(ValueError, "全尺寸复核"):
            self.with_plugin(automatic.finish, self.job, "run-001", reviewed=True, photoshop=True)
        upgraded = self.auto_cli("photoshop", *args, "--apply")
        self.assertEqual(upgraded["counts"], {"full_size": 2})
        self.assertEqual(self.counts(), [1,1,1])

    def test_adobe_queue_confirmations_result_verification_and_resume(self):
        self.adobe_plan()
        self.assertTrue(self.adobe("check")["lightroom_identity"])
        with self.assertRaisesRegex(ValueError, "明确确认"):
            self.adobe("preview")
        self.assertEqual(self.counts(), [0, 0, 0])
        preview = self.adobe("preview", confirmed=True)
        task, = preview["queue"]
        self.assertTrue(task["sample"])
        self.assertNotEqual(task["input"], self.plan["photos"][0]["preview_path"])
        with self.assertRaises(ValueError):
            self.adobe("batch")
        with self.assertRaises(ValueError):
            self.adobe("start", key=task["key"], confirmed=True, actions=[])
        self.adobe("start", key=task["key"], confirmed=True)
        with self.assertRaisesRegex(ValueError, "禁止重复"):
            self.adobe("start", key=task["key"], confirmed=True)
        result = self.job / "adobe-return.png"
        Image.new("RGB", (20, 20)).save(result)
        with self.assertRaisesRegex(ValueError, "尺寸"):
            self.adobe("done", key=task["key"], result=result)
        Image.new("RGB", (20, 40), (77, 20, 30)).save(result)
        done = self.adobe("done", key=task["key"], result=result)["queue"][0]
        self.assertEqual(Path(done["output"]).read_bytes(), result.read_bytes())
        batch = self.adobe("batch", confirmed=True)
        self.assertEqual(self.counts(), [1, 1, 1])
        self.assertEqual([e["state"] for e in batch["queue"]], ["done", "waiting_review", "unauthorized"])
        with self.assertRaises(ValueError):
            self.adobe("start", key=batch["queue"][1]["key"], confirmed=True)
        with self.assertRaises(ValueError):
            self.adobe("approve", key=task["key"])
        approved = self.adobe("approve", key=task["key"], confirmed=True)
        self.assertEqual(approved["queue"][1]["state"], "ready")
        second = approved["queue"][1]["key"]
        self.adobe("start", key=second, confirmed=True)
        both = ["masked_tone", "remove_blemishes"]
        self.assertEqual(self.adobe("queue", actions=both)["queue"][2]["state"], "waiting_input")
        with self.assertRaisesRegex(ValueError, "已用于其他步骤"):
            self.adobe("done", key=second, result=result)
        result = self.job / "adobe-return-2.png"
        Image.new("RGB", (20, 40), (96, 20, 30)).save(result)
        self.adobe("done", key=second, result=result)
        remaining = self.adobe("queue", actions=both)["queue"]
        self.assertEqual(remaining[2]["input"], remaining[1]["output"])
        self.assertTrue(remaining[2]["sample"])  # The representative didn't need blemish removal.
        self.adobe("review", key=remaining[2]["key"], actions=both, reason="manual")
        self.plan["photos"][1]["notes"] = "补充说明"
        self.compile_plan()
        resume = self.adobe("queue", actions=both)
        self.assertEqual([e["state"] for e in resume["queue"]], ["done","done","review"])
        self.assertIn("已手工处理或需人工介入", Path(resume["report"]).read_text("utf-8"))
        self.plan["photos"][1]["local_adjustments"][0]["adobe_action"]["options"]["exposure"] = -0.12
        self.compile_plan()
        self.assertEqual(self.adobe("queue")["queue"][1]["state"], "waiting_review")
        self.plan["photos"][0]["global_settings"]["Exposure2012"] = 0.4
        self.compile_plan()
        with self.assertRaisesRegex(ValueError, "显影版本已改变"):
            self.adobe("queue")

    def test_adobe_retry_requires_confirmation_and_disjoint_session(self):
        self.adobe_plan()
        task, = self.adobe("preview", confirmed=True)["queue"]
        key = task["key"]
        self.adobe("start", key=key, confirmed=True)
        with self.assertRaises(ValueError):
            self.adobe("retry", key=key, confirmed=True)
        self.adobe("failed", key=key, reason="remote")
        with self.assertRaises(ValueError):
            self.adobe("retry", key=key)
        retry, = self.adobe("retry", key=key, confirmed=True)["queue"]
        self.assertEqual(retry["state"], "ready")
        self.assertEqual(retry["attempt"], 2)
        self.assertNotEqual(task["session_key"], retry["session_key"])
        self.assertEqual(self.adobe("start", key=key, confirmed=True)["queue"][0]["session_key"], retry["session_key"])

    def test_adobe_tampering_or_example_cannot_start(self):
        self.adobe_plan()
        for name in ("adobe-steps.json", "normalized-plan.json", "apply-plan.csv"):
            path = self.job / "output" / name
            original = path.read_bytes()
            path.write_bytes(original.replace(b"id-1", b"id-9"))
            with self.assertRaisesRegex(ValueError, "不一致"):
                self.adobe("preview", confirmed=True)
            path.write_bytes(original)
        self.plan["example_only"] = True
        self.compile_plan()
        with self.assertRaisesRegex(ValueError, "样例"):
            self.adobe("preview", confirmed=True)
        self.assertEqual(self.counts(), [0, 0, 0])
        del self.plan["example_only"]
        self.compile_plan()
        task, = self.adobe("preview", confirmed=True)["queue"]
        Image.new("RGB", (20, 40)).save(task["input"])
        with self.assertRaisesRegex(ValueError, "内容或尺寸"):
            self.adobe("start", key=task["key"], confirmed=True)

    def test_copy_render_identity_retry_gate_and_settings(self):
        self.g.answer = "cancel"
        with self.assertRaisesRegex(RuntimeError, "取消"):
            self.request_render("preview")
        self.assertEqual(self.counts(), [0, 0, 0])
        self.g.answer = "ok"
        rows = self.request_render("preview")
        self.assertEqual([r["uuid"] for r in rows], ["id-1", "id-3"])
        self.assertEqual(self.counts(), [1, 0, 1])
        self.assertEqual(_load_phase(self.job.resolve(), "preview", *verified_steps(self.job)), rows)
        with self.assertRaisesRegex(RuntimeError, "代表照身份"):
            self.request_render("batch", rows[:1])
        self.assertEqual(self.counts(), [1, 0, 1])
        rest = self.request_render("batch", rows)
        self.assertEqual([r["uuid"] for r in rest], ["id-2"])
        self.assertEqual(self.counts(), [1, 1, 1])
        for r in rows + rest:
            with Image.open(r["render_path"]) as im:
                self.assertEqual(im.getpixel((0, 0))[0], 90 + 20 * (int(r["uuid"][-1]) - 1))
        self.g.settings(2, True).Texture = 7
        with self.assertRaisesRegex(RuntimeError, "已手调"):
            self.request_render("batch", rows)

    def test_copy_render_rejects_changed_copy_and_failed_rendition(self):
        self.g.failRender = True
        with self.assertRaisesRegex(RuntimeError, "render error"):
            self.request_render("preview")
        self.g.failRender = False
        self.g.changeOnRender = True
        with self.assertRaisesRegex(RuntimeError, "导出时照片发生变化"):
            self.request_render("preview")
        self.assertFalse((self.job / "preview.json").exists())
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_prompt_reports_empty_selection_missing_folder_and_cancel(self):
        self.lua.execute('c=import("LrApplication").activeCatalog(); c:setSelectedPhotos(nil, {})')
        out = self.job / "空的 工作目录"
        out.mkdir()
        with self.assertRaisesRegex(RuntimeError, "图库选中原片"):
            self.request_export(workdir=out)
        self.assertEqual(list(out.iterdir()), [])
        self.lua.execute('c:setSelectedPhotos(c:findPhotoByUuid("id-1"), {})')
        with self.assertRaisesRegex(RuntimeError, "未收录"):
            self.request_export(workdir=out, source_folder=self.job / "unknown")
        self.g.cancelProgress = True
        with self.assertRaisesRegex(RuntimeError, "已取消"):
            self.request_export(workdir=out)
        self.assertFalse((out / "lightroom-manifest.csv").exists())
        with self.assertRaisesRegex(FileExistsError, "工作目录已有文件"):
            self.request_export(workdir=out)
        self.assertEqual(self.counts(), [0, 0, 0])

    def test_unclaimed_request_expires_and_stalled_export_is_not_accepted(self):
        job = self.job / "pending-job"
        with patch.object(Path, "home", return_value=Path(self.g.requestHome)), \
             patch("portrait_edit.lightroom_export.time.sleep"), \
             patch("portrait_edit.lightroom_export.time.monotonic", side_effect=count(0, 15)), \
             patch("portrait_edit.lightroom_export._open_lightroom") as dispatch:
            with self.assertRaisesRegex(TimeoutError, "未接收"):
                export_lightroom(workdir=job)
            self.assertGreater(dispatch.call_count, 1)
            self.assertEqual(len({call.args[0] for call in dispatch.call_args_list}), 1)
            info = self.lua.execute((PLUGIN / "Info.lua").read_text("utf-8"))
            handler = self.lua.execute((PLUGIN / info.URLHandler).read_text("utf-8")).URLHandler
            handler(dispatch.call_args.args[0])  # A late URL cannot resurrect an expired request.
            self.assertEqual(list(job.iterdir()), [])

            def stall(url):
                request = Path(self.g.requestHome) / "PortraitBatchEdit/requests" / url.rsplit("/", 1)[1]
                (request / "pending.csv").rename(request / "running.csv")
                (job / "lightroom-manifest.tmp").write_text("partial", encoding="utf-8")

            dispatch.side_effect = stall
            with self.assertRaisesRegex(TimeoutError, "已接收请求"):
                export_lightroom(workdir=job)
            self.assertTrue((job / "lightroom-manifest.tmp").is_file())
            self.assertFalse((job / "lightroom-manifest.csv").exists())

    def test_preview_approval_retries_and_masters(self):
        self.assertIn("代表照", self.apply("apply"))
        self.assertEqual(self.counts(), [0, 0, 0])
        self.g.answer = "cancel"
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.counts(), [0, 0, 0])
        self.g.answer = "ok"
        self.g.failApply = True
        self.assertIn("simulated write failure", self.apply("preview"))
        self.assertEqual(self.counts(), [1, 0, 0])
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.counts(), [1, 0, 1])
        self.g.answer = "cancel"
        self.assertFalse(self.apply("apply"))
        self.assertEqual(self.counts(), [1, 0, 1])
        self.g.answer = "ok"
        self.assertFalse(self.apply("apply"))
        self.assertFalse(self.apply("apply"))
        self.assertEqual(self.counts(), [1, 1, 1])
        for i in range(1, 4):
            self.assertEqual(self.g.settings(i, False).Exposure2012, 0.2)
            self.assertAlmostEqual(self.g.settings(i, True).Exposure2012, (i - 1) / 3)
            self.assertEqual(self.g.settings(i, True).Texture, 3)
        self.plan["photos"][1]["global_settings"]["Exposure2012"] = 0.8
        self.compile_plan()
        self.assertIn("代表照", self.apply("apply"))
        self.assertEqual(self.counts(), [1, 1, 1])

    def test_lens_correction_uses_each_copys_metadata_even_without_a_tone_edit(self):
        self.lua.execute('''
            local catalog = import("LrApplication").activeCatalog()
            for i = 1, 3 do
                local p = catalog:findPhotoByUuid("id-" .. i)
                p.cameraModel = "Camera <A>"
                p.lens = ({"35mm, F2", "85mm F1.8"})[i]
                p.settings.AutoLateralCA = i == 2
                p.settings.LensProfileEnable = 0
                p.settings.EnableLensCorrections = false
            end
        ''')
        result = self.request_export()
        self.job = result.parent
        self.manifest = load_json(scan_lightroom_manifest(result, self.job))
        for item, photo in zip(self.plan["photos"], self.manifest["photos"]):
            item.update(preview_path=photo["preview_path"], global_settings={})
        self.compile_plan()
        out = self.job / "output"
        plan = load_json(out / "normalized-plan.json")
        self.assertEqual([p["lens_correction"]["current"]["AutoLateralCA"] for p in plan["photos"]], [0,1,0])
        self.assertEqual([p["lens_correction"]["lens"] for p in plan["photos"]], ["35mm, F2", "85mm F1.8", ""])
        self.assertEqual(dict(self.lua.eval('require("Develop").optics')), optics.TARGETS)
        self.assertIn("Camera &lt;A&gt;", (out / "report.html").read_text("utf-8"))
        self.assertIn("启用配置文件校正", (out / "adobe-steps.md").read_text("utf-8"))
        for name, count_ in (("preview-plan.csv", 2), ("apply-plan.csv", 3)):
            with (out / name).open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), count_)
            for row in rows:
                self.assertEqual([row[k] for k in optics.TARGETS], ["1", "1", "LensDefaults"])
                self.assertNotIn("LensProfileName", row)
        self.assertEqual(self.counts(), [0,0,0])
        preview = self.with_plugin(automatic.preview, self.job, confirmed=True)
        self.assertEqual(self.counts(), [1,0,1])
        self.assertEqual([p["uuid"] for p in preview["lens_review"]], ["id-3"])
        self.assertIn("未能确认匹配", Path(preview["comparison"]).read_text("utf-8"))
        self.assertEqual(self.g.settings(1, True).LensProfileName, "Adobe (35mm, F2)")
        final = self.with_plugin(automatic.finish, self.job, preview["run"], reviewed=True)
        self.assertEqual(final["lens_review"], preview["lens_review"])
        self.assertEqual(self.g.settings(2, True).LensProfileName, "Adobe (85mm F1.8)")
        self.assertIsNone(self.g.settings(3, True).LensProfileName)
        for i in (1,2,3):
            copy, master = self.g.settings(i, True), self.g.settings(i, False)
            self.assertEqual((copy.AutoLateralCA, copy.LensProfileEnable, copy.EnableLensCorrections), (1,1,True))
            self.assertEqual((master.AutoLateralCA, master.LensProfileEnable, master.EnableLensCorrections),
                             (i == 2,0,False))
        delivered = load_json(final["manifest"])["photos"]
        self.assertEqual([row["lens_status"] for row in delivered], ["profile","profile","review"])
        self.assertFalse(self.apply("apply"))
        self.assertIn(self.g.sourcePath(3), self.g.lastMessage)

    def test_optics_flags_are_not_transferable_sliders_and_must_be_verified(self):
        lens_result = self.lua.eval('require("Develop").lensResult')
        current = dict(AutoLateralCA=True, LensProfileEnable=1, LensProfileIsEmbedded=True)
        self.assertEqual(lens_result(self.lua.table_from(current))[0], "embedded")
        for state in (dict(AutoLateralCA=0), dict(LensProfileEnable=None), dict(EnableLensCorrections=False),
                      dict(LensProfileSetup="Custom"), dict(LensProfileIsEmbedded=False), dict(LensProfileEnable=.99)):
            self.assertEqual(lens_result(self.lua.table_from(dict(current, **state)))[0], "review")
        for name in ("apply-plan.csv", "preview-plan.csv"):
            path = self.job / "output" / name
            path.write_bytes(path.read_bytes().replace(b",1,1,LensDefaults", b",0,1,LensDefaults"))
        with self.assertRaisesRegex(ValueError, "不一致"):
            verified_steps(self.job)
        self.assertIn("镜头校正", self.apply("preview"))
        self.assertEqual(self.counts(), [0,0,0])
        self.plan["photos"][0]["global_settings"]["LensProfileEnable"] = 0
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.compile_plan()
        self.plan["photos"][0].update(global_settings={}, lens_correction={"LensProfileName":"wrong"})
        with self.assertRaisesRegex(ValueError, "镜头校正"):
            self.compile_plan()
        self.assertEqual(self.counts(), [0,0,0])

    def test_rejected_lens_only_write_cannot_approve_the_preview(self):
        master = self.g.settings(1, False)
        master.AutoLateralCA = master.LensProfileEnable = 0
        result = self.request_export()
        self.job = result.parent
        self.manifest = load_json(scan_lightroom_manifest(result, self.job))
        for item, photo in zip(self.plan["photos"], self.manifest["photos"]):
            item.update(preview_path=photo["preview_path"], global_settings={})
        self.compile_plan()
        self.g.ignoreApply = True
        error = self.apply("preview")
        self.assertIn("AutoLateralCA", error)
        self.assertIn(self.g.sourcePath(1), error)
        self.assertIn("代表照", self.apply("apply"))
        self.g.ignoreApply = False
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.counts(), [1,0,1])

    def test_optics_revision_does_not_reuse_an_old_preview(self):
        from portrait_edit.adobe_steps import write_steps
        from portrait_edit.plan import _prepare, PRE_OPTICS_FIELDS
        out = self.job / "output"
        old, rows, _ = _prepare(self.job / "manifest.json", self.job / "ai-edit-plan.json", legacy=True)
        (out / "normalized-plan.json").write_text(json.dumps(old), "utf-8")
        write_steps(old, out)
        for name in ("preview-plan.csv", "apply-plan.csv"):
            with (out / name).open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=PRE_OPTICS_FIELDS)
                writer.writeheader()
                for row in rows:
                    if name == "apply-plan.csv" or row["representative"]:
                        writer.writerow(dict(row, revision=old["develop_revision"]))
        self.assertEqual(verified_steps(self.job)[0]["develop_revision"], old["develop_revision"])
        self.assertIn("重新 validate", self.apply("preview"))
        self.compile_plan()
        self.assertNotEqual(verified_steps(self.job)[0]["develop_revision"], old["develop_revision"])
        self.assertIn("代表照", self.apply("apply"))
        self.assertEqual(self.counts(), [0,0,0])

    def test_optional_panel_values_are_bounded_and_not_broadcast(self):
        requested = dict(PerspectiveVertical=24, ColorGradeMidtoneSat=19, SaturationAdjustmentBlue=-26,
                         PostCropVignetteAmount=-25, RedHue=-30, GrainAmount=29)
        for key in requested:
            self.g.settings(1, False)[key] = 0
            self.g.settings(2, False)[key] = 0
        result = self.request_export()
        self.job = result.parent
        self.manifest = load_json(scan_lightroom_manifest(result, self.job))
        for item, photo in zip(self.plan["photos"], self.manifest["photos"]):
            item.update(preview_path=photo["preview_path"])
        self.plan["photos"][0]["global_settings"] = requested
        self.compile_plan()
        self.assertFalse(self.apply("preview"))
        self.assertEqual([self.g.settings(1, True)[k] for k in requested], [5,10,-20,-12,-8,15])
        self.assertTrue(all(self.g.settings(1, False)[k] == 0 for k in requested))
        self.assertFalse(self.apply("apply"))
        self.assertTrue(all(self.g.settings(2, True)[k] == 0 for k in requested))
        self.g.settings(1, True).PerspectiveVertical = 1
        changed = self.with_plugin(style_sync.sync, self.job, group=["A"])
        self.assertEqual(changed["status"], "no_supported_changes")

    def test_depth_map_work_is_a_manual_lightroom_step_not_a_written_mask(self):
        out = self.job / "output"
        before = (out / "apply-plan.csv").read_bytes()
        review = dict(panel="镜头模糊", observation="远处路牌抢眼", instruction="检查发梢与深度图",
                      stop_when="轮廓没有光晕")
        self.plan["photos"][0]["lightroom_review"] = [review]
        self.compile_plan()
        self.assertEqual((out / "apply-plan.csv").read_bytes(), before)
        for name in ("report.html", "adobe-steps.md"):
            page = (out / name).read_text("utf-8")
            self.assertIn("待手工复核，未应用", page)
            self.assertIn("检查发梢与深度图", page)
        response = self.with_plugin(automatic.preview, self.job, confirmed=True)
        item, = response["lightroom_review"]
        self.assertEqual((item["executor"], item["location"]), ("manual", "镜头模糊"))
        self.assertIsNone(self.g.settings(1, True).LensBlur)
        self.assertIsNone(self.g.settings(1, True).MaskGroupBasedCorrections)
        self.assertIn("检查发梢与深度图", Path(response["comparison"]).read_text("utf-8"))
        review["settings"] = {"LensBlur": 1}
        with self.assertRaisesRegex(ValueError, "lightroom_review"):
            self.compile_plan()

    def test_stale_source_and_manually_changed_preview(self):
        self.assertFalse(self.apply("preview"))
        self.g.settings(2, False).Exposure2012 = 0.5
        self.assertIn("原片显影设置已更改", self.apply("apply"))
        self.g.settings(2, False).Exposure2012 = 0.2
        self.g.settings(1, True).Texture = 7
        self.assertIn("手动修改", self.apply("apply"))
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_hand_sync_new_job_independent_approvals_and_profile(self):
        ref = Path(self.manifest["photos"][2]["preview_path"])
        prepared = style.prepare(self.job, reference=[ref])
        self.plan["style"] = {"input_key": prepared["input_key"], "observations": {"R1": "自然的肌理"}}
        for photo in self.plan["photos"]:
            photo["style_match"] = {"references": ["R1"], "reason": "保留明暗", "memory_weight": 0,
                                    "delta": {"Texture": 2}}
        self.compile_plan()
        old_plan = (self.job / "ai-edit-plan.json").read_bytes()
        preview = self.auto_cli("preview", "--job", self.job, "--confirmed")
        self.assertIn("参考图 R1", Path(preview["comparison"]).read_text("utf-8"))
        self.g.settings(1, True).Texture = 9
        self.g.settings(1, True).Exposure2012 = -.15
        self.g.settings(1, True).CropTop = .05
        self.assertIn("手动修改", self.apply("apply"))
        self.lua.execute('c=import("LrApplication").activeCatalog(); c:setSelectedPhotos(c:findPhotoByUuid("id-2"), {})')
        result = self.with_plugin(style_sync.sync, self.job, run=preview["run"], strength=.5)
        self.assertEqual(result["status"], "needs_visual_review")
        self.assertEqual(result["changed_photos"], 2)
        self.assertEqual(self.lua.eval("c:getTargetPhoto().uuid"), "id-2")
        self.assertEqual(self.counts(), [1, 0, 1])
        self.assertEqual((self.job / "ai-edit-plan.json").read_bytes(), old_plan)
        self.assertEqual(self.g.settings(1, True).Exposure2012, -.15)
        self.assertEqual(self.g.settings(1, False).Exposure2012, .2)
        self.assertIn("裁切", " ".join(result["warnings"]))
        self.assertEqual(result["samples"]["A"]["changes"]["Texture"]["before"], 5)
        self.assertEqual(result["samples"]["B"]["changes"], {})
        self.assertTrue(Path(result["samples"]["A"]["before_path"]).is_file())
        new = Path(result["job"])
        plan = json.loads((new / "output/normalized-plan.json").read_bytes())
        a, b, c = (p["global_settings"] for p in plan["photos"])
        self.assertEqual(a, {"Exposure2012": -.15, "Texture": 9})
        self.assertEqual(b, {"Exposure2012": .25833333, "Texture": 7})
        self.assertEqual(c, {"Exposure2012": 2 / 3, "Texture": 5})
        self.assertIn("手调代表照同步", Path(result["report"]).read_text("utf-8"))
        self.assertIn("手调前后对照", Path(result["report"]).read_text("utf-8"))
        self.assertEqual(self.with_plugin(automatic.preview, new)["status"], "awaiting_preview_confirmation")
        with self.assertRaisesRegex(ValueError, "显影版本"):
            _load_phase(self.job / "runs" / preview["run"], "preview", *verified_steps(new))
        self.g.chosenPath = str(new / "output/apply-plan.csv")
        self.execute("ApplyPlan")
        self.assertIn("代表照", self.g.lastError)
        self.assertEqual(self.counts(), [1, 0, 1])
        updated = self.with_plugin(automatic.preview, new, confirmed=True)
        self.assertIn("手调代表照", Path(updated["comparison"]).read_text("utf-8"))
        self.assertEqual(self.counts(), [2, 0, 2])
        with self.assertRaisesRegex(ValueError, "认可"):
            self.with_plugin(automatic.finish, new, updated["run"])
        delivered = self.with_plugin(automatic.finish, new, updated["run"], reviewed=True)
        self.assertEqual(delivered["photo_count"], 3)
        self.assertEqual(self.g.settings(2, True).Texture, 7)
        self.assertEqual(self.g.settings(1, True).Texture, 9)
        with patch.object(Path, "home", return_value=Path(self.g.requestHome)):
            self.assertEqual(memory.profiles()["profiles"], {})
            memory.remember(profile="棚拍", job=new, group="A", slider=["Texture"], confirmed=True)
            self.assertEqual(memory.profiles(profile="棚拍")["deltas"], {"Texture": 4})

    def test_auto_styles_cannot_skip_matching_and_uses_frozen_input_on_sync(self):
        self.rating_scope("all")
        report = self.job / "results.json"
        reference = self.manifest["photos"][2]["preview_path"]
        self.with_plugin(memory.remember, profile="自然", note="保留肌理", confirmed=True)
        start = self.auto_cli("start", "--input", report, "--stars", "5", "--reference", reference,
                              "--preferences", "自然", "--format", "WEBP", "--quality", "80")
        job = Path(start["job"])
        self.assertEqual(start["style"]["memory"]["notes"], ["保留肌理"])
        items = load_json(job / "manifest.json")["photos"]
        self.plan["photos"] = [dict(source_path=p["source_path"], preview_path=p["preview_path"],
                                    style_group="A", global_settings={}) for p in items]
        self.plan["style_groups"] = self.plan["style_groups"][:1]
        plan = Path(start["plan"])
        plan.write_text(json.dumps(self.plan), "utf-8")
        with self.assertRaisesRegex(ValueError, "风格匹配"):
            self.with_plugin(automatic.preview, job, confirmed=True)
        self.assertEqual(self.counts(), [0, 0, 0])
        self.plan["style"] = {"input_key": start["style"]["input_key"], "observations": {"R1": "柔和"}}
        for p in self.plan["photos"]:
            p["style_match"] = dict(references=["R1"], reason="按光位保留纹理", memory_weight=0, delta={})
        plan.write_text(json.dumps(self.plan), "utf-8")
        preview = self.auto_cli("preview", "--job", job, "--confirmed")
        self.g.settings(1, True).Texture = 6
        result = self.with_plugin(style_sync.sync, job, run=preview["run"])
        self.with_plugin(memory.forget, profile="自然", reset=True, confirmed=True)
        check = self.auto_cli("preview", "--job", result["job"])
        self.assertEqual(check["output"]["format"], "webp")
        self.assertEqual(check["output"]["quality"], 80)
        self.assertIn("保留肌理", Path(check["plan_report"]).read_text("utf-8"))
        self.assertEqual(self.counts(), [1, 0, 0])

    def test_sync_read_only_incomplete_missing_changed_master_and_render(self):
        with self.assertRaisesRegex(RuntimeError, "先打样"):
            self.with_plugin(style_sync.sync, self.job)
        self.assertEqual(self.counts(), [0, 0, 0])
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.with_plugin(style_sync.sync, self.job)["status"], "no_supported_changes")
        self.g.settings(2, False).Texture = 5
        with self.assertRaisesRegex(RuntimeError, "原片显影"):
            self.with_plugin(style_sync.sync, self.job)
        self.g.settings(2, False).Texture = 3
        self.g.changeOnRender = True
        with self.assertRaisesRegex(RuntimeError, "照片发生变化"):
            self.with_plugin(style_sync.sync, self.job)
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_sync_rejects_corrupt_receipt_and_zero_strength_preserves_peers(self):
        self.assertFalse(self.apply("preview"))
        self.g.settings(1, True).Exposure2012 = .7
        result = self.with_plugin(style_sync.sync, self.job, strength=0)
        self.assertEqual(result["changed_photos"], 1)
        self.assertEqual(load_json(result["plan"])["photos"][1], self.plan["photos"][1])
        receipt = Path(result["job"]) / "sync.json"
        data = load_json(receipt)
        data["samples"]["A"]["changes"]["Exposure2012"]["before"] = .1
        receipt.write_text(json.dumps(data), "utf-8")
        with self.assertRaisesRegex(ValueError, "手调记录"):
            self.with_plugin(automatic.preview, result["job"], confirmed=True)
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_sync_does_not_trust_a_reassigned_copy(self):
        preview = self.auto_cli("preview", "--job", self.job, "--confirmed")
        self.lua.execute('''
            local catalog = import("LrApplication").activeCatalog()
            catalog:findPhotoByUuid("id-100").master = catalog:findPhotoByUuid("id-2")
        ''')
        with self.assertRaisesRegex(RuntimeError, "找不到本版代表照"):
            self.with_plugin(style_sync.sync, self.job, run=preview["run"])
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_hand_sync_legacy_baseline_filters_and_caps(self):
        self.assertFalse(self.apply("preview"))
        self.lua.execute('''
            local catalog = import("LrApplication").activeCatalog()
            local original = catalog.getPropertyForPlugin
            function catalog:getPropertyForPlugin(plugin, key)
                if key:match("_baseline$") then return nil end
                return original(self, plugin, key)
            end
        ''')
        self.g.settings(1, True).Texture = 6
        self.g.settings(1, True).Exposure2012 = 1.5
        self.g.settings(3, True).Exposure2012 = .67
        result = self.with_plugin(style_sync.sync, self.job, group=["A"], slider=["Exposure2012"])
        self.assertEqual(result["samples"]["A"]["basis"], "estimated")
        self.assertNotIn("B", result["samples"])
        photos = json.loads(Path(result["plan"]).read_bytes())["photos"]
        self.assertEqual(photos[0]["global_settings"], {"Exposure2012": 1})
        self.assertAlmostEqual(photos[1]["global_settings"]["Exposure2012"], 1 / 3 + .5)
        self.assertIn("估算", " ".join(result["warnings"]))
        self.assertEqual(self.with_plugin(style_sync.sync, self.job, group=["B"])["status"],
                         "no_supported_changes")

    def test_notes_preserve_a_pre_upgrade_preview_and_a_new_target_requires_approval(self):
        out = self.job / "output"
        normalized = out / "normalized-plan.json"
        old = json.loads(normalized.read_text("utf-8"))
        for key in ("develop_revision", "review_revision"):
            del old[key]
        for photo in old["photos"]:
            for key in ("setting_changes", "captured_at", "manifest_order"):
                del photo[key]
        old["photos"].reverse()  # Historic CSV order and number formatting must survive migration.
        old_text = json.dumps(old, ensure_ascii=False, sort_keys=True, indent=2)
        normalized.write_text(old_text, encoding="utf-8")
        legacy = hashlib.sha256(old_text.encode("utf-8")).hexdigest()
        paths = [out / "preview-plan.csv", out / "apply-plan.csv"]
        for path in paths:
            with path.open("w", newline="", encoding="utf-8-sig") as file:
                writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
                writer.writeheader()
                for photo in old["photos"]:
                    if path == paths[0] and not photo["preview"]:
                        continue
                    row = {k: photo[k] for k in ("source_path", "uuid", "catalog_id", "develop_stamp", "style_group")}
                    writer.writerow({**row, "revision": legacy, "representative": int(photo["preview"]),
                                     **photo["global_settings"], **photo["lens_correction"]["settings"]})
        historic = [p.read_bytes() for p in paths]
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.counts(), [1, 0, 1])
        for note in ("检查肤色", "保留肤色"):
            self.plan["photos"][0]["notes"] = note
            self.compile_plan()
            self.assertEqual([p.read_bytes() for p in paths], historic)
            self.assertEqual(json.loads(normalized.read_text("utf-8"))["legacy_csv_revision"], legacy)
            self.assertFalse(self.apply("apply"))
            self.assertEqual(self.counts(), [1, 1, 1])
        self.plan["photos"][1]["global_settings"]["Exposure2012"] = 0.75
        self.compile_plan()
        self.assertNotIn("legacy_csv_revision", json.loads(normalized.read_text("utf-8")))
        self.assertIn("代表照", self.apply("apply"))
        self.assertEqual(self.counts(), [1, 1, 1])

    def test_unicode_folder_writes_exact_binary_and_protects_existing_files(self):
        self.g.tempDir = str(self.job / "中文临时目录")
        Path(self.g.tempDir).mkdir()
        out = self.job / "人像 & 试片 %一%"
        payload = bytes(range(256)) * 300
        self.g.jpegBytes = payload
        manifest = self.request_export(workdir=out)
        with manifest.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(Path(row["preview_path"]).read_bytes(), payload)
        self.g.existing = rows[0]["preview_path"]
        ok, _ = self.lua.execute('return pcall(require("PreviewExport").writeNew, existing, "other")')
        self.assertFalse(ok)
        self.assertEqual(Path(self.g.existing).read_bytes(), payload)

    def test_bounds_and_mismatched_csv(self):
        bounds = self.lua.eval('require("Bounds")')
        self.assertEqual({k: [v[1], v[2]] for k, v in bounds.items()},
                         {k: [v["min"], v["max"]] for k,v in BOUNDS.items()})
        path = self.job / "output/preview-plan.csv"
        path.write_bytes(path.read_bytes().replace(b"id-1", b"id-2"))
        self.assertIn("不一致", self.apply("preview"))
        self.assertEqual(self.counts(), [0, 0, 0])

    def test_unapplied_settings_are_not_marked_complete(self):
        self.g.ignoreApply = True
        self.assertIn("未保留目标参数", self.apply("preview"))
        self.assertIn("代表照", self.apply("apply"))
        self.g.ignoreApply = False
        self.assertFalse(self.apply("preview"))
        self.assertEqual(self.counts(), [1, 0, 1])

    def test_export_cancel_does_not_publish_a_partial_manifest(self):
        other = self.job / "another-job"
        other.mkdir()
        self.g.chosenPath = str(other)
        self.g.cancelProgress = True
        self.execute("ExportPreviews")
        self.assertIsNone(self.g.lastError)
        self.assertFalse((other / "lightroom-manifest.csv").exists())
