"""The checks. Each returns a result dict: {check, status (PASS|FAIL|SKIP|ERROR), reasons, notes}.

All thresholds come from rules.json. Checks never edit anything.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, datetime
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "rules.json"


def load_rules(path=None):
    return json.loads(Path(path or RULES_PATH).read_text())


def res(check, status, reasons=None, notes=None):
    return {"check": check, "status": status, "reasons": list(reasons or []), "notes": list(notes or [])}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---- file -------------------------------------------------------------------------------------
def check_file(local):
    if local and os.path.isfile(local):
        return res("file", "PASS", notes=[f"found {os.path.basename(local)}"])
    return res("file", "FAIL", [f"video file missing ({local})"])


# ---- platform plan ----------------------------------------------------------------------------
def check_platform_plan(rules, clip, platform, when=None):
    plan = rules.get("platform_plan") or {}
    if not plan.get("enabled"):
        return res("platform_plan", "SKIP", notes=["platform_plan disabled in rules.json"])
    until = plan.get("until")
    day = (when or datetime.now()).date().isoformat()
    if until and day > until:
        return res("platform_plan", "PASS", notes=[f"plan expired {until}"])
    if platform == plan.get("primary"):
        return res("platform_plan", "PASS")
    need = float(plan.get("crosspost_min_views", 0))
    views = clip.get("primary_views")
    origin = clip.get("crosspost_of")
    if isinstance(views, (int, float)) and views >= need and origin:
        return res("platform_plan", "PASS", notes=[f"cross-post of {origin} ({int(views)} views)"])
    return res("platform_plan", "FAIL", [
        f"{plan.get('primary')} comes first until {until}: do not post to {platform} unless this is a cross-post "
        f"of a {plan.get('primary')} clip with {int(need)}+ views (set crosspost_of and primary_views)"])


# ---- duplicates -------------------------------------------------------------------------------
def load_posted_log(path):
    rows = []
    if path and os.path.isfile(path):
        for line in open(path):
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return rows


def check_duplicates(rules, clip, platform, local, rows):
    cfg = rules.get("duplicates") or {}
    if not cfg.get("enabled"):
        return res("duplicates", "SKIP", notes=["duplicates disabled in rules.json"])
    ignore = set(cfg.get("ignore_statuses", []))
    digest = sha256(local) if local and os.path.isfile(local) else None
    reasons = []
    for r in rows:
        if r.get("platform") != platform or r.get("status") in ignore:
            continue
        if r.get("clip_id") == clip.get("id"):
            reasons.append(f"clip id already in the posted log on {platform} (status {r.get('status')})")
        elif digest and r.get("sha256") == digest:
            reasons.append(f"same file already posted on {platform} as {r.get('clip_id')} (status {r.get('status')})")
    return res("duplicates", "FAIL" if reasons else "PASS", reasons)


# ---- crop leak --------------------------------------------------------------------------------
def _frames(video, fps):
    d = tempfile.mkdtemp(prefix="clipqa_")
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vf", f"fps={fps}", os.path.join(d, "f_%04d.png")],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        shutil.rmtree(d, ignore_errors=True)
        raise RuntimeError(r.stderr.strip() or "ffmpeg failed")
    return d, sorted(Path(d).glob("*.png"))


def _near(px, rgb, tol):
    return all(abs(a - b) <= tol for a, b in zip(px, rgb))


def check_crop_leak(rules, local):
    cfg = rules.get("crop_leak") or {}
    if not cfg.get("enabled"):
        return res("crop_leak", "SKIP", notes=["crop_leak disabled in rules.json"])
    try:
        from PIL import Image
    except ImportError:
        return res("crop_leak", "ERROR", ["Pillow is not installed"])
    edge, fps = int(cfg["edge_px"]), cfg["sample_fps"]
    slice_px = int(cfg["bar_slice_px"])
    reasons, notes = [], []
    tmp = None
    try:
        tmp, frames = _frames(local, fps)
        if not frames:
            return res("crop_leak", "ERROR", ["no frames extracted"])
        seen = set()
        for i, fp in enumerate(frames):
            im = Image.open(fp).convert("RGB")
            w, h = im.size
            e = min(edge, w // 2, h // 2)
            strips = {"left": im.crop((0, 0, e, h)), "right": im.crop((w - e, 0, w, h)),
                      "top": im.crop((0, 0, w, e)), "bottom": im.crop((0, h - e, w, h))}
            outer = {"left": (0, 0, min(slice_px, e), h), "right": (e - min(slice_px, e), 0, e, h),
                     "top": (0, 0, w, min(slice_px, e)), "bottom": (0, e - min(slice_px, e), w, e)}
            t = i / fps
            for side, strip in strips.items():
                pix = list(strip.getdata())
                for bc in cfg["border_colors"]:
                    frac = sum(1 for p in pix if _near(p, bc["rgb"], bc["tolerance"])) / len(pix)
                    key = (side, bc["name"])
                    if frac >= cfg["border_fraction_fail"] and key not in seen:
                        seen.add(key)
                        reasons.append(f"{bc['name']} on the {side} edge at ~{t:.1f}s ({frac:.0%} of the outer {edge}px)")
                box = outer[side]
                if side in ("left", "right"):
                    sl = strip.crop((box[0], 0, box[2], strip.size[1]))
                else:
                    sl = strip.crop((0, box[1], strip.size[0], box[3]))
                sp = list(sl.getdata())
                if len(sp) >= 10:
                    means = [sum(c[k] for c in sp) / len(sp) for k in range(3)]
                    std = (sum((c[k] - means[k]) ** 2 for c in sp for k in range(3)) / (3 * len(sp))) ** 0.5
                    colored = max(means) >= 40 and (max(means) - min(means)) >= 25
                    solid = sum(1 for c in sp if _near(c, means, 40)) / len(sp)
                    if colored and std <= cfg["solid_bar_std_max"] and solid >= cfg["solid_bar_fraction_fail"] \
                            and (side, "bar") not in seen:
                        seen.add((side, "bar"))
                        reasons.append(f"solid colored bar on the {side} edge at ~{t:.1f}s")
        if shutil.which("tesseract"):
            terms = [t.upper() for t in cfg.get("promo_ocr_terms", [])]
            for fp in frames[:: max(1, int(fps))]:
                im = Image.open(fp).convert("RGB")
                w, h = im.size
                e = min(edge, w // 2, h // 2)
                for crop in ((0, 0, e, h), (w - e, 0, w, h), (0, 0, w, e), (0, h - e, w, h)):
                    p = os.path.join(os.path.dirname(fp), "ocr.png")
                    im.crop(crop).save(p)
                    out = subprocess.run(["tesseract", p, "stdout", "-l", "eng"], capture_output=True, text=True, timeout=30).stdout.upper()
                    for term in terms:
                        if term in out and ("promo", term) not in seen:
                            seen.add(("promo", term))
                            reasons.append(f"promo text {term!r} on an edge")
        else:
            notes.append("OCR skipped (tesseract not installed); color and bar checks still ran")
    except Exception as ex:
        return res("crop_leak", "ERROR", [f"{type(ex).__name__}: {ex}"], notes)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return res("crop_leak", "FAIL" if reasons else "PASS", reasons, notes)


# ---- face reaction ----------------------------------------------------------------------------
def check_face_reaction(rules, local, payoff, facecam, last_beat=None):
    cfg = rules.get("face_reaction") or {}
    if not cfg.get("enabled"):
        return res("face_reaction", "SKIP", notes=["face_reaction disabled in rules.json"])
    if payoff is None or not facecam:
        return res("face_reaction", "SKIP", notes=["pass a payoff timestamp and a facecam box x,y,w,h to run this"])
    try:
        import numpy as np
        x, y, w, h = [int(float(v)) for v in str(facecam).split(",")]
        fps = float(cfg["fps"])
        with tempfile.TemporaryDirectory(prefix="clipqa_face_") as td:
            raw = os.path.join(td, "r.raw")
            r = subprocess.run(["ffmpeg", "-v", "error", "-i", local, "-vf", f"fps={fps},crop={w}:{h}:{x}:{y},format=gray",
                                "-f", "rawvideo", "-pix_fmt", "gray", raw], capture_output=True, text=True, timeout=180)
            if r.returncode != 0:
                return res("face_reaction", "ERROR", [r.stderr.strip() or "ffmpeg crop failed"])
            data = np.fromfile(raw, dtype=np.uint8)
        n = (len(data) // (w * h)) * (w * h)
        frames = data[:n].reshape(-1, h, w).astype(np.int16)
        if len(frames) < 2:
            return res("face_reaction", "ERROR", ["not enough frames in the facecam region"])
        motion = np.abs(frames[1:] - frames[:-1]).reshape(len(frames) - 1, -1).mean(axis=1)
        times = np.arange(1, len(motion) + 1) / fps
        med = float(np.median(motion))
        need = cfg["motion_multiplier"] * max(med, cfg["noise_floor"])
        reasons = []
        for label, t in [("payoff", payoff)] + ([("last beat", last_beat)] if last_beat is not None else []):
            mask = (times >= t - cfg["payoff_pad_s"]) & (times <= t + cfg["payoff_pad_s"])
            if not mask.any():
                reasons.append(f"{label} at {t:.2f}s: no frames in the window")
            elif float(motion[mask].max()) < need:
                reasons.append(f"{label} at {t:.2f}s: facecam motion {motion[mask].max():.2f} is under "
                               f"{cfg['motion_multiplier']:g}x the clip median (need {need:.2f}); audio alone is not a reaction")
        return res("face_reaction", "FAIL" if reasons else "PASS", reasons)
    except Exception as ex:
        return res("face_reaction", "ERROR", [f"{type(ex).__name__}: {ex}"])


# ---- captions ---------------------------------------------------------------------------------
def _norm(s):
    return re.sub(r"[^a-z0-9']+", "", (s or "").lower())


def check_captions(rules, caps_path, asr_path):
    cfg = rules.get("captions") or {}
    if not cfg.get("enabled"):
        return res("captions", "SKIP", notes=["captions disabled in rules.json"])
    if not caps_path or not asr_path:
        return res("captions", "SKIP", notes=["pass caption lines and ASR words to run this"])
    try:
        caps = [(float(a), float(b), str(t)) for a, b, t in json.loads(Path(caps_path).read_text())]
        asr = [(float(a), float(b), str(w), None if c is None else float(c)) for a, b, w, c in json.loads(Path(asr_path).read_text())]
    except Exception as ex:
        return res("captions", "ERROR", [f"{type(ex).__name__}: {ex}"])
    reasons = []
    for a0, a1, word, conf in asr:
        if conf is None or conf >= cfg["min_word_confidence"]:
            continue
        for c0, c1, text in caps:
            if min(a1, c1) - max(a0, c0) > 0 and _norm(word) in _norm(text):
                reasons.append(f"low-confidence word {word.strip()!r} ({conf:.2f}) at {a0:.1f}-{a1:.1f}s in caption {text!r}")
                break
    for i, (c0, c1, text) in enumerate(caps):
        if 0 < i < len(caps) - 1 and (c1 - c0) < cfg["orphan_max_s"] and len(re.findall(r"[A-Za-z0-9']+", text)) == 1:
            reasons.append(f"orphan single-word caption {text!r} ({c1 - c0:.2f}s) between {caps[i-1][2]!r} and {caps[i+1][2]!r}")
    return res("captions", "FAIL" if reasons else "PASS", reasons)


# ---- runner -----------------------------------------------------------------------------------
def run_checks(clip, platform, local, rules=None, posted_log=None, when=None, payoff=None, facecam=None,
               last_beat=None, caps=None, asr=None):
    """clip: dict with at least 'id' (and optional crosspost_of, primary_views). Returns results in a fixed order."""
    rules = rules or load_rules()
    rows = load_posted_log(posted_log) if isinstance(posted_log, (str, os.PathLike)) else (posted_log or [])
    ok_file = bool(local) and os.path.isfile(local)
    skip = lambda name: res(name, "SKIP", notes=["no video file"])  # noqa: E731
    return [
        check_file(local),
        check_platform_plan(rules, clip, platform, when),
        check_duplicates(rules, clip, platform, local, rows),
        check_crop_leak(rules, local) if ok_file else skip("crop_leak"),
        check_face_reaction(rules, local, payoff, facecam, last_beat) if ok_file else skip("face_reaction"),
        check_captions(rules, caps, asr),
    ]


def verdict(results):
    if any(r["status"] == "FAIL" for r in results):
        return "FAIL"
    if any(r["status"] == "ERROR" for r in results):
        return "INCOMPLETE"
    return "PASS"
