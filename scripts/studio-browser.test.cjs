// Optional browser smoke test. Pass the demo directory and the local Chromium executable.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");

(async () => {
  const root = path.resolve(process.argv[2]);
  const pages = JSON.parse(fs.readFileSync(path.join(root,"demo.json"),"utf8"));
  const browser = await chromium.launch({executablePath:process.argv[3], headless:true});
  const errors = [];
  try {
    for (const kind of ["audit", "compare", "gallery", "library"]) {
      const page = await browser.newPage({viewport:{width:1360,height:850}});
      page.setDefaultTimeout(5000);
      page.on("pageerror",e=>errors.push(e.message));
      page.on("console",m=>{if (m.type()==="error") errors.push(m.text());});
      await page.goto(pathToFileURL(pages[kind].page).href);
      const screenshot = name => page.screenshot({path:path.join(root,kind+"-"+name+".png"),fullPage:true});
      const noOverflow = async () => assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true);
      const select = id => page.locator("#"+id);
      if (kind !== "library") {
        await page.waitForFunction(()=>document.getElementById("right").naturalWidth>0);
        await select("plus").click();
        assert.equal(await select("scale").innerText(),"1.5×");
        await select("scale").click();
        if (kind !== "gallery") {
          const start = await select("line").boundingBox();
          await page.mouse.move(start.x,start.y+10);
          await page.mouse.down();
          await page.mouse.move(start.x+38,start.y+10);
          await page.mouse.up();
          assert(Number(await select("split").inputValue())>50);
        }
        await select("star").click();
        await select("annotate").click();
        const bounds = await select("canvas").boundingBox();
        const at = (x,y) => page.mouse.move(bounds.x+x*bounds.width,bounds.y+y*bounds.height);
        await at(.32,.34); await page.mouse.down(); await at(.52,.53); await page.mouse.up();
        assert.equal(await page.locator("#marks .pending").count(),1);
        await select("note").fill("保留这里的自然纹理");
        await select("save").click();
        if (kind === "compare") {
          assert.equal(await page.locator("#weights input").count(),3);
          await page.locator("#weights input").first().fill("3");
          await page.locator("#weights input").last().fill("2");
        }
        const [download] = await Promise.all([page.waitForEvent("download"),select("export").click()]);
        const saved = path.join(root,kind+"-feedback.json");
        await download.saveAs(saved);
        const data = JSON.parse(fs.readFileSync(saved,"utf8"));
        assert.equal(data.photos.length,1);
        assert(data.photos[0].favorite);
        assert(Math.abs(data.photos[0].notes[0].box[0]-.32)<.01);
        if (kind==="compare") assert.equal(Object.keys(data.mix.A).length,2);
        await select("next").click();
        await select("prev").click();
        assert.equal(await page.locator("#marks b").count(),1);
        await select("filter").selectOption("notes");
        assert.equal(await page.locator("#strip button").count(),1);
        await select("filter").selectOption("all");
      }
      await noOverflow(); await screenshot("desktop");
      await page.setViewportSize({width:390,height:840});
      await noOverflow(); await screenshot("phone");
      await page.close();
      console.log(kind+" OK");
    }
    assert.deepEqual(errors,[]);
  } finally {
    await browser.close();
  }
})().catch(e=>{ console.error(e); process.exitCode=1; });
