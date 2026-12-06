#!/usr/bin/env python3
"""Connects one dashboard to the downloads. Run by websocketd.

stdout: {"jobs": [...]} whenever something changed, and at least every 5 seconds
        {"message": "..."} if a command failed
stdin:  {"cmd": "stop" | "retry", "id": "..."} or {"cmd": "clear"}
"""
import glob
import json
import os
import sys
import threading
import time
import urllib.request

STATE_DIR = os.environ.get("STATE_DIR") or "/var/lib/ffmpeg-webhook"
WEBHOOK = f"http://127.0.0.1:{os.environ.get('WEBHOOK_PORT') or 9000}/hooks/download-stream"
DEAD_AFTER = 15  # running jobs update their file every second

print_lock = threading.Lock()


def send(message):
    with print_lock:
        print(json.dumps(message), flush=True)


def load_jobs():
    jobs = []
    for path in sorted(glob.glob(os.path.join(STATE_DIR, "*.json")), reverse=True):
        try:
            with open(path, encoding="utf-8") as f:
                job = json.load(f)
            updated = os.path.getmtime(path)
        except (OSError, ValueError):
            continue  # just deleted
        if job["state"] == "running" and time.time() - updated > DEAD_AFTER:
            job.update(state="error", ended=updated,
                       error="Interrupted. Was the server or the webhook service restarted?")
        jobs.append(job)
    return jobs


def forget(job):
    """Remove a job from the list. Downloaded files are not touched."""
    for ext in (".json", ".log", ".stop", ".tmp"):
        try:
            os.remove(os.path.join(STATE_DIR, job["id"] + ext))
        except FileNotFoundError:
            pass


def handle(command):
    jobs = load_jobs()
    if command["cmd"] == "clear":
        for job in jobs:
            if job["state"] != "running":
                forget(job)
        return

    job = next((j for j in jobs if j["id"] == command["id"]), None)
    if job is None:
        return
    if command["cmd"] == "stop" and job["state"] == "running":
        open(os.path.join(STATE_DIR, job["id"] + ".stop"), "w").close()
    elif command["cmd"] == "retry" and job["state"] in ("error", "stopped"):
        request = urllib.request.Request(
            WEBHOOK, json.dumps(job["request"]).encode(), {"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=5).close()
        forget(job)


def read_commands():
    for line in sys.stdin:
        try:
            handle(json.loads(line))
        except Exception as e:
            send({"message": f"That didn't work: {e}"})
    os._exit(0)  # dashboard closed


threading.Thread(target=read_commands, daemon=True).start()
last, last_sent = None, 0
while True:
    jobs = load_jobs()
    for job in jobs:
        del job["request"]
    if jobs != last or time.time() - last_sent > 5:
        try:
            send({"jobs": jobs, "now": time.time()})
        except OSError:
            os._exit(0)
        last, last_sent = jobs, time.time()
    time.sleep(0.5)
