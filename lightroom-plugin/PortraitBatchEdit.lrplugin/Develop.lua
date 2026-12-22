local LrMD5 = import "LrMD5"
local Develop = {bounds = require "Bounds"}

-- Fixed per-copy settings from Adobe's Optics - Lens + CA Correction preset.
-- Let Lightroom use the EXIF of *this* copy. A profile name is never a plan input.
Develop.optics = {AutoLateralCA=1, LensProfileEnable=1, LensProfileSetup="LensDefaults"}

function Develop.flag(value)
    if value == true or value == 1 then return 1 end
    if value == false or value == 0 then return 0 end
    return ""
end

function Develop.lensResult(applied)
    local ca = Develop.flag(applied.AutoLateralCA)
    local enabled = Develop.flag(applied.LensProfileEnable)
    local state = {[1]="开", [0]="关", [""]="未读到"}
    local detail = "移除色差 " .. state[ca] .. "，启用配置文件校正 " .. state[enabled]
    local embedded = Develop.flag(applied.LensProfileIsEmbedded) == 1
    local name = applied.LensProfileName
    local status = "review"
    if embedded then
        status, detail = "embedded", detail .. "，内置配置文件"
    elseif type(name) == "string" and name:match("%S") and name:lower() ~= "none" then
        status, detail = "profile", detail .. "，配置文件 " .. name
    else
        detail = detail .. "，未能确认匹配的配置文件"
    end
    if Develop.flag(applied.EnableLensCorrections) == 0 then
        status, detail = "review", detail .. "，镜头校正面板已关闭"
    end
    if applied.LensProfileSetup == "Custom" then
        status, detail = "review", detail .. "，请核对自定义配置是否与镜头一致"
    end
    if ca ~= 1 or enabled ~= 1 then status = "review" end
    if status == "review" then detail = "需复核 · " .. detail end
    return status, detail
end

function Develop.digest(text)
    local digest = LrMD5.digest(text)
    if #digest == 16 then
        return (digest:gsub(".", function(c) return string.format("%02x", c:byte()) end))
    end
    return digest:lower()
end

-- Include inherited crops, profiles and masks, which can all change the preview.
local function encode(value)
    if type(value) == "table" then
        local fields = {}
        for key, item in pairs(value) do fields[#fields + 1] = encode(key) .. encode(item) end
        table.sort(fields)
        return "{" .. table.concat(fields) .. "}"
    end
    local s = type(value) == "number" and string.format("%.17g", value) or tostring(value)
    return type(value) .. #s .. ":" .. s
end

function Develop.stamp(settings)
    return Develop.digest(encode(settings))
end

-- Keep the actual rounded readback, including sliders inherited from the master.
-- Crop, profile and mask settings are fingerprinted, never transferred as slider deltas.
function Develop.snapshot(settings)
    local fields, other = {}, {}
    for key, value in pairs(settings) do
        if Develop.bounds[key] then
            if type(value) == "number" then
                fields[#fields + 1] = key .. "=" .. string.format("%.17g", value)
            end
        elseif key ~= "WhiteBalance" then
            other[key] = value
        end
    end
    table.sort(fields)
    return Develop.stamp(other) .. "|" .. table.concat(fields, "|")
end

function Develop.readSnapshot(snapshot)
    local values = {}
    for key, value in snapshot:gmatch("|(%w+)=([^|]+)") do
        assert(Develop.bounds[key] and not values[key], "代表照基线无效")
        values[key] = assert(tonumber(value), "代表照滑块读数无效")
    end
    return values, snapshot:match("^[^|]+")
end

function Develop.settings(row, sync)
    local result = {}
    -- Prior releases can still read a historical copy for sync. New writes require the full pair.
    for key, expected in pairs(Develop.optics) do
        if not sync or row[key] ~= nil then
            assert(row[key] == tostring(expected), "镜头校正参数缺失或无效，请重新 validate 并打样 " .. key)
            result[key] = expected
        end
    end
    for key, bounds in pairs(Develop.bounds) do
        local raw = row[key]
        if raw and raw ~= "" then
            local value = tonumber(raw)
            assert(value and value >= bounds[1] and value <= bounds[2], "显影参数超限 " .. key)
            result[key] = value
        end
    end
    if result.Temperature or result.Tint or result.IncrementalTemperature or result.IncrementalTint then
        result.WhiteBalance = "Custom"
    end
    return result
end

-- Numeric sliders can be rounded. Binary optics readbacks are checked separately by lensResult:
-- Lightroom can return a built-in profile or no matching profile for a particular file.
function Develop.verify(applied, requested, path)
    for key, target in pairs(requested) do
        if Develop.bounds[key] then
            local tolerance = 0.50001
            if key == "Exposure2012" then tolerance = 0.00501 end
            if key == "SharpenRadius" then tolerance = 0.05001 end
            local actual = applied[key]
            assert(type(actual) == "number" and math.abs(actual - target) <= tolerance,
                   "Lightroom 未保留目标参数 " .. key .. "，实际值 " .. tostring(actual) .. " · " .. path)
        end
    end
    if requested.AutoLateralCA and Develop.flag(applied.LensProfileIsEmbedded) ~= 1 then
        -- An explicit rejection of both switches is different from an unavailable profile.
        assert(Develop.flag(applied.AutoLateralCA) ~= 0 or Develop.flag(applied.LensProfileEnable) ~= 0,
               "Lightroom 未保留目标参数 AutoLateralCA 和 LensProfileEnable，请检查镜头校正面板 · " .. path)
    end
end

return Develop
