import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageCms

from portrait_edit import memory, style
from portrait_edit.cli import main
from portrait_edit.formats import load_json
from portrait_edit.plan import validate_and_export, verified_steps


class StyleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name).resolve()
        home = patch.object(Path, "home", return_value=self.job / "个人")
        home.start()
        self.addCleanup(home.stop)
        self.manifest = self.job / "manifest.json"
        self.plan = self.job / "ai-edit-plan.json"
        self.output = self.job / "output"
        self.refs = []
        photos = []
        self.items = []
        for i, fmt in enumerate(("RAW", "JPEG"), 1):
            folder = self.job / f"人像 {i}"
            folder.mkdir()
            ref = folder / "参考.png"
            icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            Image.new("RGB", (12, 16), (80 * i, 20, 40)).save(ref, icc_profile=icc)
            self.refs.append(ref)
            preview = folder / "输入.jpg"
            Image.new("RGB", (12, 16)).save(preview)
            path = str(folder / "同名照片.arw")
            base = {"Texture": 3, "Exposure2012": .05, "Temperature" if i == 1 else "IncrementalTemperature":
                    5300 if i == 1 else 0}
            photos.append(dict(source_path=path, preview_path=str(preview), current_settings=base,
                               file_format=fmt, uuid=f"uuid-{i}", catalog_id="catalog", develop_stamp="1"))
            self.items.append(dict(source_path=path, preview_path=str(preview), style_group="A",
                                   global_settings={"Exposure2012": .1 * i}, preview=i == 1))
        self.manifest.write_text(json.dumps({"photos": photos}), "utf-8")
        self.raw = {"schema_version": "1.0", "photos": self.items,
                    "style_groups": [{"id": "A", "style_name": "秋", "rationale": "阴天"}]}

    def cli(self, *args):
        out = io.StringIO()
        with patch("sys.argv", ["portrait-edit", "style", *map(str, args)]), redirect_stdout(out):
            main()
        return json.loads(out.getvalue())

    def prepare(self):
        info = self.cli("prepare", "--job", self.job, "--reference", self.refs[0], "--reference", self.refs[1])
        self.raw["style"] = {"input_key": info["input_key"],
                             "observations": {"R1": "暖高光 <测试>", "R2": "暗调"}}
        for i, item in enumerate(self.items, 1):
            item["style_match"] = {"references": [f"R{i}"], "reason": f"对照第{i}张", "memory_weight": 0,
                                   "delta": {"Exposure2012": .15, "Texture": -4, "Temperature": 250}}
        return info

    def validate(self):
        self.plan.write_text(json.dumps(self.raw), "utf-8")
        files = validate_and_export(self.manifest, self.plan, self.output)
        return load_json(files["normalized_plan"])

    def test_inputs_same_basename_distinct_paths_frozen_and_reproducible(self):
        before = [p.read_bytes() for p in self.refs]
        info = self.prepare()
        self.assertEqual(info, self.prepare())
        r1, r2 = info["references"].values()
        self.assertNotEqual(r1["preview_path"], r2["preview_path"])
        self.assertLess(r1["tone"]["luma_p10_p50_p90"][1], r2["tone"]["luma_p10_p50_p90"][1])
        self.assertEqual(r1["source_path"], str(self.refs[0]))
        self.assertEqual(before, [p.read_bytes() for p in self.refs])
        # Simulate a disconnected reference drive. The review must keep its exact visual input.
        self.refs[0].rename(self.job / "moved.png")
        normalized = self.validate()
        self.assertEqual(normalized, self.validate())
        first, second = normalized["photos"]
        self.assertEqual(first["global_settings"], {"Exposure2012": .25, "Texture": -1, "Temperature": 5550})
        self.assertEqual(second["global_settings"], {"Exposure2012": .35, "Texture": -1})
        self.assertIn("跳过风格调整", normalized["warnings"][0])
        self.assertEqual(first["style_trace"]["Texture"]["base"], 3)
        html = (self.output / "report.html").read_text("utf-8")
        self.assertIn("参考图 R1", html)
        self.assertIn("暖高光 &lt;测试&gt;", html)
        self.assertIn("对照第2张", html)
        self.assertIn("R2", verified_steps(self.job)[0]["photos"][1]["style_comparison"]["references"])
        Path(r1["preview_path"]).write_bytes(b"changed fixture")
        with self.assertRaisesRegex(ValueError, "预览已变化"):
            verified_steps(self.job)

    def test_require_visual_decisions_and_binding_before_publish(self):
        self.prepare()
        self.items[0]["style_match"]["delta"]["Texture"] = -99
        result = self.validate()
        self.assertEqual(result["photos"][0]["global_settings"]["Texture"], -20)
        self.assertEqual(result["photos"][0]["setting_changes"]["Texture"]["status"], "clamped")
        prior = (self.output / "apply-plan.csv").read_bytes()
        self.raw["style"]["observations"].pop("R2")
        with self.assertRaisesRegex(ValueError, "参考图"):
            self.validate()
        self.prepare()
        self.items[0]["style_match"]["references"] = ["R3"]
        with self.assertRaisesRegex(ValueError, "未知"):
            self.validate()
        self.items[0]["style_match"]["references"] = ["R1"]
        self.items[0]["style_match"]["delta"]["MaskGroupBasedCorrections"] = 1
        with self.assertRaisesRegex(ValueError, "滑块"):
            self.validate()
        self.items[0].pop("style_match")
        with self.assertRaisesRegex(ValueError, "逐张看图"):
            self.validate()
        self.prepare()
        changed = load_json(self.manifest)
        changed["photos"][0]["current_settings"]["Exposure2012"] = 0
        self.manifest.write_text(json.dumps(changed), "utf-8")
        with self.assertRaisesRegex(ValueError, "批次不一致"):
            self.validate()
        self.assertEqual(prior, (self.output / "apply-plan.csv").read_bytes())

    def test_reject_ambiguous_duplicate_or_invalid_reference(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            style.prepare(self.job, reference=[self.refs[0], self.refs[0].parent])
        with self.assertRaises(ValueError):
            style.prepare(self.job, reference=[self.job / "missing.jpg"])
        self.refs[0].write_bytes(b"bad")
        with self.assertRaises(OSError):
            style.prepare(self.job, reference=[self.refs[0]])

    def test_profiles_explicit_consent_scope_removal_and_no_private_paths(self):
        with self.assertRaisesRegex(ValueError, "明确同意"):
            memory.remember(profile="夜景", note="保留霓虹灯光")
        self.assertEqual(memory.profiles()["profiles"], {})
        args = ["remember", "--profile", "夜景", "--note", "保留霓虹灯光", "--confirmed"]
        first = self.cli(*args)
        self.assertEqual(self.cli(*args)["status"], "already_saved")
        self.cli("remember", "--profile", "秋日", "--note", "暖", "--confirmed")
        self.assertEqual(self.cli("profiles")["profiles"], {"夜景": 1, "秋日": 1})
        self.assertEqual(self.cli("profiles", "--profile", "夜景")["notes"], ["保留霓虹灯光"])
        with self.assertRaisesRegex(ValueError, "明确同意"):
            memory.forget(profile="夜景", reset=True)
        changed = self.cli("remember", "--profile", "夜景", "--note", "保留蓝调", "--replace", first["id"],
                           "--confirmed")
        self.assertEqual(changed["status"], "updated")
        self.assertEqual(self.cli("profiles", "--profile", "夜景")["notes"], ["保留蓝调"])
        self.cli("forget", "--profile", "夜景", "--entry", changed["id"], "--confirmed")
        self.assertEqual(self.cli("profiles")["profiles"], {"秋日": 1})
        self.cli("forget", "--profile", "秋日", "--reset", "--confirmed")
        self.assertEqual(self.cli("profiles")["profiles"], {})
        with self.assertRaisesRegex(ValueError, "找不到"):
            style.prepare(self.job, preferences="秋日")

    def test_learn_offsets_not_neutral_correction_and_reuse_without_double_application(self):
        self.prepare()
        self.validate()
        memory.remember(profile="棚拍", job=self.job, group="A", note="保留眼纹", confirmed=True)
        self.items[0]["style_match"]["delta"]["Texture"] = -6
        self.validate()
        memory.remember(profile="棚拍", job=self.job, group="A", confirmed=True)
        saved = memory.profiles(profile="棚拍")
        self.assertEqual(saved["deltas"], {"Texture": -5, "Temperature": 250, "Exposure2012": .15})
        self.assertNotIn("source_path", memory._library().read_text("utf-8"))
        self.assertNotIn("同名照片", memory._library().read_text("utf-8"))
        info = self.cli("prepare", "--job", self.job, "--preferences", "棚拍")
        self.raw["style"] = {"input_key": info["input_key"], "observations": {}}
        for photo in self.items:
            photo["style_match"] = dict(references=[], memory_weight=.5, reason="按同光偏好降低纹理",
                                        delta={"Exposure2012": 0})
        result = self.validate()
        self.assertEqual(result["photos"][0]["global_settings"],
                         {"Exposure2012": .1, "Temperature": 5425, "Texture": .5})
        self.assertNotIn("Temperature", result["photos"][1]["global_settings"])
        with self.assertRaisesRegex(ValueError, "没有可记忆"):
            memory.remember(profile="棚拍", job=self.job, group="A", confirmed=True)
        memory.forget(profile="棚拍", reset=True, confirmed=True)
        self.assertEqual(result, self.validate())
        self.assertIn("保留眼纹", (self.output / "report.html").read_text("utf-8"))

    def test_compatibility_explicit_baselines_and_mixed_white_balance(self):
        self.prepare()
        first, second = self.items
        first["style_match"]["delta"] = {"IncrementalTemperature": 8}
        second["style_match"]["delta"] = {"IncrementalTemperature": 7}
        result = self.validate()
        self.assertNotIn("IncrementalTemperature", result["photos"][0]["global_settings"])
        self.assertEqual(result["photos"][1]["global_settings"]["IncrementalTemperature"], 7)
        manifest = load_json(self.manifest)
        for source in manifest["photos"]:
            del source["current_settings"]
        self.manifest.write_text(json.dumps(manifest), "utf-8")
        self.prepare()
        result = self.validate()
        self.assertEqual(result["photos"][0]["global_settings"], {"Exposure2012": .25})
        self.assertTrue(result["warnings"])

    def test_partial_memory_and_visual_priority_preserve_approved_baseline(self):
        self.prepare()
        self.validate()
        memory.remember(profile="人像", job=self.job, group="A", confirmed=True)
        input_key = style.prepare(self.job, reference=self.refs, preferences="人像")["input_key"]
        self.raw["style"]["input_key"] = input_key
        self.items[0]["style_match"].update(delta={"Exposure2012": -.05, "Texture": 0}, memory_weight=1)
        self.items[0]["global_settings"]["Texture"] = 3
        normalized = self.validate()
        self.assertEqual(normalized["photos"][0]["global_settings"],
                         {"Exposure2012": .05, "Texture": 3, "Temperature": 5550})
        self.assertEqual(normalized["photos"][0]["style_trace"]["Temperature"]["origin"], "memory")
        self.items[0]["style_match"]["memory_weight"] = 2
        with self.assertRaisesRegex(ValueError, "memory_weight"):
            self.validate()
