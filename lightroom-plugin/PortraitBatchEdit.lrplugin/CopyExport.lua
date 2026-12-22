local LrDialogs = import "LrDialogs"
local Files = import "LrFileUtils"
local Path = import "LrPathUtils"
local ExportSession = import "LrExportSession"
local Csv = require "Csv"
local Develop = require "Develop"
local copyPlan = require "CopyPlan"
local writeNew = require "PreviewExport".writeNew

-- One rendition per session. Never resolve a virtual copy from a filename.
local function render(item, dest, stem)
    local copy = item.copy
    local function verify()
        assert(copy:getRawMetadata("isVirtualCopy") and
               copy:getRawMetadata("masterPhoto").localIdentifier == item.source.localIdentifier and
               Develop.stamp(item.source:getDevelopSettings()) == item.row.develop_stamp and
               Develop.stamp(copy:getDevelopSettings()) == item.stamp,
               "导出时照片发生变化 " .. item.row.source_path)
    end
    verify()
    local session = ExportSession {
        photosToExport = {copy},
        exportSettings = {
            LR_export_destinationType = "specificFolder", LR_export_destinationPathPrefix = dest,
            LR_export_useSubfolder = false, LR_reimportExportedPhoto = false, LR_collisionHandling = "skip",
            LR_renamingTokensOn = true, LR_tokens = "{{custom_token}}", LR_tokenCustomString = stem,
            LR_extensionCase = "lowercase", LR_format = "PNG", LR_export_colorSpace = "sRGB",
            LR_size_doConstrain = false, LR_embeddedMetadataOption = "copyrightOnly",
            LR_removeLocationMetadata = true, LR_useWatermark = false, LR_outputSharpeningOn = false,
        }
    }
    local path
    for _, rendition in session:renditions {stopIfCanceled=true} do
        assert(not path and rendition.photo == copy, "渲染返回了其他照片")
        local ok, result = rendition:waitForRender()
        assert(ok, result or "副本渲染失败")
        assert(result == Path.child(dest, stem .. ".png") and Files.exists(result), "显影输出路径异常")
        path = result
    end
    verify()
    return assert(path, "未返回显影图")
end

return function(context, row, running)
    local sync = row.phase == "sync"
    assert((row.phase == "preview" or row.phase == "batch" or sync) and Path.isAbsolute(row.plan_dir),
           "无效副本请求")
    row.running, row.reviewed = running, {}
    if row.phase == "batch" then
        local reviewed = Csv.parse(assert(Files.readFile(Path.child(Path.parent(running), "reviewed.csv"))))
        for _, identity in ipairs(reviewed) do row.reviewed[identity.uuid] = identity.copy_uuid end
    end
    local name = row.phase == "batch" and "apply-plan.csv" or "preview-plan.csv"
    local dest = Path.child(row.workdir, "rendered")
    assert(not Files.exists(dest), "请使用新的显影导出目录")
    local targets = assert(copyPlan(context, Path.child(row.plan_dir, name), row), "副本请求已取消")
    local ok, created = Files.createAllDirectories(dest)
    assert(ok and created, "无法新建显影目录")
    local lines = {"source_path,catalog_id,uuid,copy_uuid,copy_stamp,render_path,digest"}
    local keys = {}
    if sync then
        lines[1] = lines[1] .. ",original_stamp,basis,unsupported"
        for key in pairs(Develop.bounds) do keys[#keys + 1] = key end
        table.sort(keys)
        for _, key in ipairs(keys) do lines[1] = lines[1] .. ",before_" .. key .. ",after_" .. key end
    else
        lines[1] = lines[1] .. ",lens_status,lens_detail"
    end
    local progress = LrDialogs.showModalProgressDialog {
        title = "正在导出已显影虚拟副本", functionContext = context, cannotCancel = false,
    }
    for i, item in ipairs(targets) do
        assert(Files.exists(running) and not progress:isCanceled(), "已取消导出")
        local path = render(item, dest, string.format("copy_%05d", i))
        local values = {item.row.source_path, item.row.catalog_id, item.row.uuid,
                        assert(item.copy:getRawMetadata("uuid")), item.stamp, path, row.digest}
        if sync then
            values[#values + 1] = item.originalStamp
            values[#values + 1] = item.basis
            values[#values + 1] = item.unsupported
            for _, key in ipairs(keys) do
                values[#values + 1] = type(item.before[key]) == "number" and item.before[key] or ""
                values[#values + 1] = item.after[key] or ""
            end
        else
            values[#values + 1] = item.lensStatus
            values[#values + 1] = item.lensDetail
        end
        for j, value in ipairs(values) do values[j] = Csv.quote(value) end
        lines[#lines + 1] = table.concat(values, ",")
        progress:setPortionComplete(i, #targets)
    end
    assert(Files.exists(running) and not progress:isCanceled(), "已取消导出")
    progress:done()
    writeNew(Path.child(row.workdir, "copy-manifest.csv"), table.concat(lines, "\r\n") .. "\r\n")
end
