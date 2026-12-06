# clip-qa

One command that runs every pre-post check on a short video and prints PASS or FAIL for each check, with reasons, plus one overall verdict.

It exists because pre-post checks tend to pile up as separate scripts, and a step gets skipped. Here they run in a fixed order from one entry point, and every threshold lives in [`rules.json`](rules.json), not in code. An automated poster, or an AI agent, can call it and get a yes or no it can't talk its way around.

> Not affiliated with any video platform. It catches mechanical problems. It does not judge whether a clip is good or whether you have the rights to post it.

## What it checks

| Check | What fails it |
|---|---|
| `file` | The video file is missing |
| `platform_plan` | Post-to-one-platform-first rule: until a date, other platforms are blocked unless the clip is a cross-post of a primary-platform clip that reached a view threshold |
| `duplicates` | Same clip id, or the same file (SHA-256), already in your posted-clips log for that platform |
| `crop_leak` | A known border color, a solid colored bar, or promo text (if `tesseract` is installed) in the outer edge of sampled frames |
| `face_reaction` | The facecam shows no real movement near the payoff moment, so the "reaction" is audio only (runs only when you give it a payoff time and a facecam box) |
| `captions` | A burned caption word the speech-to-text was not sure of, or a one-word caption that flashes between two others (runs only when you give it caption and ASR files) |

Verdict: `FAIL` if any check fails, `INCOMPLETE` if none failed but one could not run, otherwise `PASS`. Exit codes are 0, 1 and 3.

## Use

```bash
pip install -r requirements.txt     # also needs ffmpeg
python3 clip_qa.py clip.mp4 --id my_clip --platform platform_a --posted-log posted.jsonl
python3 clip_qa.py clip.mp4 --platform platform_b --crosspost-of my_clip --primary-views 2500 --json
python3 clip_qa.py clip.mp4 --payoff 12.4 --facecam 40,60,300,300 --caps caps.json --asr asr.json
```

Posted log: one JSON object per line, for example `{"platform": "platform_a", "clip_id": "my_clip", "sha256": "...", "status": "sent"}`.
Caption lines: `[[start, end, "TEXT"], ...]`. ASR words: `[[start, end, "word", confidence], ...]`.

From Python:

```python
from clip_qa import run_checks, verdict, load_rules
results = run_checks({"id": "my_clip"}, "platform_a", "clip.mp4", rules=load_rules(), posted_log="posted.jsonl")
print(verdict(results))
```

## Tune it

Edit `rules.json`: the platform names and date, the cross-post view threshold, which border colors count as a leak, how thick the edge strip is, the caption confidence floor. A check can be turned off with `"enabled": false`. In a team setup, let people (not agents) approve changes to this file.

## Tests

```bash
python3 tests/test_clip_qa.py
```

Covers a passing clip, a duplicate, a crop leak, and a cross-post blocked or allowed by the platform plan. Tests build tiny synthetic videos and touch nothing else.

## Limits

- The duplicate check is exact (same id or same file). Re-encoded or re-cut copies need a perceptual fingerprint check on top.
- Crop-leak detection looks for the colors and bars you list. Add the borders you have actually seen.
- Built with Grok Bot and used on a small clip pipeline. MIT licensed.
