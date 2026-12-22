import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from portrait_edit import full_size, layers, portrait, quality, skin
from portrait_edit.adobe_run import _image
from portrait_edit.delivery import _encode, output_settings
from portrait_edit.photoshop import _proof


def rect(x, y, width=.05, height=.05):
    return [[x,y], [x+width,y], [x+width,y+height], [x,y+height]]


def detail(area, **settings):
    return dict(action="portrait_detail", polygon=rect(.3, .4), area=area, adjustments=settings)


def compiled(action, strength="natural"):
    item = dict(decision="retouch", location="单人", observation="试修", instruction="分层",
                stop_when="自然", photoshop_action=action)
    review = dict(review_key="a"*64, observation="测试", composition="水平线", tone="中性",
                  photoshop_review=[item])
    return full_size._compile(review, strength)[0]


class PortraitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.image = Image.new("RGB", (1000, 1200), (166, 133, 117))

    def regions(self, step, protect=()):
        return portrait.prepare(self.image.size, [step], [], [], protect)[0]

    def test_every_area_maps_to_bounded_numeric_photoshop_layers(self):
        for area, fields in portrait.ALLOWED.items():
            for key in sorted(fields):
                change = -1 if (area == "background" and key == "light" or key in ("red", "warmth")) else 1
                a = detail(area, **{key: change})
                if key in portrait.FREQUENCY:
                    a["face_width"] = .6
                for strength in skin.STRENGTHS:
                    with self.subTest(area=area, key=key, strength=strength):
                        if key in portrait.FREQUENCY and strength == "natural":
                            with self.assertRaises(ValueError):
                                compiled(a)
                            continue
                        region, = self.regions(compiled(a, strength))
                        row, = region.numbers()
                        self.assertTrue(all(type(v) is int for v in row))
                        self.assertEqual(layers.EFFECTS[row[2]-1], layers.part(key))
                        self.assertTrue(0 < row[6] <= 100)

    def test_bad_areas_strengths_and_unsupported_recipes_fail_closed(self):
        valid = detail("iris", light=1)
        for invalid in (dict(valid, action="liquify"), dict(valid, command="run"), dict(valid, area="all"),
                        dict(valid, polygon=rect(.3,.4,.22,.4)), detail("teeth", warmth=2), detail("lips", blur=1),
                        detail("sclera", red=1), detail("hair", sharpen=1, denoise=1),
                        detail("face", light=4), detail("iris", light=0), detail("background", light=1),
                        detail("iris", light=True), detail("skin", frequency_high=1)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compiled(invalid, "commercial")
        split = dict(detail("skin", frequency_low=1), face_width=.38)
        with self.assertRaisesRegex(ValueError, "像素不足"):
            self.regions(compiled(split, "refined"))

    def test_clone_excludes_features_edges_and_other_samples(self):
        step = compiled(dict(action="clone_region", area="flyaway", polygon=rect(.3,.4), sample=[.40,.425]))
        region, = self.regions(step)
        self.assertEqual(region.effects["clone"][:2], (-75, 0))
        for sample in ([.34,.425], [.905,.425]):
            with self.assertRaisesRegex(ValueError, "取样"):
                self.regions(dict(step, sample=sample))
        for guard in (rect(.31,.42), rect(.39,.42)):
            with self.assertRaisesRegex(ValueError, "相交"):
                self.regions(step, [guard])
        with self.assertRaisesRegex(ValueError, "重叠"):
            portrait.validate([step, compiled(detail("face", light=1))])

    def test_proof_stops_protected_or_stray_pixels_and_records_local_metrics(self):
        areas = self.regions(compiled(detail("face", light=1)))
        after = self.image.copy()
        after.paste((168,135,119), (309,491,341,528))
        path = self.folder/"proof.png"
        after.putpixel((850,900), (166,118,123))
        with self.assertRaisesRegex(ValueError, "保护区"):
            _proof(self.image, after, [], path, details=areas,
                   guards=[portrait.pixels(rect(.83,.73), self.image.size)])
        with self.assertRaisesRegex(ValueError, "范围外"):
            _proof(self.image, after, [], path, details=areas)
        after.putpixel((850,900), self.image.getpixel((850,900)))
        metrics = {}
        _proof(self.image, after, [], path, details=areas, metrics=metrics)
        self.assertGreater(metrics["detail_checks"][0]["light_delta"], 0)
        self.assertTrue(path.exists())

    def test_skin_reference_uses_relative_change_and_identifies_light_layer(self):
        areas = self.regions(compiled(detail("face", light=3), "commercial"))
        pair = dict(face=[.325,.425], body=[.45,.43])
        after = self.image.copy()
        after.paste((175,142,126), (309,491,341,528))
        with self.assertRaises(layers.LayerIssue) as caught:
            quality.compare_skin(self.image, after, [pair], areas)
        self.assertEqual(caught.exception.layer, "P1.light")
        after.paste((175,142,126), (440,500,490,540))
        self.assertEqual(quality.compare_skin(self.image, after, [pair], areas)[0]["face_body_light_change"], 0)

    def test_excessive_sharpening_blur_seams_and_repeated_texture_are_attributed(self):
        original = self.image.copy()
        draw = ImageDraw.Draw(original)
        for x in range(310,340,2):
            draw.line((x,490,x,530), (171,138,122))
        for settings in (dict(sharpen=1), dict(denoise=1), dict(light=1)):
            key = next(iter(settings))
            region, = self.regions(compiled(detail("hair", **settings)))
            after = self.image.copy()
            if key == "sharpen":
                for x in range(310,340,2):
                    ImageDraw.Draw(after).line((x,490,x,530), (189,156,140))
            elif key == "light":
                after.paste((174,141,125), (300,480,351,541))
            with self.assertRaises(layers.LayerIssue) as caught:
                quality.check_detail(original, after, ImageChops.difference(original, after), region)
            self.assertEqual(caught.exception.layer, "P1." + key)
        before = self.image.copy()
        for i in range(390,420,2):
            ImageDraw.Draw(before).line((i,470,i,530), (210,200,180))
        after = before.copy()
        after.paste(before.crop((385,485,415,515)), (285,485))
        with self.assertRaisesRegex(layers.LayerIssue, "重复|复制"):
            quality.check_patch(before, after, ImageChops.difference(before, after), (300,500,400,500,15), 2)

    def test_profile_size_sharpening_and_icc_do_not_change_source(self):
        source = self.folder/"copy_00001.png"
        self.image.paste((80,90,100), (400,500,500,600))
        self.image.save(source, icc_profile=b"fixture")
        row = dict(render_path=str(source), **_image(source))
        for profile, edge, size in (("social", 480, [400,480]), ("print", 3000, [1000,1200]),
                                    ("original", None, [1000,1200])):
            settings = output_settings("png", profile=profile, long_edge=edge)
            path = self.folder / (profile+".png")
            checksum, actual = _encode(row, path, settings)
            self.assertEqual(actual, size)
            self.assertEqual(checksum == row["sha256"], profile == "original")
            with Image.open(path) as result:
                self.assertEqual(result.info["icc_profile"], b"fixture")
                if profile == "print":
                    self.assertAlmostEqual(result.info["dpi"][0], 300, delta=1)
                    self.assertNotEqual(result.getpixel((400,500)), self.image.getpixel((400,500)))
        self.assertEqual(_image(source)["sha256"], row["sha256"])
        self.assertEqual(output_settings(profile="social")["long_edge"], 2048)
        self.assertIsNone(output_settings(profile="original", defaults=output_settings(profile="social"))["long_edge"])
        for invalid in (True, 0, 128, 30001):
            with self.assertRaises(ValueError):
                output_settings(long_edge=invalid)
