local action = arg[1] or "ping"
local payload = arg[2] or ""

local function escape_json(str)
    return str
        :gsub("\\", "\\\\")
        :gsub('"', '\\"')
        :gsub("\n", "\\n")
        :gsub("\r", "\\r")
end

if action == "ping" then
    print(string.format('{"ok":true,"backend":"lua","echo":"%s"}', escape_json(payload)))
elseif action == "chat" then
    print(string.format('{"ok":true,"backend":"lua","text":"[lua echo] %s"}', escape_json(payload)))
else
    print(string.format('{"ok":false,"backend":"lua","error":"unknown action: %s"}', escape_json(action)))
end
