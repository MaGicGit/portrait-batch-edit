import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ExifTags, Image

from portrait_edit import full_size, layers
from portrait_edit.contact_sheets import make_contact_sheets
from portrait_edit.plan import validate_and_export
from portrait_edit.report import write_report
from portrait_edit.scanner import scan_folder, scan_lightroom_manifest


def photoshop_item(decision="retouch"):
    return dict(decision=decision, location="画面左侧 <眼角>", observation="有飞发穿过外眼角",
                instruction="沿发丝分段修补 & 保护眼睑边缘", stop_when="全脸回看时眼睑边缘连续")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        self.manifest = self.job / "manifest.json"
        self.plan = self.job / "ai-edit-plan.json"
        rows, items = [], []
        for i, group in enumerate(("shade", "sun", "sun")):
            path = self.job / str(i) / "中文,人像.ARW"
            preview = self.job / f"{i}.jpg"
            Image.new("RGB", (20, 40), (35 * i, 10, 45)).save(preview)
            rows.append(dict(source_path=str(path), uuid=f"id-{i}", file_name=path.name, preview_path=preview.name))
            items.append(dict(source_path=str(path), style_group=group, preview_path=str(preview),
                              score=10 + i, preview=(i == 0), global_settings={"Exposure2012": 3},
                              local_adjustments=[{"target": "hair", "status": "proposed_not_applied",
                                                  "instruction": "保留发丝 <test>", "settings": {"Texture": 3}}]))
        manifest_csv = self.job / "lightroom-manifest.csv"
        with manifest_csv.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        scan_lightroom_manifest(manifest_csv, self.job)
        self.data = {"schema_version": "1.0", "style_groups": [
            {"id": g, "style_name": g, "rationale": "light"} for g in ("shade", "sun")], "photos": items}

    def export(self):
        self.plan.write_text(json.dumps(self.data), "utf-8")
        return validate_and_export(self.manifest, self.plan, self.job / "output")

    def test_contact_sheets_and_mixed_representatives(self):
        sheets = make_contact_sheets(self.manifest, self.job / "sheets", 2, 1)
        self.assertEqual(len(sheets), 2)
        tiles = json.loads((self.job / "sheets/index.json").read_text("utf-8"))["tiles"]
        self.assertEqual([p["source_path"] for p in tiles], [p["source_path"] for p in self.data["photos"]])
        files = self.export()
        with files["preview_csv"].open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual([r["uuid"] for r in csv.DictReader(f)], ["id-0", "id-2"])
        report = files["report"].read_text("utf-8")
        self.assertIn("保留发丝 &lt;test&gt;", report)
        self.assertIn("3 → 1.0", report)
        first = files["apply_csv"].read_bytes()
        self.assertEqual(first, self.export()["apply_csv"].read_bytes())

    def test_swapped_previews_are_rejected_before_publishing(self):
        before = self.export()["apply_csv"].read_bytes()
        first, second = self.data["photos"][:2]
        first["preview_path"], second["preview_path"] = second["preview_path"], first["preview_path"]
        with self.assertRaises(ValueError) as caught:
            self.export()
        for photo in (first, second):
            self.assertIn(photo["source_path"], str(caught.exception))
        self.assertEqual((self.job / "output/apply-plan.csv").read_bytes(), before)

    def test_report_navigation_uses_group_and_photo_indices(self):
        self.data["style_groups"][1].update(style_name="午后 <侧光>", lighting="柔光 & 逆光")
        self.data["photos"][1]["photoshop_review"] = [photoshop_item()]
        report = self.export()["report"].read_text("utf-8")
        self.assertIn('href="#group-2">午后 &lt;侧光&gt;', report)
        self.assertIn("柔光 &amp; 逆光", report)
        self.assertIn('<a href="#retouch"', report)
        self.assertIn('<a href="#warnings"', report)
        # All three photos have the same filename. Only the last is the sun group's representative.
        self.assertEqual(re.findall(r'class="jump" href="#photo-(\d+)"', report), ["3"])
        anchors = re.findall(r' id="([^"]+)"', report)
        self.assertEqual(len(anchors), len(set(anchors)))
        self.assertFalse(set(re.findall(r'<a [^>]*href="#([^"]+)"', report)) - set(anchors))

    def test_standalone_report_embeds_styles_and_explains_missing_preview(self):
        photo = self.data["photos"][0]
        photo["preview_path"] = str(self.job / "old & missing.jpg")
        self.plan.write_text(json.dumps(self.data), "utf-8")
        report = write_report(self.plan, self.job / "review.html").read_text("utf-8")
        self.assertIn("<style>", report)
        self.assertNotIn("<link", report)
        self.assertNotIn('<a href="#retouch"', report)
        self.assertNotIn('<a href="#warnings"', report)
        detail = report.split('<article id="photo-1">', 1)[1].split("</article>", 1)[0]
        self.assertIn("未找到输入预览", detail)
        self.assertIn("old &amp; missing.jpg", detail)
        self.assertNotIn("<img", detail)
        self.assertIn("保留发丝 &lt;test&gt;", detail)

    def test_same_preview_names_and_optional_photo_identity(self):
        manifest = json.loads(self.manifest.read_text("utf-8"))
        for source, photo in zip(manifest["photos"], self.data["photos"]):
            folder = Path(source["source_path"]).parent
            folder.mkdir()
            preview = folder / "同名预览.jpg"
            preview.write_bytes(Path(source["preview_path"]).read_bytes())
            source["preview_path"] = photo["preview_path"] = str(preview)
            photo["uuid"] = source["uuid"]
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        first, second = self.data["photos"][:2]
        if os.name == "nt":
            first["preview_path"] = first["preview_path"].upper().replace("\\", "/")
        result = self.export()
        actual = json.loads(result["normalized_plan"].read_text("utf-8"))["photos"][0]
        self.assertEqual(actual["preview_path"], manifest["photos"][0]["preview_path"])
        first["uuid"] = second["uuid"]
        with self.assertRaisesRegex(ValueError, "UUID"):
            self.export()
        first["uuid"] = actual["uuid"]
        first["preview_path"] = second["preview_path"]
        with self.assertRaisesRegex(ValueError, "预览与原片不匹配"):
            self.export()
        manifest["photos"][0]["preview_path"] = second["preview_path"]
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "同一预览对应两张原片"):
            self.export()
        manifest["photos"][0]["source_path"] = first["source_path"] = "中文,人像.ARW"
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "完整路径"):
            self.export()

    def test_clamp_respects_the_original_direction_and_reports_deltas(self):
        manifest = json.loads(self.manifest.read_text("utf-8"))
        for source, item, base, requested in zip(
                manifest["photos"], self.data["photos"], [1.2, -1.2, 0.2], [1.3, -1.4, 1.3]):
            source["current_settings"] = {"Exposure2012": base}
            item["global_settings"]["Exposure2012"] = requested
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        outputs = self.export()
        with outputs["apply_csv"].open(encoding="utf-8-sig", newline="") as stream:
            values = {row["uuid"]: row["Exposure2012"] for row in csv.DictReader(stream)}
        self.assertEqual(values, {"id-0": "", "id-1": "", "id-2": "1.0"})
        photos = json.loads(outputs["normalized_plan"].read_text("utf-8"))["photos"]
        for photo, base in zip(photos[:2], (1.2, -1.2)):
            change = photo["setting_changes"]["Exposure2012"]
            self.assertEqual((change["status"], change["final"], change["delta"]), ("skipped", base, 0))
        last = photos[2]["setting_changes"]["Exposure2012"]
        self.assertEqual((last["current"], last["requested"], last["final"], last["delta"]), (0.2, 1.3, 1, 0.8))
        report = outputs["report"].read_text("utf-8")
        for label in ("当前值", "方案目标", "最终值", "变化量", "跳过"):
            self.assertIn(label, report)

    def test_sequence_uses_capture_time_and_links_flags_to_the_right_photo(self):
        manifest = json.loads(self.manifest.read_text("utf-8"))
        stamps = ["2026-11-30T12:01:10+08:00", "2026-11-30T04:01:01Z", None]
        for source, photo, stamp, value in zip(manifest["photos"], self.data["photos"], stamps, (0.6, 2, 0.1)):
            source.update(captured_at=stamp, current_settings={"Exposure2012": 0})
            photo.update(style_group="sun", global_settings={"Exposure2012": value})
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.data["style_groups"] = self.data["style_groups"][1:]
        self.data["photos"][0]["photoshop_review"] = [photoshop_item("check_original")]
        self.data["photos"].reverse()
        report = self.export()["report"].read_text("utf-8")
        strip = report.split('aria-label="同组连拍对照"', 1)[1].split("</div>", 1)[0]
        frames = re.findall(r"<figure>(.*?)</figure>", strip, re.S)
        self.assertEqual(len(frames), 3)
        for frame, anchor in zip(frames, (2, 3, 1)):
            self.assertIn(f'href="#photo-{anchor}"', frame)
        self.assertIn("触及限幅", frames[0])
        self.assertIn("调整幅度大", frames[1])
        self.assertIn("原片 1:1 复核", frames[1])
        self.assertNotIn("触及限幅", frames[1])
        self.assertIn("拍摄时间未记录", frames[2])
        self.assertNotIn('class="flag"', frames[2])
        for row in manifest["photos"]:
            row["captured_at"] = "2026:11:30 12:00:00"
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        strip = self.export()["report"].read_text("utf-8").split('aria-label="同组连拍对照"', 1)[1].split("</div>", 1)[0]
        self.assertEqual(re.findall(r'href="#photo-(\d+)"', strip), ["3", "2", "1"])

    def test_folder_scan_reads_camera_capture_time_with_subseconds(self):
        folder = self.job / "camera"
        folder.mkdir()
        exif = Image.Exif()
        exif[ExifTags.IFD.Exif] = {0x9003: "2026:11:30 08:00:00", 0x9291: "042", 0x9011: "+08:00"}
        Image.new("RGB", (4, 4)).save(folder / "frame.jpg", exif=exif)
        manifest = json.loads(scan_folder(folder, self.job / "scan").read_text("utf-8"))
        self.assertEqual(manifest["photos"][0]["captured_at"], "2026:11:30 08:00:00.042+08:00")

    def test_detailed_review_is_ordered_and_separate_from_develop_settings(self):
        def read_rows(path):
            with path.open(encoding="utf-8-sig", newline="") as file:
                return list(csv.DictReader(file))

        app_files = ("preview_csv", "apply_csv")
        item = self.data["photos"][0]
        item["notes"] = "旧版自由备注 <保留>"
        old = self.export()
        old_report = old["report"].read_text("utf-8")
        self.assertIn("旧版自由备注 &lt;保留&gt;", old_report)
        self.assertNotIn("备注与人工复核", old_report)
        for heading in ("位置", "观察依据", "停手条件"):
            self.assertNotIn(f"<dt>{heading}</dt>", old_report)
        original_app_rows = {key: read_rows(old[key]) for key in app_files}

        item["notes"] = "先保留侧光 <亮边>\nPhotoshop 人工复核 <script>\n比较交付尺寸"
        hair = item["local_adjustments"][0]
        hair.update(location='画面左侧,"发梢"', observation="发梢与背景的 <明暗边界>",
                    stop_when="没有白边 & 仍有层次")
        item["local_adjustments"].append(dict(target="background", status="proposed_not_applied",
                                              instruction="保留原有背景层次", settings={}))
        result = self.export()
        report = result["report"].read_text("utf-8")
        expected = ["首要判断", "先保留侧光 &lt;亮边&gt;", "备注与人工复核",
                    "Photoshop 人工复核 &lt;script&gt;\n比较交付尺寸", "全局显影目标值",
                    "画面左侧,&quot;发梢&quot;", "发梢与背景的 &lt;明暗边界&gt;", "保留发丝 &lt;test&gt;",
                    "没有白边 &amp; 仍有层次", "保留原有背景层次"]
        positions = [report.index(part) for part in expected]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("<script>", report)
        rows = read_rows(result["local_adjustments"])
        self.assertEqual(list(rows[0]), ["source_path", "style_group", "target", "status", "instruction",
                                        "settings_json", "location", "observation", "stop_when"])
        self.assertEqual([r["target"] for r in rows], ["hair", "background", "hair", "hair"])
        for key in ("location", "observation", "stop_when"):
            self.assertEqual(rows[0][key], hair[key])
            self.assertEqual(rows[1][key], "")
        self.assertEqual(json.loads(rows[1]["settings_json"]), {})
        normalized = json.loads(result["normalized_plan"].read_text("utf-8"))
        self.assertEqual(normalized["photos"][0]["local_adjustments"], item["local_adjustments"])
        for key in app_files:
            updated = read_rows(result[key])
            original = original_app_rows[key]
            self.assertEqual(original, updated)
            self.assertTrue({"location", "observation", "stop_when", "instruction"}.isdisjoint(updated[0]))

    def test_optional_review_details_must_be_strings(self):
        local = self.data["photos"][0]["local_adjustments"][0]
        for key in ("location", "observation", "stop_when"):
            with self.subTest(field=key):
                local[key] = 5
                with self.assertRaisesRegex(ValueError, key):
                    self.export()
                del local[key]

    def test_photoshop_candidates_link_to_matching_details_in_plan_order(self):
        photos = self.data["photos"]
        photos.reverse()  # Plan order now differs from the grouped detail cards.
        photos[0]["photoshop_review"] = [photoshop_item("check_original"), photoshop_item()]
        photos[1]["photoshop_review"] = []
        photos[2]["photoshop_review"] = [photoshop_item()]
        report = self.export()["report"].read_text("utf-8")
        candidates = report.split("Photoshop 精修候选 · 2 张</h2>", 1)[1].split("</section>", 1)[0]
        cards = re.findall(r'<article>(.*?)</article>', candidates, re.S)
        self.assertEqual(len(cards), 2)
        for card, photo in zip(cards, (photos[0], photos[2])):
            source = photo["source_path"]
            self.assertIn(source, card)
            self.assertIn(Path(photo["preview_path"]).resolve().as_uri(), card)
            anchor = re.search(r'<a href="#([^"]+)">中文,人像\.ARW</a>', card).group(1)
            detail = report.split(f'<article id="{anchor}">', 1)[1].split("</article>", 1)[0]
            self.assertIn(source, detail)
        self.assertNotIn(photos[1]["source_path"], candidates)
        self.assertLess(cards[0].index("先看原片 1:1"), cards[0].index("建议精修"))
        for part in ("画面左侧 &lt;眼角&gt;", "有飞发穿过外眼角", "分段修补 &amp; 保护", "眼睑边缘连续"):
            self.assertIn(part, cards[0])
        self.assertEqual(report, self.export()["report"].read_text("utf-8"))

    def test_photoshop_assessment_coverage_and_legacy_notes(self):
        photos = self.data["photos"]
        photos[2]["notes"] = "Photoshop 人工复核 <旧备注>"
        report = self.export()["report"].read_text("utf-8")
        self.assertNotIn("Photoshop 精修候选", report)
        self.assertIn("Photoshop 人工复核 &lt;旧备注&gt;", report)
        photos[0]["photoshop_review"] = []
        partial = self.export()["report"].read_text("utf-8")
        self.assertIn("Photoshop 精修候选 · 0 张", partial)
        self.assertIn("2 张照片尚无结构化评估", partial)
        self.assertNotIn("本批已评估", partial)
        for photo in photos:
            photo["photoshop_review"] = []
        complete = self.export()["report"].read_text("utf-8")
        self.assertIn("本批已评估，暂无 Photoshop 精修建议", complete)
        self.assertNotIn("尚无结构化评估", complete)

    def test_photoshop_review_only_changes_review_revision(self):
        before = self.export()
        original = {k: before[k].read_bytes() for k in ("preview_csv", "apply_csv")}
        previous = json.loads(before["normalized_plan"].read_text("utf-8"))
        local_csv = before["local_adjustments"].read_bytes()
        reviews = [photoshop_item()]
        self.data["photos"][1]["photoshop_review"] = reviews
        after = self.export()
        for key, data in original.items():
            self.assertEqual(data, after[key].read_bytes())
        self.assertEqual(local_csv, after["local_adjustments"].read_bytes())
        normalized = json.loads(after["normalized_plan"].read_text("utf-8"))
        self.assertNotEqual(previous["review_revision"], normalized["review_revision"])
        self.assertEqual(previous["develop_revision"], normalized["develop_revision"])
        self.assertEqual(reviews, normalized["photos"][1]["photoshop_review"])

    def test_invalid_photoshop_review(self):
        missing = photoshop_item()
        del missing["observation"]
        for invalid in (None, {}, [missing], [photoshop_item("applied")],
                        [dict(photoshop_item(), instruction="  ")], [dict(photoshop_item(), stop_when=0)]):
            with self.subTest(invalid=invalid):
                self.data["photos"][0]["photoshop_review"] = invalid
                with self.assertRaisesRegex(ValueError, "photoshop_review"):
                    self.export()

    def test_desktop_patches_are_explicit_and_never_develop_or_cloud_actions(self):
        item = self.data["photos"][0]
        before = self.export()["apply_csv"].read_bytes()
        action = dict(action="clone_patch", target=[0.41, 0.52], sample=[0.44, 0.52], radius=0.004)
        item["photoshop_review"] = [dict(photoshop_item(), photoshop_action=action)]
        files = self.export()
        self.assertEqual(before, files["apply_csv"].read_bytes())
        task, = json.loads(files["adobe_steps"].read_bytes())["photos"][0]["photoshop"]
        self.assertEqual(task["executor"], "photoshop")
        self.assertEqual(task["target"], action["target"])
        for name in ["report", "adobe_markdown"]:
            self.assertIn("邻近取样点修", files[name].read_text("utf-8"))
        for change in (dict(target=[0.5]), dict(radius=0.1), dict(radius=True), dict(action="run_script"),
                       dict(target=[-0.2, 0.45]), dict(sample=action["target"]), dict(command="run")):
            item["photoshop_review"] = [dict(photoshop_item(), photoshop_action={**action, **change})]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.export()
        valid = dict(photoshop_item(), photoshop_action=action)
        cloud = dict(action="remove_blemishes", scope="whole_image")
        for reviews in ([dict(valid, decision="check_original")], [dict(valid, adobe_action=cloud)],
                        [valid, dict(photoshop_item(), adobe_action=cloud)], [valid] * 13):
            item["photoshop_review"] = reviews
            with self.assertRaises(ValueError):
                self.export()

    def test_family_portrait_keeps_people_separate_when_candidates_change(self):
        photo = self.data["photos"][0]
        before = self.export()["apply_csv"].read_bytes()
        child, adult, elder = "S1 前排左侧黄衣", "S2 后排中间蓝衣", "S3 后排右侧灰衣"
        photo["notes"] = f"保留窗边光比。\n{child} 保留雀斑。\n{adult} 仅修反绿。\n{elder} 保留眼尾纹。"
        photo["local_adjustments"] = [dict(
            target="facial_skin", status="proposed_not_applied", location=child, intent="preserve",
            observation="雀斑在相邻帧位置一致", instruction="保留自然雀斑", settings={}, stop_when="雀斑清晰")]
        color = dict(decision="retouch", location=adult + " 面颊", observation="绿帘反色",
                     instruction="只调局部偏绿", stop_when="与同侧脸颈协调",
                     photoshop_action=dict(action="skin_retouch", area="cheek", adjustments=dict(tint=1),
                                           polygon=[[.44, .36], [.49, .36], [.49, .41], [.44, .41]]))
        light = dict(decision="retouch", location=elder + " 右眼眉骨下方", observation="阴影遮住眼睑",
                     instruction="轻提暗处", stop_when="眼睑分界可辨，保留眼尾纹",
                     photoshop_action=dict(action="portrait_detail", area="face", adjustments=dict(light=1),
                                           polygon=[[.72, .31], [.76, .31], [.76, .33], [.72, .33]]))
        photo["photoshop_review"] = [color, light]
        files = self.export()
        self.assertEqual(files["apply_csv"].read_bytes(), before)
        plan = json.loads(files["adobe_steps"].read_bytes())["photos"][0]
        self.assertEqual(plan["lightroom"][1]["executor"], "none")
        candidates = plan["photoshop"]
        self.assertEqual([step["location"] for step in candidates], [color["location"], light["location"]])
        self.assertEqual(layers.initial(candidates), {"P1.color": 100, "P2.light": 100})
        remaining, = layers.enabled(candidates, {"P1.color": 0, "P2.light": 100})
        self.assertEqual((remaining["id"], remaining["location"]), ("P2", light["location"]))
        for name in ("report", "adobe_markdown"):
            text = files[name].read_text("utf-8")
            for person in (child, adult, elder):
                self.assertIn(person, text)

        review = dict(review_key="a" * 64, composition="三人完整", tone="窗边侧光",
                      observation="S1 保留，S2 反色已消失，S3 仍有遮挡影", photoshop_review=[light])
        steps = full_size._compile(review, "natural")
        self.assertEqual(layers.initial(steps), {"P1.light": 100})
        self.assertEqual(steps[0]["location"], light["location"])

    def test_skin_is_local_and_strength_is_in_review_but_not_develop(self):
        files = self.export()
        unchanged = {name: files[name].read_bytes() for name in ("preview_csv", "apply_csv", "local_adjustments")}
        action = dict(action="skin_retouch", area="cheek",
                      polygon=[[0.22, 0.41], [0.28, 0.41], [0.27, 0.46], [0.23, 0.46]],
                      adjustments=dict(smooth=1, red=-2, warmth=-1, light=1))
        self.data["photos"][1]["photoshop_review"] = [dict(photoshop_item(), photoshop_action=action)]
        revisions = set()
        for level, label in [(None, "自然轻修"), ("refined", "精致人像"), ("commercial", "商业精修")]:
            if level:
                self.data["retouch_strength"] = level
            files = self.export()
            plan = json.loads(files["normalized_plan"].read_bytes())
            revisions.add(plan["review_revision"])
            self.assertEqual(plan["retouch_strength"], level or "natural")
            steps = json.loads(files["adobe_steps"].read_bytes())
            step, = steps["photos"][1]["photoshop"]
            self.assertEqual((step["executor"], step["strength"]), ("photoshop", level or "natural"))
            self.assertEqual({k: step[k] for k in action}, action)
            for name in ("report", "adobe_markdown"):
                text = files[name].read_text("utf-8")
                for term in (label, "面颊", "保纹理柔肤", "红色 -2", "明暗 +1"):
                    self.assertIn(term, text)
            self.assertEqual(unchanged, {name: files[name].read_bytes() for name in unchanged})
        self.assertEqual(len(revisions), 3)

    def test_skin_rejects_ambiguous_and_unbounded_recipes(self):
        action = dict(action="skin_retouch", area="forehead", polygon=[[0.2, 0.2], [0.3, 0.2], [0.3, 0.3]],
                      adjustments=dict(smooth=1))
        valid = dict(photoshop_item(), photoshop_action=action)
        cloud = dict(photoshop_item(), adobe_action=dict(action="remove_blemishes", scope="whole_image"))
        item = self.data["photos"][0]
        for change in (dict(area="whole_face"), dict(area="under_eye"), dict(strength="commercial"),
                       dict(polygon=[[0, 0.2], [0.4, 0.2], [0.32, 0.34]]), dict(command="script")):
            item["photoshop_review"] = [dict(valid, photoshop_action={**action, **change})]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.export()
        for settings in ({}, dict(smooth=4), dict(light=0), dict(red=True), dict(light=1.5), dict(tint=-4),
                         dict(match=[0.28, 0.24]), dict(match=[0.7, 0.3], red=1), dict(blur=2)):
            item["photoshop_review"] = [dict(valid, photoshop_action=dict(action, adjustments=settings))]
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.export()
        for reviews in ([valid, valid], [valid, cloud], [dict(valid, decision="check_original")]):
            item["photoshop_review"] = reviews
            with self.assertRaises(ValueError):
                self.export()
        item["photoshop_review"] = [valid]
        self.data["retouch_strength"] = "unknown"
        with self.assertRaises(ValueError):
            self.export()

    def test_adobe_steps_include_all_reviews_and_do_not_change_develop(self):
        photos = self.data["photos"]
        previous = self.export()
        csv_before = [previous[k].read_bytes() for k in ("preview_csv", "apply_csv")]
        local = dict(target="background", status="proposed_not_applied", instruction="整面背景",
                     settings={"Exposure": -0.15}, location="背景", observation="过亮", stop_when="无灰边",
                     adobe_action=dict(action="masked_tone", selection="background", options=dict(exposure=-0.1)))
        photos[1]["local_adjustments"].append(local)
        photos[1]["photoshop_review"] = [photoshop_item("check_original"), dict(
            photoshop_item(), adobe_action={"action": "remove_blemishes", "scope": "whole_image"})]
        photos[1]["notes"] = "<img> ![x](https://example.org)"
        photos[2]["photoshop_review"] = []
        photos[2]["local_adjustments"][0].update(intent="preserve", settings={})
        photos.reverse()
        result = self.export()
        first = {k: p.read_bytes() for k, p in result.items()}
        self.assertEqual(first, {k: p.read_bytes() for k, p in self.export().items()})
        self.assertEqual(csv_before, [first[k] for k in ("preview_csv", "apply_csv")])
        steps = json.loads(first["adobe_steps"])
        self.assertFalse(steps["example_only"])
        self.assertEqual([p["photoshop_assessment"] for p in steps["photos"]], ["missing", "reviewed", "empty"])
        self.assertEqual([p["source_path"] for p in steps["photos"]], [p["source_path"] for p in reversed(photos)])
        p = steps["photos"][1]
        self.assertEqual(p["lightroom"][0]["setting_changes"]["Exposure2012"]["final"], 1)
        self.assertEqual(p["lightroom"][2]["settings"], {"Exposure": -0.15})
        self.assertEqual(p["photoshop"][0]["alternative_to"], "L3")
        self.assertEqual(p["photoshop"][0]["options"], {"exposure": -0.1})
        self.assertEqual([s["executor"] for s in p["photoshop"]], ["adobe", "manual", "adobe"])
        self.assertEqual(steps["photos"][2]["lightroom"][1]["action"], "preserve")
        md = first["adobe_markdown"].decode()
        for term in ("已限幅", "未记录", "1:1", "二选一", "整图祛瑕", "停手条件", "尚未评估"):
            self.assertIn(term, md)
        self.assertNotIn("<img>", md)
        self.assertNotIn("![x]", md)
        for name in ("adobe_markdown", "adobe_steps"):
            self.assertIn(result[name].resolve().as_uri(), first["report"].decode())

    def test_adobe_invalid_actions_leave_outputs_intact(self):
        files = self.export()
        before = {k: p.read_bytes() for k, p in files.items()}
        item = self.data["photos"][0]
        blemish = dict(action="remove_blemishes", scope="whole_image")
        for candidate in (dict(photoshop_item("check_original"), adobe_action=blemish),
                          dict(photoshop_item(), adobe_action=dict(blemish, scope="face")),
                          dict(photoshop_item(), adobe_action=dict(blemish, command="run"))):
            item["photoshop_review"] = [candidate]
            with self.assertRaises(ValueError):
                self.export()
        item["photoshop_review"] = [dict(photoshop_item(), adobe_action=blemish)] * 2
        with self.assertRaisesRegex(ValueError, "重复"):
            self.export()
        del item["photoshop_review"]
        for target, intent, exposure in (("background","adjust",0.21), ("background","adjust",True),
                                          ("hair","adjust",0.1), ("background","preserve",0.1)):
            item["local_adjustments"][0].update(
                target=target, intent=intent, location="位置", observation="依据", stop_when="停",
                adobe_action=dict(action="masked_tone", selection="background", options=dict(exposure=exposure)))
            with self.assertRaises(ValueError):
                self.export()
        self.assertEqual(before, {k: p.read_bytes() for k, p in files.items()})

    def test_invalid_plans_leave_last_good_outputs_intact(self):
        before = self.export()["apply_csv"].read_bytes()
        original = json.dumps(self.data)
        for change in ("missing", "duplicate", "group", "unknown", "bool", "nan", "local", "empty", "score"):
            with self.subTest(change=change):
                self.data = json.loads(original)
                photos = self.data["photos"]
                item = photos[0]
                if change == "missing":
                    photos.pop()
                elif change == "duplicate":
                    photos.append(item)
                elif change == "group":
                    item["style_group"] = "bad"
                elif change == "unknown":
                    item["global_settings"]["MaskGroupBasedCorrections"] = 2
                elif change == "local":
                    item["local_adjustments"][0]["status"] = "applied"
                elif change == "empty":
                    self.data["photos"] = []
                elif change == "score":
                    item["score"] = -10
                else:
                    item["global_settings"]["Exposure2012"] = True if change == "bool" else float("nan")
                with self.assertRaises(ValueError):
                    self.export()
                self.assertEqual((self.job / "output/apply-plan.csv").read_bytes(), before)

    def test_interrupted_publication_can_retry_without_mixing_revisions(self):
        outputs = self.export()
        before = {name: p.read_bytes() for name, p in outputs.items()}
        self.data["photos"][0]["global_settings"]["Exposure2012"] = 0.4
        replace = os.replace

        def locked_report(source, target):
            if Path(target) == outputs["report"]:
                raise PermissionError("report is open")
            return replace(source, target)

        with patch("portrait_edit.plan.os.replace", side_effect=locked_report):
            with self.assertRaises(PermissionError):
                self.export()
        self.assertEqual(before, {name: p.read_bytes() for name, p in outputs.items()})
        after = self.export()
        self.assertNotEqual(before["apply_csv"], after["apply_csv"].read_bytes())

    def test_develop_revision_tracks_baseline_group_representative_and_targets(self):
        def revision():
            return json.loads(self.export()["normalized_plan"].read_text("utf-8"))["develop_revision"]

        manifest = json.loads(self.manifest.read_text("utf-8"))
        original = revision()
        self.data["photos"].reverse()
        self.data["style_groups"][0]["style_name"] = "新的展示标题"
        self.assertEqual(revision(), original)
        self.data["photos"][0]["global_settings"]["Exposure2012"] = 0.5
        changed = revision()
        self.assertNotEqual(changed, original)
        self.data["photos"][1]["preview"] = True
        new_rep = revision()
        self.assertNotEqual(new_rep, changed)
        self.data["photos"][0]["style_group"] = "shade"
        regrouped = revision()
        self.assertNotEqual(regrouped, new_rep)
        manifest["photos"][0]["current_settings"] = {"Exposure2012": 0.1}
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertNotEqual(revision(), regrouped)

    def test_cli_from_external_job_directory(self):
        def run(*args):
            result = subprocess.run([sys.executable, "-X", "utf8", "-m", "portrait_edit.cli", *args],
                                    cwd=self.job, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        self.data["photos"][1]["photoshop_review"] = [photoshop_item()]
        self.plan.write_text(json.dumps(self.data), "utf-8")
        inputs = {p: p.read_bytes() for p in self.job.glob("*.jpg")}
        run("scan", "--input", ".", "--workdir", "scanned")
        run("scan-lightroom", "--manifest", "lightroom-manifest.csv", "--workdir", ".")
        run("sheets", "--manifest", "manifest.json", "--out", "sheets")
        run("validate", "--manifest", "manifest.json", "--plan", self.plan.name, "--out", "output")
        check = json.loads(run("adobe", "check", "--job", "."))
        self.assertFalse(check["lightroom_identity"])
        self.assertEqual(len(check["photos"]), 3)
        self.assertEqual(check["photos"][1]["manual"], ["P1"])
        self.assertFalse((self.job / "runs").exists())
        run("report", "--plan", "output/normalized-plan.json", "--out", "review.html")
        self.assertEqual((self.job / "review.html").read_bytes(), (self.job / "output/report.html").read_bytes())
        self.assertEqual(inputs, {p: p.read_bytes() for p in inputs})
