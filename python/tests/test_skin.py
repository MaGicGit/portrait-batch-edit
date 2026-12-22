import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from portrait_edit import skin
from portrait_edit.photoshop import _proof


def recipe(**settings):
    return dict(action="skin_retouch", area="cheek", adjustments=settings,
                polygon=[[0.3, 0.3], [0.5, 0.3], [0.5, 0.5], [0.3, 0.5]])


class SkinTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.proof = Path(folder.name) / "proof.png"
        self.image = Image.new("RGB", (400, 600), (180, 130, 110))

    def test_skin_geometry_and_profile_bounds(self):
        action = recipe(smooth=3, red=-2, tint=1, warmth=-1, light=2)
        for strength, maximum in (("natural", 12), ("refined", 17), ("commercial", 24)):
            region, = skin.prepare(self.image, [dict(action, strength=strength)], [])
            self.assertEqual(region.center, (160, 240))
            self.assertEqual(region.smooth, maximum)
            self.assertEqual(region.layer_count, 3)
            self.assertTrue(all(type(value) is int for value in region.numbers()))
            self.assertLess(region.balance[0], 0)
            self.assertLess(region.balance[1], 0)
            self.assertGreater(region.balance[2], 0)
        natural, = skin.prepare(self.image, [recipe(light=-1)], [])
        self.assertEqual((natural.strength, natural.layer_count, natural.light, natural.smooth),
                         ("natural", 1, -2, 0))
        reverse, = skin.prepare(self.image, [dict(action, polygon=action["polygon"][::-1])], [])
        self.assertEqual(reverse.polygon, natural.polygon)

    def test_skin_geometry_rejects_spill_and_bad_sampling(self):
        action = recipe(light=1)
        for polygon in ([[0.1, 0.1], [0.7, 0.1], [0.7, 0.75]],
                        [[0.2, 0.2], [0.4, 0.4], [0.4, 0.2], [0.2, 0.4]],
                        [[0.1, 0.1], [0.1, 0.11], [0.15, 0.1]],
                        [[0.001, 0.3], [0.08, 0.4], [0.06, 0.25]]):
            with self.subTest(polygon=polygon), self.assertRaises(ValueError):
                skin.prepare(self.image, [dict(action, polygon=polygon)], [])
        with self.assertRaisesRegex(ValueError, "重叠"):
            skin.prepare(self.image, [action, dict(action, polygon=[[0.4, 0.4], [0.6, 0.4], [0.6, 0.6]])], [])
        sample = recipe(match=[0.65, 0.4])
        region, = skin.prepare(self.image, [sample], [])
        self.assertEqual((region.match, region.sample), (16, (180, 130, 110)))
        with self.assertRaisesRegex(ValueError, "取样"):
            skin.prepare(self.image, [sample], [(260, 240, 280, 240, 4)])
        self.image.paste((230, 79, 60), (256, 236, 264, 244))
        with self.assertRaisesRegex(ValueError, "相差过大"):
            skin.prepare(self.image, [sample], [])

    def test_skin_proof_checks_actual_polygon_and_direction(self):
        action = dict(recipe(light=1), polygon=[[0.3, 0.3], [0.5, 0.3], [0.5, 0.5]])
        regions = skin.prepare(self.image, [action], [])
        after = self.image.copy()
        with self.assertRaisesRegex(ValueError, "没有可核验"):
            _proof(self.image, after, [], self.proof, regions)
        after.paste((178, 128, 108), (165, 199, 190, 231))
        with self.assertRaisesRegex(ValueError, "亮度"):
            _proof(self.image, after, [], self.proof, regions)
        after.paste((182, 132, 112), (165, 199, 190, 231))
        # Inside the bounding box, outside the actual triangle.
        after.putpixel((124, 290), (182, 132, 112))
        with self.assertRaisesRegex(ValueError, "范围外"):
            _proof(self.image, after, [], self.proof, regions)
        self.assertFalse(self.proof.exists())
        after.putpixel((124, 290), self.image.getpixel((124, 290)))
        checks = _proof(self.image, after, [], self.proof, regions)
        self.assertGreater(checks[0]["light_delta"], 0)
        self.assertIsNone(checks[0]["detail_ratio"])
        with Image.open(self.proof) as proof:
            self.assertEqual(proof.height, self.image.height + 24 + 344)
            # Outlines appear only on the overview, above the unmarked before/after crops.
            self.assertEqual(proof.getpixel((124+160, 24+180)), (255, 219, 103))
            self.assertEqual(proof.getpixel((160, 648+160)), (180, 130, 110))
            self.assertEqual(proof.getpixel((488, 648+160)), (182, 132, 112))

    def test_skin_rejects_over_smoothing_color_casts_and_wrong_match(self):
        after = self.image.copy()
        after.paste((210, 115, 110), (120, 180, 201, 301))
        with self.assertRaisesRegex(ValueError, "偏色"):
            _proof(self.image, after, [], self.proof, skin.prepare(self.image, [recipe(red=1)], []))
        self.image.paste((170, 135, 110), (256, 236, 264, 244))
        after = self.image.copy()
        after.paste((184, 128, 110), (120, 180, 201, 301))
        with self.assertRaisesRegex(ValueError, "参照"):
            _proof(self.image, after, [], self.proof, skin.prepare(self.image, [recipe(match=[0.65, 0.4])], []))
        after = self.image.copy()
        draw = ImageDraw.Draw(self.image)
        for x in range(120, 201, 2):
            draw.line((x, 180, x, 300), (183, 133, 113))
        with self.assertRaisesRegex(ValueError, "纹理损失"):
            _proof(self.image, after, [], self.proof, skin.prepare(self.image, [recipe(smooth=1)], []))
