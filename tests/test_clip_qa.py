#!/usr/bin/env python3
"""python3 tests/test_clip_qa.py  (needs ffmpeg, Pillow, numpy). Makes tiny synthetic videos; touches nothing else."""
import hashlib, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clip_qa import load_rules, run_checks, verdict  # noqa: E402

RULES = load_rules()
WHEN = datetime(2026, 12, 8, 18, 0)
FAILS, PASSES = [], 0


def ok(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
        print("  PASS", name)
    else:
        FAILS.append(name)
        print("  FAIL", name, detail)


def video(path, border=False):
    vf = "drawbox=c=0xc03030:x=200:y=400:w=140:h=140:t=fill"
    if border:
        vf += ",drawbox=x=0:y=0:w=iw:h=ih:c=0x1ec8d8:t=24"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x707070:s=540x960:d=2:r=10",
                    "-vf", vf, "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def run(clip, platform, local, rows=()):
    return {r["check"]: r for r in run_checks(clip, platform, local, rules=RULES, posted_log=list(rows), when=WHEN)}


with tempfile.TemporaryDirectory() as td:
    good, leak = video(Path(td) / "good.mp4"), video(Path(td) / "leak.mp4", True)
    print("passing clip")
    r = run({"id": "c1"}, "platform_a", good)
    ok("all clip checks pass", all(r[k]["status"] == "PASS" for k in ("file", "platform_plan", "duplicates", "crop_leak")))
    ok("verdict PASS", verdict(list(r.values())) == "PASS")
    print("duplicate")
    digest = hashlib.sha256(Path(good).read_bytes()).hexdigest()
    r = run({"id": "c2"}, "platform_a", good, [{"platform": "platform_a", "clip_id": "old", "sha256": digest, "status": "sent"}])
    ok("same file flagged", r["duplicates"]["status"] == "FAIL")
    r = run({"id": "c1"}, "platform_a", good, [{"platform": "platform_a", "clip_id": "c1", "sha256": "x", "status": "sent"}])
    ok("same id flagged", r["duplicates"]["status"] == "FAIL")
    r = run({"id": "c1"}, "platform_a", good, [{"platform": "platform_a", "clip_id": "c1", "sha256": digest, "status": "failed"}])
    ok("failed posts are ignored", r["duplicates"]["status"] == "PASS")
    print("crop leak")
    r = run({"id": "c3"}, "platform_a", leak)
    ok("border flagged", r["crop_leak"]["status"] == "FAIL" and r["crop_leak"]["reasons"])
    ok("verdict FAIL", verdict(list(r.values())) == "FAIL")
    print("platform plan")
    r = run({"id": "c4"}, "platform_b", good)
    ok("other platform blocked without a qualifying cross-post", r["platform_plan"]["status"] == "FAIL")
    r = run({"id": "c4", "crosspost_of": "c1", "primary_views": 400}, "platform_b", good)
    ok("400 views is not enough", r["platform_plan"]["status"] == "FAIL")
    r = run({"id": "c4", "crosspost_of": "c1", "primary_views": 2500}, "platform_b", good)
    ok("800+ cross-post allowed", r["platform_plan"]["status"] == "PASS")
    r = {x["check"]: x for x in run_checks({"id": "c4"}, "platform_b", good, rules=RULES, posted_log=[], when=datetime(2027, 1, 5))}
    ok("plan expires after its date", r["platform_plan"]["status"] == "PASS")

print(f"\n{PASSES} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
