import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from portrait_edit.adobe_run import _image
from portrait_edit.photoshop import _embed_profile, _proof, geometry, render


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "copy_00001.png"
        self.before = Image.new("RGB", (400, 600), (155, 132, 120))
        self.before.putpixel((200, 300), (88, 34, 29))
        self.before.save(self.source)
        self.row = dict(render_path=str(self.source), **_image(self.source))
        self.action = dict(action="clone_patch", target=[0.5, 0.5], sample=[0.55, 0.5], radius=0.01)

    def test_geometry_uses_short_edge_and_rejects_unsafe_sampling(self):
        self.assertEqual(geometry((400, 600), [self.action]), [(200, 300, 220, 300, 4)])
        for override in (dict(sample=[0.51, 0.5]), dict(sample=[0.9, 0.8]), dict(radius=0.0005),
                         dict(target=[0.01, 0.5], sample=[0.06, 0.5])):
            with self.subTest(override=override), self.assertRaises(ValueError):
                geometry((400, 600), [{**self.action, **override}])
        with self.assertRaisesRegex(ValueError, "重叠"):
            geometry((400, 600), [self.action, self.action])

    def test_proof_requires_changes_at_the_target_and_nowhere_else(self):
        after = self.before.copy()
        pts = geometry(self.before.size, [self.action])
        proof = self.folder / "proof.png"
        with self.assertRaisesRegex(ValueError, "未改变"):
            _proof(self.before, after, pts, proof)
        after.putpixel((200, 300), (155, 132, 120))
        after.putpixel((20, 30), (255, 255, 255))
        with self.assertRaisesRegex(ValueError, "范围外"):
            _proof(self.before, after, pts, proof)
        self.assertFalse(proof.exists())
        after.putpixel((20, 30), (155, 132, 120))
        _proof(self.before, after, pts, proof)
        with Image.open(proof) as sheet:
            self.assertEqual(sheet.size, (648, 344))
            self.assertNotEqual(sheet.getpixel((160, 184)), sheet.getpixel((488, 184)))

    def test_profile_restored_without_reencoding_the_photoshop_pixels(self):
        png = self.folder / "retouch.png"
        self.before.save(png)
        initial = png.read_bytes()
        _embed_profile(png, b"fixture profile")
        self.assertEqual((self.folder / "untagged.png").read_bytes(), initial)
        self.assertTrue(png.read_bytes().endswith(initial[33:]))
        with Image.open(png) as result:
            self.assertEqual(result.info["icc_profile"], b"fixture profile")
            self.assertEqual(result.tobytes(), self.before.tobytes())

    def test_render_refuses_modified_input_or_mismatched_crop_before_launch(self):
        preview = self.folder / "thumb.jpg"
        Image.new("RGB", (300, 400)).save(preview)
        with patch("portrait_edit.photoshop._invoke") as host:
            with self.assertRaisesRegex(ValueError, "构图比例"):
                render(self.row, preview, [self.action], self.folder)
            Image.new("RGB", (400, 600)).save(self.source)
            with self.assertRaisesRegex(ValueError, "已更改"):
                render(self.row, preview, [self.action], self.folder)
            host.assert_not_called()

    def test_wrong_dimensions_are_rejected_and_input_is_preserved(self):
        with patch("portrait_edit.photoshop._invoke") as host:
            host.side_effect = lambda *args: Image.new("RGB", (40, 60)).save(self.folder / "retouch.png")
            with self.assertRaisesRegex(ValueError, "尺寸"):
                render(self.row, self.source, [self.action], self.folder)
            self.assertEqual(_image(self.source)["sha256"], self.row["sha256"])
            self.assertFalse((self.folder / "proof.png").exists())
