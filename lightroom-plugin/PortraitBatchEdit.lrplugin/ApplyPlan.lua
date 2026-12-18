local LrDialogs = import "LrDialogs"
local copyPlan = require "CopyPlan"
local runTask = require "Task"

runTask("AI 人像批量修图", function(context)
    local selected = LrDialogs.runOpenPanel {
        title = "选择 preview-plan.csv 或 apply-plan.csv", fileTypes = {"csv"},
        canChooseFiles = true, canChooseDirectories = false, allowsMultipleSelection = false,
    }
    if selected and selected[1] then copyPlan(context, selected[1]) end
end)
