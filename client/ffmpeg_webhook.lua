-- MPV script: send the current stream to the webhook server for download.
-- Needs mpv 0.38 or newer, and curl (included in Windows 10/11).
--
-- Place this file in:
--   Linux:   ~/.config/mpv/scripts/ffmpeg_webhook.lua
--   Windows: %APPDATA%/mpv/scripts/ffmpeg_webhook.lua
--
-- Keybind, in input.conf:    ctrl+d script-message-to ffmpeg_webhook download-ffmpeg
-- uosc button, in uosc.conf: add button:ffmpeg_webhook to controls

-- Configuration
local WEBHOOK_URL = "http://YourIP:YourPort/hooks/download-stream"

local mp = require 'mp'
local utils = require 'mp.utils'
local msg = require 'mp.msg'
local input = require 'mp.input'
local script_name = mp.get_script_name()

-- Removed from the end of titles. Anything else after a dot is part of the title.
local EXTENSIONS = {}
for ext in ("mkv mp4 m4v mov webm ts avi flv m3u8 mpd mka m4a mp3 aac ac3 flac ogg opus wav"):gmatch("%S+") do
    EXTENSIONS[ext] = true
end

-- Suggest a filename based on the media title
local function default_name()
    local title = mp.get_property("media-title") or ""

    -- Without a real title, mpv uses the end of the URL: "video.m3u8?token=..."
    local stem, ext = title:match("^(.+)%.(%w+)%?%S*$")
    if not stem then
        stem, ext = title:match("^(.+)%.(%w+)$")
    end
    if stem and EXTENSIONS[ext:lower()] then
        title = stem
    end

    -- Replace only what isn't allowed in filenames, so umlauts etc. survive
    title = title:gsub('[/\\:*?"<>|]', "_")
    if title == "" then
        title = os.date("stream_%Y%m%d_%H%M%S")
    end
    return title
end

-- JSON with all non-ASCII characters as \uXXXX, because curl.exe on Windows
-- garbles umlauts in arguments (and mpv can't use stdin there)
local function to_ascii_json(value)
    return (utils.format_json(value):gsub("[\194-\244][\128-\191]+", function(char)
        local first = char:byte()
        local code = first >= 240 and first - 240 or first >= 224 and first - 224 or first - 192
        for i = 2, #char do
            code = code * 64 + char:byte(i) - 128
        end
        if code < 0x10000 then
            return string.format("\\u%04x", code)
        end
        code = code - 0x10000
        return string.format("\\u%04x\\u%04x", 0xD800 + math.floor(code / 0x400), 0xDC00 + code % 0x400)
    end))
end

local function send_request(request)
    mp.osd_message("Sending download request...", 10)

    mp.command_native_async({
        name = "subprocess",
        args = {
            "curl", "-sS", "--fail", "--connect-timeout", "5", "--max-time", "15",
            "-H", "Content-Type: application/json",
            "--data-binary", to_ascii_json(request),
            WEBHOOK_URL,
        },
        playback_only = false,
        capture_stdout = true,
        capture_stderr = true,
    }, function(success, result, err)
        if success and result.status == 0 then
            mp.osd_message("Download started: " .. request.name, 3)
            msg.info("Download request sent: " .. request.name)
        else
            local reason = (result and result.stderr or ""):gsub("%s+$", "")
            if reason == "" then
                reason = err or (result and result.error_string) or "unknown error"
            end
            mp.osd_message("Download request failed:\n" .. reason, 6)
            msg.error("Download request failed: " .. reason)
        end
    end)
end

local function download_stream()
    local url = mp.get_property("path")
    if not url or not url:match("^%a[%w+.-]*://") or url:match("^file://") then
        mp.osd_message("Not a stream, nothing to download", 3)
        return
    end

    -- Read everything now, the next file may be playing when the name is confirmed
    local request = {
        url = url,
        user_agent = mp.get_property("user-agent"),
        referrer = mp.get_property("referrer"),
    }
    local headers = mp.get_property_native("http-header-fields")
    if headers and #headers > 0 then
        request.headers = headers
    end

    input.get({
        prompt = "Enter filename:",
        default_text = default_name(),
        submit = function(name)
            input.terminate()
            request.name = name
            send_request(request)
        end,
    })
end

mp.register_script_message("download-ffmpeg", download_stream)

-- uosc button: hidden until uosc says it's there
local function set_button(button)
    mp.commandv('script-message-to', 'uosc', 'set-button', script_name, utils.format_json(button))
end

mp.register_script_message('uosc-version', function()
    set_button({
        icon = "download",
        tooltip = "Send current stream to FFmpeg webhook",
        command = "script-message download-ffmpeg",
        hide = false,
    })
end)

set_button({icon = "", hide = true})
