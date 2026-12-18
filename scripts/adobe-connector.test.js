const test = require("node:test");
const assert = require("node:assert/strict");
const adobeStep = require("./adobe-connector.js");

function fixture() {
    const prefix = "mcp__codex_apps__adobe_";
    const calls = [], images = [], storage = new Map();
    const entry = {key: "a".repeat(64), session_key: "b".repeat(64), sha256: "f".repeat(64), uuid: "copy-1",
        input: "D:/测试/copy_00001.png", state: "running", step: {action: "masked_tone", selection: "background",
            executor: "adobe", alternative_to: "L2", options: {exposure: -0.1}}};
    const url = name => "https://test.invalid/" + name;
    const result = item => ({structuredContent: {results: [item]}});
    const ok = name => result({success: true, outputUrl: url(name)});
    const tools = {};
    const stub = (name, fn) => {
        tools[prefix + name] = async args => { calls.push([name, args]); return fn(args); };
    };
    stub("asset_upload_file_from_url", ({files}) => {
        assert.deepEqual(files, [entry.input]);
        return {structuredContent: {assets: [{presignedAssetUrl: url("source")}]}};
    });
    stub("asset_inline_preview", ({presignedUrl}) => ({content: [{type: "image", data: presignedUrl}]}));
    stub("image_select_subject", () => ok("subject"));
    stub("image_invert_selection", ({maskURI}) => {
        assert.equal(maskURI, url("subject"));
        return ok("background");
    });
    stub("image_apply_adjustments", args => {
        assert.deepEqual(args, {imageURIs: [url("source")], maskURI: url("background"),
            options: {exposure: -0.1}, outputFileType: "png"});
        return result({status:"working", taskId:"one"});
    });
    stub("image_get_task_status", ({taskId}) => {
        if (taskId === "one") return result({status:"working", taskId:"two"});
        assert.equal(taskId, "two");
        return ok("edited");
    });
    stub("image_remove_blemishes", () => ok("clean"));
    const scope = {actions:["masked_tone"], uuids:[entry.uuid], initialized:true, upload:true};
    const ctx = {tools, scope, image: i => images.push(i.data),
        store: (k, v) => storage.set(k, structuredClone(v)), load: k => structuredClone(storage.get(k))};
    return {entry, scope, calls, images, url, stub, send: event => adobeStep(ctx, entry, event)};
}

test("background requires both visuals, polls the latest task and edits exactly once", async () => {
    const {send, calls, images, url} = fixture();
    assert.equal((await send("begin")).phase, "input");
    await assert.rejects(send("mask_ok"));
    assert.equal((await send("input_ok")).phase, "mask");
    assert.equal((await send("mask_ok")).phase, "working");
    await assert.rejects(send("mask_ok"));
    assert.equal((await send("poll")).phase, "working");
    assert.equal((await send("poll")).phase, "output");
    assert.equal((await send("output_ok")).phase, "accepted");
    assert.deepEqual(images, ["source","background","edited"].map(url));
    assert.equal(calls.filter(([name]) => name === "image_apply_adjustments").length, 1);
});

test("no upload without approval and no global adjustment after a rejected mask", async () => {
    const {send, calls, scope, entry} = fixture();
    scope.upload = false;
    await assert.rejects(send("begin"));
    scope.upload = true;
    entry.step.options.exposure = 0.21;
    await assert.rejects(send("begin"));
    entry.step.options.exposure = 0.1;
    assert.equal(calls.length, 0);
    await send("begin");
    await send("input_ok");
    await send("reject");
    await assert.rejects(send("mask_ok"));
    assert.ok(!calls.find(([name]) => name === "image_apply_adjustments"));
});

test("blemishes requires separate scope and never accepts check_original", async () => {
    const {send, calls, scope, entry} = fixture();
    entry.step = {action:"remove_blemishes", scope:"whole_image", executor:"adobe", decision:"retouch"};
    await assert.rejects(send("begin"));
    scope.actions.push("remove_blemishes");
    entry.step.decision = "check_original";
    await assert.rejects(send("begin"));
    assert.equal(calls.length, 0);
    entry.step.decision = "retouch";
    await send("begin");
    assert.equal((await send("input_ok")).phase, "output");
    assert.deepEqual(calls.map(c => c[0]), ["asset_upload_file_from_url", "asset_inline_preview",
        "image_remove_blemishes", "asset_inline_preview"]);
});

test("unreadable mask or timeout blocks submission and retries never repeat an uncertain edit", async () => {
    const {send, calls, stub} = fixture();
    await send("begin");
    stub("asset_inline_preview", () => ({content: []}));
    await assert.rejects(send("input_ok"));
    await assert.rejects(send("mask_ok"));
    stub("asset_inline_preview", () => ({content:[{type:"image"}]}));
    assert.equal((await send("inspect")).phase, "mask");
    stub("image_apply_adjustments", () => { throw Error("timeout"); });
    await assert.rejects(send("mask_ok"));
    await assert.rejects(send("mask_ok"));
    await assert.rejects(send("begin"));
    assert.equal(calls.filter(c => c[0] === "image_apply_adjustments").length, 1);
});

test("a separately authorized retry must load fresh input and mask", async () => {
    const {entry, send} = fixture();
    await send("begin");
    await send("input_ok");
    await send("reject");
    await assert.rejects(send("begin"));
    entry.session_key = "c".repeat(64);
    await assert.rejects(send("mask_ok"));
    assert.equal((await send("begin")).phase, "input");
    assert.equal((await send("input_ok")).phase, "mask");
});

test("accepts JSON text transports and refuses an ambiguous multi-image response", async () => {
    const {send, stub, url} = fixture();
    const reply = obj => ({content:[{type:"text",text:JSON.stringify(obj)}]});
    stub("asset_upload_file_from_url", () => reply({assets:[{presignedAssetUrl:url("source")}]}));
    assert.equal((await send("begin")).phase, "input");
    stub("image_select_subject", () => reply({results:[{},{}]}));
    await assert.rejects(send("input_ok"), /Expected one/);
    await assert.rejects(send("mask_ok"));
});
