import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from portrait_edit import frame_edits, frame_geometry as geo, framing, memory, style
from portrait_edit.delivery import _encode, _outputs, output_settings
from portrait_edit.formats import load_json
from portrait_edit.plan import validate_and_export, verified_steps


def observation(x=.5, shot="half"):
    return dict(series="草坪", shot=shot, anchor=[x, .35], reason="留白 </script><img onerror=alert(1)>",
                subjects=[dict(id="P1", box=[x-.2, .15, x+.2, .9],
                               protect=[dict(label="脸", box=[x-.1, .2, x+.1, .45])],
                               caution=[dict(label="手腕", box=[x-.18, .52, x-.12, .6])])])


class GeometryTests(unittest.TestCase):
    def test_preview_rounding_at_image_edge_and_minimum_area(self):
        cases = [([2048,1365], [6000,4000], "4:3", .9, "children"),
                 ([2048,1536], [4032,3024], "2.39:1", .9, "children"),
                 ([2048,1536], [4032,3024], "2:3", .12, "natural")]
        for preview, actual, ratio, pos, style_name in cases:
            obs = dict(anchor=[pos,.37], shot="half", subjects=[
                dict(id="P1",box=[.1,.1,.9,.9], protect=[dict(label="脸",box=[pos-.09,.25,pos+.09,.46])])])
            limits = dict(min_area=.5)
            variant = framing._variant(obs,ratio,preview,dict(style=style_name),limits,{},None)
            plan = dict(variants={ratio:variant}, preview_size=preview, limits=limits)
            photo = dict(framing=obs, source_path="fixture", frame_plan=plan)
            result = geo.resolve(photo,ratio,actual)
            self.assertGreaterEqual(result["area"],.5)
            self.assertGreaterEqual(min(result["box"]),0)
            self.assertLessEqual(result["box"][2],actual[0])
            self.assertLessEqual(result["box"][3],actual[1])

    def test_rotation_and_safe_extents(self):
        size = (600, 800)
        img = Image.new("RGB", size, (180, 200, 230))
        ImageDraw.Draw(img).ellipse((192, 128, 208, 144), fill=(230, 40, 30))
        for angle in (-5, -2, 0, 1.2, 5):
            edit = dict(angle=angle, scale=.85, center=[.5, .5])
            box = geo.pixels(size, "original", edit)
            spec = dict(box=box, angle=angle, size=[510, 680])
            result = geo.render(img, spec)
            self.assertEqual(result.size, (510, 680))
            for xy in ((0, 0), (509, 0), (509, 679), (0, 679)):
                self.assertGreater(result.getpixel(xy)[0], 175, "exposed rotation corner")
            x, y = geo.rotate((200/600, 136/800), size, angle)
            self.assertLess(result.getpixel((round(x*600-box[0]), round(y*800-box[1])))[1], 50)

    def test_straighten_uses_physical_dimensions_and_respects_intent(self):
        guide = dict(axis="horizontal", start=[0,.3], end=[1,.32])
        self.assertAlmostEqual(geo.straighten(guide, [100,200])[0], -math.degrees(math.atan(.04)), places=4)
        guide.update(start=[.3, .9], end=[.28, .12], axis="vertical")
        self.assertGreater(geo.straighten(guide, [100,200])[0], 0)
        self.assertTrue(geo.straighten(dict(guide, axis="horizontal"), [100,200])[1])
        self.assertEqual(geo.straighten(dict(guide, axis="intentional"), [100,200]), (0., []))

    def test_both_people_and_partial_joint_protection(self):
        obs = observation(.3)
        second = observation(.76)["subjects"][0]
        second.update(id="P2")
        obs["subjects"].append(second)
        self.assertTrue(any("P2" in msg for msg in geo.violations(obs, [400,600], 0, [0,0,.62,1])))
        self.assertTrue(any("手腕" in msg for msg in geo.violations(obs, [400,600], 0, [0,0,1,.57])))
        self.assertFalse(geo.violations(obs, [400,600], 0, [0,0,1,.49]))
        self.assertTrue(geo.violations(obs, [400,600], 3, [0,0,1,1]))

    def test_every_style_and_aspect_stays_inside_or_blocks(self):
        for size in ([800, 1200], [1200, 800], [1000, 1000]):
            for ratio in ("original", "4:5", "1:1", "2:3", "9:16", "16:9", "2.39:1", "13:18"):
                for name in framing.STYLES:
                    obs = dict(observation(.4), guide=dict(axis="horizontal", start=[0, .6], end=[1, .61]))
                    v = framing._variant(obs, ratio, size, {"style": name}, {"min_area":.5}, {}, None)
                    choice = v["selected"]
                    if not choice["blocked"]:
                        self.assertGreaterEqual(choice["area"], .5)
                        self.assertFalse(geo.violations(obs, size, choice["edit"]["angle"], choice["box"]))
                    elif ratio == "original":
                        self.fail((name, size, choice))


class FramePlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name).resolve()
        home = patch.object(Path, "home", return_value=self.job / "用户")
        home.start()
        self.addCleanup(home.stop)
        manifest = {"photos":[]}
        self.plan = {"schema_version":"1.0", "framing":{"mode":"deliver", "ratios":["original", "4:5", "1:1"]},
                     "style_groups":[dict(id="A", style_name="外景", rationale="同光")], "photos":[]}
        for i, (x, shot) in enumerate(((.48,"half"),(.53,"half"),(.53,"close"))):
            folder = self.job / str(i)
            folder.mkdir()
            preview = folder / "同名.jpg"
            Image.new("RGB", (400,600), (i*80,150,100)).save(preview)
            row = dict(source_path=str(folder / "同名.arw"), preview_path=str(preview))
            manifest["photos"].append(dict(row, uuid=f"id-{i}", catalog_id="catalog", develop_stamp="stamp",
                                           width=4000, height=6000))
            self.plan["photos"].append(dict(row, style_group="A", global_settings={}, preview=not i,
                                            framing=observation(x, shot)))
        self.manifest = self.job / "manifest.json"
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.raw = self.job / "ai-edit-plan.json"
        self.files = None

    def validate(self):
        self.raw.write_text(json.dumps(self.plan), encoding="utf-8")
        self.files = validate_and_export(self.manifest, self.raw, self.job / "output")
        return load_json(self.files["normalized_plan"])

    def test_repeatable_offline_report_storyboard_and_exact_source(self):
        self.plan["framing"]["sequence"] = ["half", "close", "interaction"]
        first = self.validate()
        html = self.files["report"].read_text("utf-8")
        self.assertIn("重新构图", html)
        self.assertIn("framing-edits.json", html)
        self.assertNotIn("</script><img onerror", html)
        self.assertNotIn("<script src=", html)
        # Post-crop vignetting is an Effects slider, independent of the actual crop rectangle.
        header = self.files["apply_csv"].read_text("utf-8-sig").splitlines()[0]
        self.assertNotIn("Crop", header.replace("PostCropVignetteAmount", ""))
        self.assertEqual(self.validate(), first)
        self.assertEqual(html, self.files["report"].read_text("utf-8"))
        self.assertEqual(first["frame_sequence"]["missing"], ["interaction"])
        self.assertEqual(first["frame_sequence"]["order"], [first["photos"][i]["source_path"] for i in (0,2,1)])
        p = first["photos"][0]
        self.assertGreaterEqual(len(p["frame_plan"]["variants"]["original"]["alternatives"]), 1)
        self.assertEqual(verified_steps(self.job)[0]["framing_revision"], first["framing_revision"])
        Image.new("RGB", (400,600)).save(p["preview_path"])
        with self.assertRaisesRegex(ValueError, "不一致"):
            verified_steps(self.job)

    def test_new_job_from_hand_edit_synchronizes_composition_not_coordinates(self):
        self.plan["framing"]["sync_strength"] = 1
        before = self.validate()
        a,b,c = before["photos"]
        overrides = dict(center=[.46,.485], scale=.81, angle=0, sync=True)
        edit = dict(source_path=a["source_path"], uuid=a["uuid"], ratio="original", edit=overrides)
        path = self.job / "edits.json"
        data = dict(schema_version="frame-edits/1", review_revision=before["review_revision"], edits=[edit])
        path.write_text(json.dumps(data), "utf-8")
        raw = self.raw.read_bytes()
        result = frame_edits.import_edits(self.job, path)
        self.assertEqual(result["status"], "needs_visual_review")
        self.assertEqual(self.raw.read_bytes(), raw)
        self.assertFalse((Path(result["job"])/"runs").exists())
        updated = load_json(Path(result["job"])/"output/normalized-plan.json")
        self.assertEqual(updated["develop_revision"], before["develop_revision"])
        self.assertNotEqual(updated["framing_revision"], before["framing_revision"])
        v1,v2,v3 = [p["frame_plan"]["variants"]["original"]["selected"] for p in updated["photos"]]
        self.assertEqual(v1["edit"], overrides)
        self.assertNotEqual(v1["edit"]["center"], v2["edit"]["center"])
        self.assertAlmostEqual(v1["metrics"]["x"], v2["metrics"]["x"], places=5)
        self.assertEqual(v3,c["frame_plan"]["variants"]["original"]["selected"])
        for extra in (dict(uuid=b["uuid"]),dict(source_path="同名.arw"),dict(ratio="7:9"),
                      dict(edit=dict(overrides, angle=float("inf")))):
            path.write_text(json.dumps(dict(data, edits=[dict(edit, **extra)])), "utf-8")
            with self.assertRaises(ValueError):
                frame_edits.import_edits(self.job, path)
        path.write_text(json.dumps(dict(data, review_revision=updated["review_revision"])), "utf-8")
        with self.assertRaisesRegex(ValueError, "本版"):
            frame_edits.import_edits(self.job, path)

    def test_invalid_data_and_review_gate(self):
        first = self.plan["photos"][0]
        for invalid in (dict(anchor=[1,10]), dict(subjects=[]),
                        dict(subjects=observation()["subjects"]*2), dict(reference="R1"),
                        dict(hand_target={"original":{"x":.5,"y":.2,"height":.8}}),
                        dict(overrides={"original":dict(center=[.5,.5],scale=.80,angle=6)})):
            first["framing"] = dict(observation(), **invalid)
            with self.assertRaises(ValueError):
                self.validate()
        first["framing"] = observation()
        first["framing"]["subjects"][0]["box"] = [.6,.5,.4,.9]
        with self.assertRaisesRegex(ValueError,"矩形"):
            self.validate()
        first["framing"] = dict(observation(), overrides={"original":dict(center=[.5,.5],scale=.69,angle=0)})
        plan = self.validate()
        with self.assertRaisesRegex(ValueError,"保留面积"):
            framing.check_ready(plan)
        self.plan["framing"]["mode"]="suggest"
        framing.check_ready(self.validate())
        first.pop("framing")
        with self.assertRaisesRegex(ValueError,"逐张"):
            self.validate()

    def test_preserve_edges_and_dimension_guards(self):
        self.plan["photos"][0]["framing"].update(preserve=True)
        self.plan["photos"][1]["framing"].update(edges=[dict(label="路人", box=[0,.25,.04,.55])])
        plan = self.validate()
        a,b,_ = plan["photos"]
        self.assertEqual([r for r,_ in framing.selected_frames(a)],["original"])
        self.assertEqual(geo.resolve(a,"original",[4000,6000])["box"],[0,0,4000,6000])
        self.assertIn("路人", str(b["frame_plan"]["variants"]["original"]["selected"]["notes"]))
        with self.assertRaisesRegex(ValueError,"画幅"):
            geo.resolve(b,"original",[6000,4000])
        b["frame_plan"]["limits"]["min_short_edge"] = 5000
        with self.assertRaisesRegex(ValueError,"短边"):
            geo.resolve(b,"original",[4000,6000])
        self.plan["framing"]["ratios"] = ["1:1"]
        self.assertEqual([r for r,_ in framing.selected_frames(self.validate()["photos"][0])],["full"])

    def test_scenery_is_protected_per_photo_across_series_ratios_and_manual_edits(self):
        self.plan["framing"].update(style="emotion", sync_strength=1)
        a, b, _ = self.plan["photos"]
        a["framing"]["overrides"] = {"original": dict(center=[.5,.5], scale=.78, angle=0, sync=True)}
        b["framing"].update(background_protect=[dict(label="山顶与云海", box=[.01,0,.66,.11])],
                            guide=dict(axis="horizontal", start=[0,.6], end=[1,.62]))
        plan = self.validate()
        first, second, last = [p["frame_plan"] for p in plan["photos"]]
        self.assertEqual([p["limits"]["min_area"] for p in (first,second,last)], [.5,.9,.5])
        v = second["variants"]
        self.assertEqual(v["original"]["selected"]["edit"], framing.ORIGINAL)
        self.assertIn("山顶与云海", self.files["report"].read_text("utf-8"))
        self.assertIn("山顶与云海", self.files["adobe_markdown"].read_text("utf-8"))
        self.assertTrue(v["1:1"]["selected"]["blocked"])
        with self.assertRaisesRegex(ValueError, "保留面积不足 90%"):
            framing.check_ready(plan)
        b["framing"]["overrides"] = {"original":dict(center=[.5,.5],scale=.98,angle=0),
                                     "4:5":dict(keep=True), "1:1":dict(keep=True)}
        with self.assertRaisesRegex(ValueError, "特色背景 · 山顶与云海"):
            framing.check_ready(self.validate())
        b["framing"]["overrides"]["original"] = dict(keep=True)
        self.plan["framing"]["min_area"] = .96
        protected = self.validate()["photos"][1]
        self.assertEqual(protected["frame_plan"]["limits"]["min_area"], .96)
        self.assertEqual(geo.resolve(protected,"original",[4000,6000])["area"], 1)
        b["framing"]["background_protect"][0]["box"] = [.7,0,.3,.1]
        with self.assertRaisesRegex(ValueError, "矩形"):
            self.validate()

    def test_reference_target_and_same_shot_memory(self):
        ref = self.job / "sample.png"
        Image.new("RGB",(30,60)).save(ref)
        style_input = style.prepare(self.job,reference=[ref])
        self.plan["style"] = dict(input_key=style_input["input_key"],observations={"R1":"头肩占比高"})
        for p in self.plan["photos"]:
            p["style_match"]=dict(references=["R1"],reason="只用构图",memory_weight=0,delta={})
        self.plan["framing"]["references"] = {"R1":{"x":.5,"y":.32,"height":.88}}
        self.plan["photos"][0]["framing"]["reference"]="R1"
        plan = self.validate()
        choice = plan["photos"][0]["frame_plan"]["variants"]["original"]["selected"]
        self.assertAlmostEqual(choice["metrics"]["height"],.88,places=5)
        self.assertIn("参考图 R1",choice["notes"])
        self.assertEqual(plan["photos"][0]["global_settings"],{})
        with self.assertRaisesRegex(ValueError,"明确同意"):
            memory.remember(profile="测试",job=self.job,group="A",framing="original",run="run-001")
        self.assertEqual(memory.profiles()["profiles"],{})
        self.plan["framing"]["references"]["R2"] = self.plan["framing"]["references"]["R1"]
        with self.assertRaisesRegex(ValueError,"快照"):
            self.validate()

    def test_output_limits_sharpening_and_profile_after_crop(self):
        first = self.plan["photos"][0]
        first["framing"]["guide"] = dict(axis="vertical", start=[.2,.1], end=[.23,.92])
        self.plan["framing"].update(ratios=["4:5"], min_short_edge=250)
        plan = self.validate()
        path = self.job / "render.png"
        Image.new("RGB",(400,600),(80,90,70)).save(path,icc_profile=b"test icc")
        sources = {p["uuid"]:dict(render_path=str(path),size=[400,600]) for p in plan["photos"]}
        with self.assertRaisesRegex(ValueError,"输出缩放后"):
            list(_outputs(plan,sources,output_settings("png",long_edge=256)))
        settings = output_settings("png",profile="social",long_edge=400)
        _,_,row,spec = next(_outputs(plan,sources,settings))
        self.assertNotEqual(spec["angle"],0)
        out = self.job / "out.png"
        _, size = _encode(row,out,settings,spec)
        with Image.open(out) as img:
            self.assertEqual(list(img.size),size)
            self.assertAlmostEqual(size[0]/size[1],.8,delta=.004)
            self.assertEqual(img.info["icc_profile"],b"test icc")
            self.assertGreater(img.getextrema()[0][0],75)

    def test_active_manual_choice_overrides_preserve_per_ratio(self):
        self.plan["photos"][0]["framing"].update(preserve=True, overrides={
            "4:5":dict(center=[.5,.5], scale=.95, angle=0)})
        first = self.validate()["photos"][0]
        selected = dict(framing.selected_frames(first))
        self.assertEqual(set(selected),{"original","4:5"})
        self.assertEqual(selected["4:5"]["selected"]["name"],"手动调整")
        self.assertEqual(selected["original"]["selected"]["area"],1)
