#!/usr/bin/env python3
"""Exercise real conversion and competing Git pushes using local repositories only."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

SCRIPTS = Path(__file__).resolve().parent
ENV = dict(os.environ, GIT_ALLOW_PROTOCOL="file", RETRY_FAILED="false")


def run(path, *args):
    result = subprocess.run(args, cwd=path, env=ENV, text=True, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f"{args} failed\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def submit(root, name, video):
    filename = f"pending/{name}.mp4"
    (root / filename).write_bytes(video)
    meta = dict(kind="动态", status="pending", conversionStatus="processing",
                motionSource="uploaded-video", sourceFormat="livephoto-video",
                filename=filename, sourceFilename=filename)
    (root / f"pending/{name}.json").write_text(json.dumps(meta), encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    writer, remote, runner = root / "writer", root / "queue.git", root / "runner"
    run(root, "git", "init", "-q", "-b", "main", str(writer))
    run(writer, "git", "config", "user.name", "Test reviewer")
    run(writer, "git", "config", "user.email", "test@example.invalid")
    (writer / "scripts").mkdir()
    shutil.copy(SCRIPTS / "convert_motion_photos.py", writer / "scripts")
    (writer / "pending").mkdir()
    run(root, "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=96x96:rate=12:duration=0.5", "-c:v", "mpeg4", "sample.mp4")
    video = (root / "sample.mp4").read_bytes()
    submit(writer, "first", video)
    run(writer, "git", "add", ".")
    run(writer, "git", "commit", "-qm", "Submit first video")
    run(root, "git", "clone", "--bare", str(writer), str(remote))
    run(root, "git", "clone", str(remote), str(runner))
    stale = run(runner, "git", "rev-parse", "HEAD")

    # The reviewer will withdraw the first video and add a new one exactly
    # between the runner's local conversion commit and its first push.
    first = writer / "pending/first.json"
    withdrawn = {**json.loads(first.read_text()), "status": "withdrawn", "notes": "保留审核意见"}
    first.write_text(json.dumps(withdrawn))
    submit(writer, "second", video)
    run(writer, "git", "add", "pending")
    run(writer, "git", "commit", "-qm", "Withdraw first, submit second")
    review = run(writer, "git", "rev-parse", "HEAD")
    hook = runner / ".git/hooks/pre-push"
    hook.write_text("#!/bin/sh\nset -eu\nunset $(git rev-parse --local-env-vars)\n"
                    f"git -C {shlex.quote(str(writer))} push -q {shlex.quote(str(remote))} HEAD:main\n"
                    'rm "$0"\n')
    hook.chmod(0o755)
    publish = ("bash", str(SCRIPTS / "publish_motion_photos.sh"))
    log = run(runner, *publish)
    assert "Queue changed" in log and "Converted second.json" in log, log
    assert run(remote, "git", "rev-parse", "main^") == review
    assert json.loads(run(remote, "git", "show", "main:pending/first.json")) == withdrawn
    assert "pending/first.gif" not in run(remote, "git", "ls-tree", "-r", "--name-only", "main")
    ready = json.loads(run(remote, "git", "show", "main:pending/second.json"))
    assert ready["conversionStatus"] == "ready" and ready["filename"] == "pending/second.gif"
    assert int(run(remote, "git", "cat-file", "-s", "main:pending/second.gif")) == ready["bytes"]

    # A queued run still has its original event checkout. It must see the
    # finished conversion on main, skip it, and leave the commit unchanged.
    published = run(remote, "git", "rev-parse", "main")
    assert run(runner, "git", "rev-parse", "HEAD") == stale
    assert "Live Photo conversion attempts: 0" in run(runner, *publish)
    assert run(remote, "git", "rev-parse", "main") == published
    assert run(runner, "git", "status", "--porcelain") == ""
    assert run(runner, "git", "worktree", "list", "--porcelain").count("worktree ") == 1

print("QUEUE_PUBLISH_OK: concurrent review preserved, new upload converted, stale run skipped")
