# ffmpeg-webhook

Personal project - I have no idea what I'm doing, and this exists so I don't forget how it works.

When I'm watching something in MPV and want to keep it, I'd rather download it directly to my server where it belongs, instead of downloading to my PC and moving it over. Other download tools exist, but some streams only work well with ffmpeg - and if it plays in MPV, chances are ffmpeg can grab it too (direct streams only - YouTube and the like are another animal entirely).

Since ffmpeg isn't really a download manager and not exactly fast, there's a small web dashboard (via websocketd) that shows whether a download actually started, how far along it is, and if it finished. Don't expect too much from it - it's just there so you're not staring into the void wondering if anything is happening.

Runs on a Debian LXC on Proxmox. Should work on any Debian/Ubuntu.

## How it works

```
MPV (lua) ──POST──▶ webhook ──▶ download-stream.sh ──▶ ffmpeg-progress.py ──▶ ffmpeg (-c copy)
                       ▲                                      │
                     retry                                    ▼
                       │                   /var/lib/ffmpeg-webhook/<id>.json
                       │                                      │
Browser ◀──WS──▶ websocketd ──▶ ws-progress.sh ──▶ ws-progress.py
```

Every download has its own status file, rewritten once a second. The dashboard shows whatever is in that folder, so it still knows what happened while it was closed.

## Install

```
apt install -y git
git clone https://github.com/Deulfi/ffmpeg-webhook /opt/ffmpeg-webhook
cd /opt/ffmpeg-webhook
./install.sh
```

Then set `DOWNLOAD_DIR` in `.env`.

## MPV client setup

Needs mpv 0.38 or newer. Copy `client/ffmpeg_webhook.lua` to your MPV scripts folder:

| OS | Path |
|---|---|
| Linux | `~/.config/mpv/scripts/ffmpeg_webhook.lua` |
| Windows | `%APPDATA%\mpv\scripts\ffmpeg_webhook.lua` |

Edit `WEBHOOK_URL` at the top of the file:

```lua
local WEBHOOK_URL = "http://<server>:9000/hooks/download-stream"
```

Keybind, add to `input.conf`:

```
ctrl+d script-message-to ffmpeg_webhook download-ffmpeg
```

uosc button, add to `controls` in `uosc.conf`:

```
button:ffmpeg_webhook
```

## Usage

1. Play a stream in MPV
2. Ctrl+D (or click the uosc download button)
3. Confirm/edit the filename
4. Watch progress at `http://<server>:8080/`

Good to know:

- Files are saved as `.mkv` unless the name ends in another media extension like `.mp4`.
- Existing files are never overwritten, the new one becomes `name_2.mkv`.
- MPV's user agent, referrer and HTTP headers are passed on to ffmpeg.
- **Stop** on a live stream finishes the recording normally. On anything else, the incomplete file stays as `name.part-<id>.mkv`. Same for failed downloads.
- **Retry** starts over from the beginning and doesn't delete the old `.part-` file.
- **Clear finished** only clears the list, not the files.

## Update

```
cd /opt/ffmpeg-webhook
git pull
./install.sh
```

Updates ffmpeg, webhook and websocketd, then restarts the services. It refuses to run while downloads are active, unless you use `./install.sh --force`.

## Config

`.env`:

| Var | Default | Purpose |
|---|---|---|
| `WEBHOOK_PORT` | 9000 | webhook listen port |
| `WEBSOCKET_PORT` | 8080 | dashboard + websocket port |
| `DOWNLOAD_DIR` | `/opt/ffmpeg-webhook/downloads` | where files land |

Restart the services after changing a port.

## Debugging

```
ls /var/lib/ffmpeg-webhook/              # <id>.json = status, <id>.log = ffmpeg output
journalctl -fu webhook
journalctl -fu websocketd
```

## File overview

```
/opt/ffmpeg-webhook/
├── .env                          your config (gitignored)
├── .env.example
├── config/
│   ├── webhook.conf              webhook endpoint definition
│   ├── webhook.service           systemd unit (overrides distro unit)
│   └── websocketd.service        systemd unit
├── scripts/
│   ├── download-stream.sh        webhook entrypoint
│   ├── ffmpeg-progress.py        runs ffmpeg, writes the status file
│   ├── ws-progress.sh            websocketd entrypoint
│   └── ws-progress.py            sends status to the dashboard, handles its buttons
├── web/                          dashboard
├── client/ffmpeg_webhook.lua     MPV script
└── install.sh                    install + update
```
