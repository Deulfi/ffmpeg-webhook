#!/usr/bin/env python3
"""Download one stream with ffmpeg and keep its status in STATE_DIR/<id>.json.

Argument: the webhook's JSON payload
    {"url": "...", "name": "...", "user_agent": "...", "referrer": "...", "headers": ["Key: value"]}
Only url is required.

The status file is rewritten every second, so ws-progress.py can tell a dead job
by its age. Creating STATE_DIR/<id>.stop asks the job to stop.
"""
import collections
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time

STATE_DIR = os.environ.get("STATE_DIR") or "/var/lib/ffmpeg-webhook"
DEFAULT_EXT = ".mkv"  # unlike mp4, still playable when cut off
EXTENSIONS = {
    ".mkv", ".mp4", ".m4v", ".mov", ".webm", ".ts", ".avi", ".flv",
    ".mka", ".m4a", ".mp3", ".aac", ".ac3", ".flac", ".ogg", ".opus", ".wav",
}
# What to convert text subtitles to when the container can't hold the original ones
TEXT_SUBTITLES = {".mkv": "srt", ".mp4": "mov_text", ".m4v": "mov_text", ".mov": "mov_text"}
SUBTITLE_ERROR = re.compile(r"Subtitle codec|Could not find tag for codec")


def split_name(name):
    """Turn the requested name into a safe (stem, extension)."""
    name = re.sub(r'[/\\:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if ext.lower() not in EXTENSIONS:
        stem, ext = name, DEFAULT_EXT
    # Filenames are limited to 255 bytes; leave room for the suffixes
    stem = stem.encode("utf-8", "ignore")[:200].decode("utf-8", "ignore").strip()
    return stem or time.strftime("stream_%Y%m%d_%H%M%S"), ext


def move_to_free_name(part, directory, stem, ext):
    """Rename part to stem.ext, or stem_2.ext, ... if that is taken."""
    number = 1
    while True:
        name = f"{stem}{ext}" if number == 1 else f"{stem}_{number}{ext}"
        path = os.path.join(directory, name)
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL))  # reserve it
        except FileExistsError:
            number += 1
            continue
        os.replace(part, path)
        return name


def input_options(request):
    """Send the same HTTP headers mpv used."""
    if not re.match(r"https?://", request["url"], re.I):
        return []
    options = []
    if request.get("user_agent"):
        options += ["-user_agent", request["user_agent"]]
    if request.get("referrer"):
        options += ["-referer", request["referrer"]]
    if request.get("headers"):
        options += ["-headers", "".join(h + "\r\n" for h in request["headers"])]
    return options


class Job:
    def __init__(self, request):
        self.request = request
        self.id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        self.stem, self.ext = split_name(str(request.get("name") or ""))
        self.base = os.path.join(STATE_DIR, self.id)
        self.log_path = self.base + ".log"
        self.process = None
        self.stop_requested = None  # time of the request
        self.samples = collections.deque(maxlen=10)
        self.finished = threading.Event()
        self.status = {
            "id": self.id,
            "name": self.stem + self.ext,
            "state": "running",  # running, done, stopped, error
            "started": time.time(),
            "ended": None,
            "duration": None,    # seconds; stays None for live streams
            "seconds": None,     # seconds downloaded so far
            "size": 0,
            "rate": None,        # bytes per second
            "speed": None,       # 2.0 = twice as fast as playback
            "error": None,
            "request": request,  # for retry
        }

    def save(self):
        temp = self.base + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(self.status, f)
        os.replace(temp, self.base + ".json")

    def heartbeat(self):
        """Background thread: save the status and watch for a stop request."""
        while not self.finished.wait(1):
            self.samples.append((time.time(), self.status["size"]))
            (t0, size0), (t1, size1) = self.samples[0], self.samples[-1]
            if t1 > t0:
                self.status["rate"] = max(0, (size1 - size0) / (t1 - t0))
            try:
                self.save()
            except OSError:
                pass  # disk full or similar, try again in a second
            if self.stop_requested is None and os.path.exists(self.base + ".stop"):
                self.stop_requested = time.time()
            if self.stop_requested is not None:
                self.stop_ffmpeg(time.time() - self.stop_requested)

    def stop_ffmpeg(self, waited):
        """Ask nicely so ffmpeg can finish the file, get rougher if it's stuck."""
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            if waited < 10:
                process.stdin.write(b"q")
                process.stdin.flush()
            elif waited < 20:
                process.terminate()
            else:
                process.kill()
        except OSError:
            pass  # it just exited

    def log_text(self, last_bytes=None):
        with open(self.log_path, "rb") as f:
            if last_bytes:
                f.seek(max(0, os.path.getsize(self.log_path) - last_bytes))
            return f.read(65536).decode("utf-8", "replace")

    def read_duration(self):
        match = re.search(r"Duration: (\d+):(\d\d):(\d\d\.\d+)", self.log_text())
        if match:
            hours, minutes, seconds = match.groups()
            self.status["duration"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds) or None

    def run_ffmpeg(self, output, extra):
        command = ["ffmpeg", "-hide_banner", "-nostats", "-progress", "pipe:1", "-y",
                   *input_options(self.request), "-i", self.request["url"],
                   "-c", "copy", *extra, output]
        with open(self.log_path, "ab") as log:
            self.process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        for line in self.process.stdout:
            key, _, value = line.decode("utf-8", "replace").strip().partition("=")
            try:
                if key == "out_time_us":
                    if self.status["seconds"] is None:
                        self.read_duration()
                    self.status["seconds"] = max(0, int(value) / 1e6)
                elif key == "total_size":
                    self.status["size"] = int(value)
                elif key == "speed":
                    self.status["speed"] = float(value.rstrip("x"))
            except ValueError:
                pass  # "N/A" until the first packets arrive
        return self.process.wait()

    def download(self):
        directory = os.environ["DOWNLOAD_DIR"]
        os.makedirs(directory, exist_ok=True)
        part = os.path.join(directory, f"{self.stem}.part-{self.id}{self.ext}")

        code = self.run_ffmpeg(part, [])
        if code and self.stop_requested is None and SUBTITLE_ERROR.search(self.log_text(4000)):
            # The container can't hold these subtitles: convert them, else drop them
            attempts = [["-sn"]]
            if self.ext.lower() in TEXT_SUBTITLES:
                attempts.insert(0, ["-c:s", TEXT_SUBTITLES[self.ext.lower()]])
            for extra in attempts:
                self.status["seconds"] = None
                code = self.run_ffmpeg(part, extra)
                if code == 0 or self.stop_requested is not None:
                    break

        status = self.status
        stopped = self.stop_requested is not None
        if not os.path.exists(part) or os.path.getsize(part) == 0 or (code and not status["seconds"]):
            # Nothing useful was downloaded
            if os.path.exists(part):
                os.remove(part)
            status["size"] = 0
            status["state"] = "stopped" if stopped else "error"
        elif (code == 0 and not stopped) or (stopped and not status["duration"]):
            # Stopping is the normal way to end a live recording
            status["size"] = os.path.getsize(part)
            status["name"] = move_to_free_name(part, directory, self.stem, self.ext)
            status["state"] = "done"
        else:
            # Incomplete, but what's there may still be wanted
            status["size"] = os.path.getsize(part)
            status["name"] = os.path.basename(part)
            status["state"] = "stopped" if stopped else "error"

        if status["state"] == "error":
            lines = [line.strip()[:300] for line in self.log_text(4000).splitlines() if line.strip()]
            status["error"] = "\n".join(lines[-4:])

    def run(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        self.save()
        thread = threading.Thread(target=self.heartbeat, daemon=True)
        thread.start()
        try:
            self.download()
        except Exception as e:
            self.status["state"] = "error"
            self.status["error"] = f"{type(e).__name__}: {e}"
        self.finished.set()
        thread.join()
        self.status["ended"] = time.time()
        self.save()
        return self.status["state"] != "error"


if __name__ == "__main__":
    payload = json.loads(sys.argv[1])
    if not isinstance(payload, dict) or not payload.get("url"):
        sys.exit("No url in payload")
    sys.exit(0 if Job(payload).run() else 1)
