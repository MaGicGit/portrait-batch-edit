"""Generate offline UI fixtures with the Lua SDK double, never a live catalog."""
from pathlib import Path

from test_studio import fixture, save
from test_lightroom import LightroomWorkflow
from portrait_edit import automatic, adobe_run
from portrait_edit.studio import desk, versions, library
from PIL import Image, ImageDraw


def main():
    root = adobe_run._allocate(Path(__file__).resolve().parents[2] / "build", "studio-demo")
    test = LightroomWorkflow()
    test.setUp()
    try:
        job = fixture(root/"模拟人像")
        test.job = job
        test.g.tempDir = str(job)
        for n, row in enumerate(test.manifest["photos"]):
            name = job/f"机位 {n}"/"同名.jpg"
            row.update(preview_path=str(name), width=360, height=480)
            test.plan["photos"][n].update(preview_path=str(name), notes="模拟人像 · 窗光与背景色对照")
        save(job/"manifest.json",test.manifest)
        test.framing_plan()
        test.plan["framing"]["ratios"] = ["full","4:5","1:1"]
        test.compile_plan()
        def render(path, exposure):
            img = Image.new("RGB",(360,480),(38, int(85+exposure*40), int(110+exposure*22)))
            brush = ImageDraw.Draw(img)
            brush.ellipse([70, 70, 290, 330], fill=(224, int(158+exposure*25), 112))
            brush.rectangle([110, 174, 141, 184], fill=(70, 68, 59))
            brush.rectangle([210, 174, 241, 184], fill=(70, 68, 59))
            brush.arc([136, 202, 220, 271], 18, 162, fill=(112, 38, 41), width=4)
            brush.ellipse([15, 342, 330, 661], fill=(28, 102, 168))
            with Path(path).open("xb") as f:
                img.save(f, "PNG")
        test.g.saveRender = render
        first = test.with_plugin(automatic.preview,job,confirmed=True)
        out = test.with_plugin(automatic.finish,job,first["run"],reviewed=True)
        looks = test.with_plugin(versions.variants,job,confirmed=True)
        pages = dict(job=str(job), audit=desk.board(job,delivery=out["manifest"]),
                     gallery=desk.board(job,delivery=out["manifest"],client=True,watermark="SAMPLE"),
                     compare=looks["comparison"],library=library.index(root))
        save(root/"demo.json",pages)
        print(root)
    finally:
        test.doCleanups()


if __name__ == "__main__":
    main()
