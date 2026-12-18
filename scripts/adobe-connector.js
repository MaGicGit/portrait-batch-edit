// Codex functions.exec adapter. No network client. Pass only the Adobe tools from the session.
// A transition which produces a visual always yields to the active conversation for inspection.
async function adobeStep(ctx, entry, event) {
    const {tools, load, store, image, scope} = ctx;
    const {step, key, session_key, uuid, input, sha256} = entry;
    const names = {
        upload: "asset_upload_file_from_url", preview: "asset_inline_preview",
        subject: "image_select_subject", invert: "image_invert_selection",
        adjust: "image_apply_adjustments", blemishes: "image_remove_blemishes",
        poll: "image_get_task_status"
    };
    const masked = step.action === "masked_tone";
    if (!scope?.initialized || entry.state !== "running" || step.executor !== "adobe" ||
        !scope.actions.includes(step.action) || !scope.uuids.includes(uuid) ||
        ![key, session_key, sha256].every(value => /^[0-9a-f]{64}$/.test(value))) {
        throw Error("Missing Adobe initialization, local reservation or explicit scope");
    }
    if (masked) {
        const amount = step.options?.exposure;
        if (step.selection !== "background" || !step.alternative_to || !Number.isFinite(amount) ||
            !amount || Math.abs(amount) > 0.2) throw Error("Invalid background operation");
    } else if (step.action !== "remove_blemishes" || step.decision !== "retouch" ||
               step.scope !== "whole_image") {
        throw Error("Unsupported operation");
    }
    const slot = "adobe:" + session_key;
    const state = load(slot) || {phase: "new", uuid, input, sha256, action: step.action};
    if (state.uuid !== uuid || state.input !== input || state.sha256 !== sha256 || state.action !== step.action)
        throw Error("Wrong image or step");
    function save(phase) {
        state.phase = phase;
        store(slot, state);
        return {phase, key, ...(state.note ? {importantNote: state.note} : {})};
    }
    function tool(name) {
        const fn = tools["mcp__codex_apps__adobe_" + names[name]];
        if (typeof fn !== "function") throw Error("Adobe capability unavailable: " + name);
        return fn;
    }
    const https = url => typeof url === "string" && /^https:\/\/[^/\s]+\/\S+$/i.test(url);
    async function call(name, args) {
        const response = await tool(name)(args);
        if (response.isError) throw Error("Adobe call failed: " + name);
        return response;
    }
    function payload(response) {
        if (response.structuredContent) return response.structuredContent;
        // Some MCP transports send only the JSON text representation of the tool result.
        const parts = response.content?.filter(part => part.type === "text");
        if (parts?.length !== 1) throw Error("No unambiguous Adobe result");
        return JSON.parse(parts[0].text);
    }
    async function show(url, phase) {
        if (!https(url)) throw Error("Missing Adobe image URI");
        save("inspect_" + phase);
        const response = await call("preview", {presignedUrl: url, size: 4096});
        const visual = response.content?.find(part => part.type === "image");
        if (!visual) throw Error("No inspectable image returned");
        image(visual);
        return save(phase);
    }
    async function process(name, args, target) {
        // Reserve before the remote call. A timeout is not permission to submit a second edit.
        save(name === "poll" ? "working" : "uncertain");
        const response = await call(name, args);
        const results = payload(response).results;
        if (results?.length !== 1) throw Error("Expected one Adobe result");
        const item = results[0];
        if (item.importantNote) state.note = item.importantNote;
        if (item.status === "working") {
            if (!item.taskId) throw Error("Missing task handle");
            state.task = item.taskId;
            state.target = target;
            return {...save("working"), pollInterval: item.pollInterval || 0};
        }
        delete state.task;
        if (item.success !== true || !https(item.outputUrl)) return save("failed");
        if (target === "subject") {
            state.subject = item.outputUrl;
            return process("invert", {maskURI: state.subject}, "mask");
        }
        if (target === "mask") {
            state.mask = item.outputUrl;
            return show(state.mask, "mask");
        }
        state.output = item.outputUrl;
        state.outputFile = item.outputFile;
        return show(state.output, "output");
    }
    if (event === "begin" && state.phase === "new") {
        for (const name of ["upload", "preview", "poll", ...(masked ? ["subject","invert","adjust"] : ["blemishes"])])
            tool(name);
        if (!scope.upload || !/\.png$/i.test(input)) throw Error("No permitted upload");
        save("uncertain");
        const response = await call("upload", {files: [input]});
        const assets = payload(response).assets;
        if (assets?.length !== 1 || !https(assets[0].presignedAssetUrl)) throw Error("Unresolved Adobe asset");
        state.source = assets[0].presignedAssetUrl;
        return show(state.source, "input");
    }
    if (event === "inspect" && state.phase.startsWith("inspect_")) {
        const phase = state.phase.slice(8);
        return show(phase === "input" ? state.source : state[phase], phase);
    }
    if (event === "poll" && state.phase === "working" && state.task)
        return process("poll", {taskId: state.task}, state.target);
    if (event === "input_ok" && state.phase === "input") {
        if (masked) return process("subject", {imageURI: state.source}, "subject");
        return process("blemishes", {imageURI: state.source, outputFileType: "png"}, "output");
    }
    if (event === "mask_ok" && masked && state.phase === "mask" && https(state.mask)) {
        return process("adjust", {imageURIs: [state.source], maskURI: state.mask,
            options: {exposure: step.options.exposure}, outputFileType: "png"}, "output");
    }
    if (event === "output_ok" && state.phase === "output") return save("accepted");
    if (event === "reject" && ["input", "mask", "output"].includes(state.phase)) return save("review");
    throw Error("Unexpected transition: " + state.phase + " / " + event);
}

if (typeof module !== "undefined") module.exports = adobeStep;
