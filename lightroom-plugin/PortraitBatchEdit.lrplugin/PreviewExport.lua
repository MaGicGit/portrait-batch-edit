local LrDialogs = import "LrDialogs"
local LrTasks = import "LrTasks"
local LrFileUtils = import "LrFileUtils"
local LrPathUtils = import "LrPathUtils"
local LrDate = import "LrDate"
local Csv = require "Csv"
local Develop = require "Develop"
local withNewFiles = require "NewFiles"
local PreviewExport = {}

function PreviewExport.writeNew(path, data)
    withNewFiles(function(write) write(path, data) end)
end

local function thumbnail(photo, progress)
    local done, jpeg, err
    local request = photo:requestJpegThumbnail(2048, 2048, function(data, message)
        jpeg, err, done = data, message, true
    end)
    local deadline = LrDate.currentTime() + 120
    while not done do
        assert(request and LrDate.currentTime() < deadline, "Lightroom 预览请求超时")
        if progress:isCanceled() then return nil end
        LrTasks.sleep(0.05)
    end
    return assert(jpeg, err or "Lightroom 未返回预览")
end

function PreviewExport.photos(catalog, sourceFolder)
    local candidates
    if sourceFolder then
        local folder = assert(catalog:getFolderByPath(sourceFolder), "当前 Lightroom 目录未收录此文件夹 " .. sourceFolder)
        candidates = folder:getPhotos(true)
    else
        assert(catalog:getTargetPhoto(), "请先在 Lightroom 图库选中原片，或在提示词中指定已导入的原片目录")
        candidates = catalog:getTargetPhotos()
    end
    local photos = {}
    for _, photo in ipairs(candidates) do
        if not photo:getRawMetadata("isVirtualCopy") and not photo:getRawMetadata("isVideo") then
            photos[#photos + 1] = photo
        elseif not sourceFolder then
            error("请仅选择作为本次修图起点的原片，排除视频及虚拟副本")
        end
    end
    assert(#photos > 0, "指定范围内没有可导出的原片")
    if sourceFolder then
        table.sort(photos, function(a, b) return a.localIdentifier < b.localIdentifier end)
    end
    return photos
end

local function pathKey(path)
    if WIN_ENV then return path:gsub("/", "\\"):lower() end
    return path
end

-- Resolve the complete list before requesting any JPEG. Never change the user's selection.
function PreviewExport.byPaths(catalog, targets)
    local photos, errors, seen, uuids = {}, {}, {}, {}
    for _, row in ipairs(targets) do
        local path = row.source_path
        assert(path and LrPathUtils.isAbsolute(path) and row.selection_id and row.selection_id ~= "",
               "无效的选片编号或原片路径")
        local photo = catalog:findPhotoByPath(path)
        local reason
        if not photo then
            reason = "未导入当前目录"
        elseif photo:getRawMetadata("isVirtualCopy") or photo:getRawMetadata("isVideo") then
            reason = "虚拟副本或视频"
        elseif pathKey(photo:getRawMetadata("path")) ~= pathKey(path) then
            reason = "原片路径不符"
        elseif not photo:checkPhotoAvailability() then
            reason = "原片离线"
        else
            local uuid = photo:getRawMetadata("uuid")
            if not uuid or not uuid:match("^[%w%-_]+$") then
                reason = "原片 UUID 无效"
            elseif seen[photo.localIdentifier] or uuids[uuid] then
                reason = "重复引用原片"
            else
                seen[photo.localIdentifier], uuids[uuid] = true, true
                photos[#photos + 1] = photo
            end
        end
        if reason then errors[#errors + 1] = row.selection_id .. " · " .. reason .. " · " .. path end
    end
    assert(#photos > 0 and #errors == 0, "请求 " .. #targets .. " 张，可用 " .. #photos ..
           " 张，未导出预览\n" .. table.concat(errors, "\n"))
    return photos
end

local function optionalMetadata(photo, key)
    local ok, value = LrTasks.pcall(function() return photo:getFormattedMetadata(key) end)
    if ok and type(value) == "string" and value:match("%S") then return value end
    ok, value = LrTasks.pcall(function() return photo:getRawMetadata(key) end)
    return ok and type(value) == "string" and value:match("%S") and value or ""
end

local function writePreviews(context, catalog, photos, root, runningRequest, write, targets, selectionDigest)
    local previewDir = LrPathUtils.child(root, "previews")
    local manifest = LrPathUtils.child(root, "lightroom-manifest.csv")
    assert(not LrFileUtils.exists(manifest) and not LrFileUtils.exists(previewDir),
           "该目录已有导出结果。请为本次导出选择新的目录。")
    local ok, created = LrFileUtils.createAllDirectories(previewDir)
    assert(ok and created, "无法创建新的预览目录 " .. previewDir)
    local progress = LrDialogs.showModalProgressDialog {
        title = "正在导出 Lightroom 预览", functionContext = context, cannotCancel = false,
    }
    local function canceled()
        return progress:isCanceled() or (runningRequest and not LrFileUtils.exists(runningRequest))
    end
    local keys = {}
    for key in pairs(Develop.bounds) do keys[#keys + 1] = key end
    table.sort(keys)
    local header = {"local_identifier", "uuid", "source_path", "file_name", "preview_path",
                    "width", "height", "captured_at", "file_format", "catalog_id", "develop_stamp",
                    "camera_model", "lens", "base_AutoLateralCA", "base_LensProfileEnable"}
    if targets then
        header[#header + 1] = "selection_digest"
        header[#header + 1] = "selection_id"
    end
    for _, key in ipairs(keys) do header[#header + 1] = "base_" .. key end
    local lines = {table.concat(header, ",")}
    local catalogId = Develop.digest(catalog:getPath())
    for i, photo in ipairs(photos) do
        if canceled() then return end
        local function checkTarget()
            if targets then
                local expected = targets[i].source_path
                assert(pathKey(photo:getRawMetadata("path")) == pathKey(expected)
                       and not photo:getRawMetadata("isVirtualCopy") and not photo:getRawMetadata("isVideo")
                       and photo:checkPhotoAvailability(), "筛选原片状态已改变 " .. expected)
            end
        end
        checkTarget()
        progress:setCaption(i .. " / " .. #photos)
        local current = photo:getDevelopSettings()
        local stamp = Develop.stamp(current)
        local data = thumbnail(photo, progress)
        if not data or canceled() then return end
        checkTarget()
        assert(stamp == Develop.stamp(photo:getDevelopSettings()), "导出过程中原片显影设置已更改，请重新导出")
        local uuid = assert(photo:getRawMetadata("uuid"))
        assert(uuid:match("^[%w%-_]+$"), "无效照片 UUID")
        local preview = LrPathUtils.child(previewDir, "photo_" .. uuid .. ".jpg")
        write(preview, data)
        local source = photo:getRawMetadata("path")
        local values = {photo.localIdentifier, uuid, source, LrPathUtils.leafName(source), preview,
                        photo:getRawMetadata("width") or "", photo:getRawMetadata("height") or "",
                        photo:getRawMetadata("dateTimeOriginalISO8601") or "",
                        photo:getRawMetadata("fileFormat") or "", catalogId, stamp,
                        optionalMetadata(photo, "cameraModel"), optionalMetadata(photo, "lens"),
                        Develop.flag(current.AutoLateralCA), Develop.flag(current.LensProfileEnable)}
        if targets then
            values[#values + 1] = selectionDigest
            values[#values + 1] = targets[i].selection_id
        end
        for _, key in ipairs(keys) do
            values[#values + 1] = type(current[key]) == "number" and current[key] or ""
        end
        for j, value in ipairs(values) do values[j] = Csv.quote(value) end
        lines[#lines + 1] = table.concat(values, ",")
        progress:setPortionComplete(i, #photos)
    end
    if canceled() then return end
    local temp = LrPathUtils.child(root, "lightroom-manifest.tmp")
    write(temp, table.concat(lines, "\r\n") .. "\r\n")
    progress:done()
    return temp
end

function PreviewExport.write(context, catalog, photos, root, runningRequest, targets, selectionDigest)
    local temp = withNewFiles(function(write)
        return writePreviews(context, catalog, photos, root, runningRequest, write, targets, selectionDigest)
    end)
    if not temp or (runningRequest and not LrFileUtils.exists(runningRequest)) then return end
    local manifest = LrPathUtils.child(root, "lightroom-manifest.csv")
    assert(LrFileUtils.move(temp, manifest), "发布清单失败")
    return manifest
end

return PreviewExport
