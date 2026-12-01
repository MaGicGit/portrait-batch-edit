local LrFileUtils = import "LrFileUtils"
local LrStringUtils = import "LrStringUtils"
local LrTasks = import "LrTasks"

-- The fixed program reads pairs of base64 lines from stdin. Paths and JPEG bytes
-- never pass through the command interpreter. One worker serves the whole export.
local program = [[
$ErrorActionPreference='Stop';
while ($null -ne ($name=[Console]::ReadLine())) {
    $line=[Console]::ReadLine();
    if ($null -eq $line) { exit 2 };
    $path=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($name));
    $data=[Convert]::FromBase64String($line);
    $file=[IO.File]::Open($path,'CreateNew','Write','None');
    try { $file.Write($data,0,$data.Length) } finally { $file.Dispose() }
}
]]
local command = '""%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"'
    .. ' -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -Command "'
    .. program:gsub("[\r\n]+", " ") .. '""'

local function encodedLine(data)
    return (LrStringUtils.encodeBase64(data):gsub("%s", ""))
end

return function(action)
    local pipe, pending = nil, {}
    local function writeNew(path, data)
        assert(not LrFileUtils.exists(path), "文件已存在，请选择新的工作目录 " .. path)
        if WIN_ENV and path:find("[\128-\255]") then
            if not pipe then pipe = assert(io.popen(command, "w"), "无法启动 Windows 文件写入程序") end
            assert(pipe:write(encodedLine(path), "\n", encodedLine(data), "\n"))
            assert(pipe:flush())
            pending[#pending + 1] = {path = path, size = #data}
        else
            local file, err = io.open(path, "wb")
            assert(file, tostring(err) .. " " .. path)
            local written, why = file:write(data)
            local closed, reason = file:close()
            assert(written and closed, why or reason or ("写入失败 " .. path))
        end
    end
    local ok, result = LrTasks.pcall(function() return action(writeNew) end)
    local closed, reason = true, nil
    if pipe then closed, reason = pipe:close() end
    if not ok then error(result) end
    assert(closed, reason or "Windows 文件写入失败")
    for _, file in ipairs(pending) do
        assert(LrFileUtils.fileAttributes(file.path).fileSize == file.size, "文件写入不完整 " .. file.path)
    end
    return result
end
