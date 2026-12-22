import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from portrait_edit import full_size, memory
from portrait_edit.formats import load_json, digest
from portrait_edit.plan import validate_and_export
from portrait_edit.studio import audit, color, desk, direction, feedback, library, packages, versions


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def fixture(job):
    job = Path(job).resolve()
    manifests, photos = [], []
    for i in range(4):
        directory = job / f"机位 {i}"
        directory.mkdir(parents=True)
        path = directory / "同名.jpg"
        image = Image.new("RGB", (360, 480), (40, 75, 98))
        brush = ImageDraw.Draw(image)
        brush.rectangle([0, 0, 90, 90], fill=(136, 130, 126) if i == 1 else (120, 120, 120))
        brush.rectangle([210, 0, 360, 130], fill=(82, 143, 69))
        brush.ellipse([70, 70, 290, 330], fill=(208, 137, 89))
        brush.rectangle([110, 174, 141, 184], fill=(70, 68, 59))
        brush.rectangle([210, 174, 241, 184], fill=(70, 68, 59))
        brush.arc([136, 202, 220, 271], 18, 162, fill=(112, 38, 41), width=4)
        brush.ellipse([15, 342, 330, 661], fill=(28, 73+i*20, 168))
        image.save(path, quality=95)
        fields = dict(source_path=str(directory / "同名.arw"), preview_path=str(path))
        manifests.append(dict(fields, catalog_id="same", develop_stamp="s", uuid=f"u{i}", file_format="RAW",
                              width=3600, height=4800, camera_model="B" if i == 1 else "A",
                              current_settings=dict(Exposure2012=0, Highlights2012=-3, Shadows2012=1, Temperature=5500,
                                                    Tint=1, HueAdjustmentGreen=0, SaturationAdjustmentGreen=0)))
        photos.append(dict(fields, style_group="甲" if i < 3 else "乙", photoshop_review=[],
                           preview=i in (0, 3), global_settings={"Exposure2012": i*.12},
                           notes="测试 </script><img src=x>"))
    plan = dict(schema_version="1.0", style_groups=[dict(id=g, style_name=g, rationale="窗光") for g in ("甲","乙")],
                photos=photos)
    save(job / "manifest.json", dict(photos=manifests))
    save(job / "ai-edit-plan.json", plan)
    validate_and_export(job / "manifest.json", job / "ai-edit-plan.json", job / "output")
    return job


class StudioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = fixture(temp.name)
        self.project = versions.Project(self.job)
        self.keys = list(self.project.photos)

    def test_versions_scope_bounds_no_approval_or_file_overwrites(self):
        before = (self.job / "output/apply-plan.csv").read_bytes()
        results = versions.variants(self.job, group=["甲"])
        self.assertEqual(3, len(results["versions"]))
        self.assertEqual(len({v["review_revision"] for v in results["versions"]}), 3)
        self.assertFalse((self.job / "runs").exists())
        alt = versions.revise(self.job, delta=["Exposure2012=20"], photo=[self.keys[1]], local="压背景", target="background")
        self.assertTrue(alt["warnings"])
        other = versions.Project(alt["job"])
        self.assertEqual(other.photos[self.keys[1]]["global_settings"], {"Exposure2012": .62})
        self.assertEqual(other.photos[self.keys[1]]["local_adjustments"][0]["target"], "background")
        self.assertEqual((self.job / "output/apply-plan.csv").read_bytes(), before)
        self.assertEqual(versions.compare(self.job, alt["job"])["changed"], 1)
        restored = versions.restore(self.job)
        self.assertEqual(versions.compare(self.job, restored["job"])["changed"], 0)
        self.assertFalse((Path(restored["job"]) / "runs").exists())
        extra = versions.samples(self.job, extra=True)
        self.assertEqual(sum(p["preview"] for p in versions.Project(extra["job"]).photos.values()), 3)
        for args in (dict(photo=["同名.jpg"], delta=["Exposure2012=1"]), dict(delta=["Cake=2"]),
                     dict(delta=["Texture=nan"]), dict(look=["natural=-1"]), dict(group=["?"])):
            with self.assertRaises(ValueError):
                versions.revise(self.job, **args)

    def test_visual_direction_and_full_size_guards(self):
        inspected = direction.inspect(self.job)
        brief = load_json(inspected["brief"])
        brief["people"] = {"人物一": {"preference": "保留雀斑", "preserve": True}}
        brief["groups"]["甲"].update(scene="wedding", palette="muted", reference_camera="A")
        guard = [[.22,.22],[.28,.22],[.28,.27],[.22,.27]]
        for i, key in enumerate(self.keys[:2]):
            row = brief["photos"][key]
            row["people"]["S"+str(i+1)] = dict(person="人物一", location="左侧", protect=[guard], face=[.5,.42])
            row["samples"] = dict(neutral=[.1,.1], background=[.9,.14], skin=[.51,.41])
        first = brief["photos"][self.keys[0]]
        first["light"].append(dict(role="separate", location="右上方", direction="窗光",
                                   polygon=[[.81,.06],[.9,.06],[.9,.12],[.81,.12]], reference=[.09,.51]))
        first["cleanup"] = [dict(kind="thread", location="衣领", observation="线头", simple=True,
                                 polygon=[[.5,.76],[.52,.76],[.52,.78],[.5,.78]], sample=[.57,.77]),
                            dict(kind="glare", location="镜片", observation="遮眼")]
        save(inspected["brief"], brief)
        with self.assertRaisesRegex(ValueError,"人物"):
            direction.design(self.job, inspected["brief"])
        result = direction.design(self.job, inspected["brief"], confirm_people=True)
        new = versions.Project(result["job"])
        self.assertIn("保留雀斑", new.photos[self.keys[1]]["notes"])
        self.assertLess(new.photos[self.keys[1]]["global_settings"]["Temperature"], 5500)
        self.assertLess(new.photos[self.keys[1]]["global_settings"]["Exposure2012"], .12)
        self.assertEqual(new.photos[self.keys[0]]["global_settings"]["SaturationAdjustmentGreen"], -6)
        ops = new.steps["photos"][0]["photoshop"]
        self.assertEqual([o["action"] for o in ops], ["portrait_detail","clone_region","check_original"])
        self.assertEqual(new.steps["photos"][0]["studio_protect"], [guard])
        task = dict(key="x", studio_protect=[guard])
        data = dict(assessments={})
        full_size.bind(task, self.job, data, dict(render_path="x", size=[360,480]), "natural")
        data["assessments"][task["review_key"]] = dict(review_key=task["review_key"], composition="保留", tone="同组",
                                                        observation="原片", photoshop_review=[])
        full_size.bind(task, self.job, data, dict(render_path="x", size=[360,480]), "natural")
        self.assertEqual(task["assessment"]["protect"], [guard])
        first["preview_sha256"] = "stale"
        save(inspected["brief"], brief)
        with self.assertRaisesRegex(ValueError, "预览"):
            direction.design(self.job, inspected["brief"], confirm_people=True)

    def test_palette_gray_and_protected_colors(self):
        samples = dict(outfit=[22,153,19], background=[35,180,42], distraction=[30,138,45])
        for mode in color.PALETTES:
            self.assertEqual(color.palette(samples, mode)[0], {})
        self.assertIn("HueAdjustmentGreen", color.palette(dict(samples, outfit=[100,33,88]), "complement")[0])
        with self.assertRaisesRegex(ValueError, "中性"):
            color.calibration([dict(camera="A", rgb=dict(neutral=[255,200,210]))], "A")
        self.assertEqual(color.shifts(dict(ev=.1, warmth=8, tint=-5),
                                      dict(current_settings={"IncrementalTemperature": 0})),
                         {"IncrementalTemperature":2, "IncrementalTint":-2, "Exposure2012":.1})

    def test_scene_profiles_are_frozen_and_not_applied_to_other_groups(self):
        with patch.object(Path,"home",return_value=self.job / "用户"):
            memory.remember(profile="纪实", note="保留暗部", confirmed=True)
            brief = direction.inspect(self.job)["brief"]
            data = load_json(brief)
            data["groups"]["甲"].update(profile="纪实",scene="film")
            save(brief, data)
            result = direction.design(self.job,brief)
            memory.forget(profile="纪实",reset=True,confirmed=True)
            version = versions.Project(result["job"])
            self.assertIn("保留暗部",version.photos[self.keys[0]]["notes"])
            self.assertNotIn("保留暗部",version.photos[self.keys[3]]["notes"])

    def test_all_scene_profiles_and_four_light_roles_are_executable_candidates(self):
        for scene in direction.SCENES:
            brief = direction.inspect(self.job)["brief"]
            data = load_json(brief)
            data["groups"]["甲"]["scene"] = scene
            save(brief, data)
            result = direction.design(self.job,brief)
            version = versions.Project(result["job"])
            self.assertEqual(version.photos[self.keys[0]]["studio_direction"]["scene"], scene)
        frame = Image.new("RGB",(100,100),(110,110,110))
        brush = ImageDraw.Draw(frame)
        brush.rectangle((65,65,75,75), fill=(140,140,140))
        brush.rectangle((80,80,90,90), fill=(80,80,80))
        for role, (_, sign, _) in direction.LIGHT.items():
            proposal = direction._relight(frame, dict(role=role, location="窗边", direction="左侧光",
                polygon=[[.21,.21],[.26,.21],[.26,.26],[.21,.26]], reference=[.7,.7] if sign>0 else [.85,.85]))
            self.assertEqual(proposal["photoshop_action"]["adjustments"]["light"],sign)

    def test_marks_and_notes_return_without_becoming_commands(self):
        board = desk.board(self.job)
        mapping = load_json(board["mapping"])
        target = next(iter(mapping["photos"]))
        path = self.job / "edits.json"
        note = "不改变这里的阴影 </script><script>"
        save(path, dict(schema_version="studio-feedback/1", board=digest(mapping), mix={},
                        photos=[dict(id=target,favorite=False,notes=[dict(text=note,box=[.2,.1,.3,.4])])]))
        result = feedback.feedback(self.job, path)
        html = Path(desk.board(result["job"])["page"]).read_text("utf-8")
        self.assertNotIn(note,html)
        self.assertIn('"box": [0.2, 0.1, 0.3, 0.4]',html)
        self.assertFalse((Path(result["job"]) / "runs").exists())

    def test_feedback_inert_scoped_duplicate_invalid_or_stale(self):
        first, second = desk.board(self.job), desk.board(self.job)
        self.assertEqual(Path(first["page"]).read_bytes(),Path(second["page"]).read_bytes())
        self.assertNotIn("</script><img", Path(first["page"]).read_text("utf-8"))
        mapping = load_json(first["mapping"])
        token = next(k for k, v in mapping["photos"].items() if v["key"] == self.keys[1])
        item = dict(id=token, favorite=True, notes=[])
        data = {"schema_version":"studio-feedback/1", "board":digest(mapping), "photos":[item], "mix":{}}
        def submit(payload):
            save(self.job / "feedback.json", payload)
            return feedback.feedback(self.job, self.job / "feedback.json", mapping=first["mapping"])
        self.assertEqual(submit(data)["status"], "favorites")
        self.assertEqual(feedback.feedback(self.job, self.job / "feedback.json")["status"], "favorites")
        item["notes"] = [dict(text="确认批量 </script>", box=[.1,.2,.35,.42])]
        result = submit(data)
        photo = versions.Project(result["job"]).photos[self.keys[1]]
        self.assertEqual(photo["photoshop_review"][-1]["decision"], "check_original")
        self.assertEqual(photo["studio_feedback"][0]["polygon"][2], [.35,.42])
        self.assertEqual(result["favorites"][0]["source_path"], self.project.photos[self.keys[1]]["source_path"])
        self.assertFalse((Path(result["job"]) / "runs").exists())
        for inval in [dict(data, board="old"),dict(data, photos=[item,item]),dict(data, confirmed=True),
                      dict(data, mix={"甲":{"natural":1}}),dict(data, photos=[dict(item,id="x")])]:
            with self.assertRaises(ValueError):
                submit(inval)
        for box in [[0,0,2,1],[True,0,.5,.6],[.4,.3,.1,.2]]:
            item["notes"][0]["box"] = box
            with self.assertRaises(ValueError):
                submit(data)

    def test_rotation_mapping_and_outliers(self):
        frame = dict(box=[60,75,520,675], angle=3)
        point = [.4,.55]
        mapped = audit.coords(point,[600,800],frame)
        for a, b in zip(point, audit.coords(mapped,[600,800],frame,inverse=True)):
            self.assertAlmostEqual(a,b)
        rows = [dict(row=dict(representative=i==0), issues=[], metrics=dict(luma=y, detail=d, strong_edges=0,
                     skin_texture=.95, samples={"人物/face":[r,128,128]}))
                for i,(y,d,r) in enumerate([(100,8,140),(102,7,143),(151,1,226)])]
        audit._outliers(rows)
        self.assertEqual(len(rows[-1]["issues"]),4)
        self.assertFalse(rows[0]["issues"])

    def test_library_and_estimate(self):
        self.assertGreater(library.describe(self.job)["estimate"]["working_mib"],0)
        versions.restore(self.job)
        index = library.index(self.job)
        self.assertEqual(index["count"],2)
        self.assertIn("从旧版恢复",Path(index["page"]).read_text("utf-8"))
        self.assertRaises(ValueError, library.describe, self.job, seconds=-3)
        self.assertRaises(ValueError, packages.pack, self.job, "run-001")
