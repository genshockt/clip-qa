#!/usr/bin/env python3
"""Run every check on one clip.

  python3 clip_qa.py VIDEO [--id CLIP_ID] [--platform NAME] [--posted-log FILE.jsonl] [--json]
                     [--crosspost-of ID --primary-views N]
                     [--payoff S --facecam x,y,w,h [--last-beat S]] [--caps CAPS.json --asr ASR.json]

Exit 0 PASS, 1 FAIL, 3 INCOMPLETE (a check could not run).
"""
import argparse
import json
import sys
from pathlib import Path

from clip_qa import load_rules, run_checks, verdict


def main(argv=None):
    ap = argparse.ArgumentParser(description="clip-qa")
    ap.add_argument("video")
    ap.add_argument("--id")
    ap.add_argument("--platform", default="platform_a")
    ap.add_argument("--rules")
    ap.add_argument("--posted-log")
    ap.add_argument("--crosspost-of")
    ap.add_argument("--primary-views", type=float)
    ap.add_argument("--payoff", type=float)
    ap.add_argument("--facecam")
    ap.add_argument("--last-beat", type=float)
    ap.add_argument("--caps")
    ap.add_argument("--asr")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    clip = {"id": a.id or Path(a.video).stem, "crosspost_of": a.crosspost_of, "primary_views": a.primary_views}
    results = run_checks(clip, a.platform, a.video, rules=load_rules(a.rules), posted_log=a.posted_log, payoff=a.payoff,
                         facecam=a.facecam, last_beat=a.last_beat, caps=a.caps, asr=a.asr)
    v = verdict(results)
    if a.json:
        print(json.dumps({"clip": clip["id"], "platform": a.platform, "verdict": v, "checks": results}, indent=1))
    else:
        print(f"CLIP QA: {clip['id']} [{a.platform}]")
        for r in results:
            print(f"  {r['status']:<5} {r['check']}")
            for x in r["reasons"]:
                print(f"          - {x}")
            for x in r["notes"]:
                print(f"          . {x}")
        print(f"VERDICT: {v}")
    return {"PASS": 0, "FAIL": 1}.get(v, 3)


if __name__ == "__main__":
    sys.exit(main())
