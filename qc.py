"""Automated media QC for generated devotional videos.

Long and Short files must match rendered scene timings and their own duration/word targets.

1. Render check: each video must match the length of its own scenes in
   public/props.json / props_shorts.json (sum of durationInSeconds = real
   narration length + scene padding, exactly what Remotion renders),
   +/- 10 % (min 3 s). Catches cut-off, padded or frozen renders.
2. Story-length check uses both narration words and final runtime:
     long  : 700–1,200 words and 360–600 seconds (6–10 minutes)
     Short : 70–110 words and 25–60 seconds
3. Final videos must have an audio track; thumbnails need real dimensions.
"""
import json, os, subprocess, sys

LONG_PATH = "out/final_video.mp4"
SHORTS_PATH = "out/final_video_shorts.mp4"


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type,codec_name,width,height,sample_rate",
                        "-of", "json", path], capture_output=True, text=True)
    if r.returncode:
        return {"ok": False, "error": r.stderr.strip()}
    try:
        return {"ok": True, **json.loads(r.stdout)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def expected_seconds(props_path):
    """Sum of scene durations from the props file Remotion rendered from."""
    try:
        with open(props_path, encoding="utf-8") as f:
            scenes = json.load(f).get("scenes", [])
        # Remotion uses max(1 s, duration) per scene (30 frames at 30 fps).
        return sum(max(1.0, float(s.get("durationInSeconds") or 5)) for s in scenes) or None
    except Exception:
        return None


# path -> (props file, label, word fail min, word fail max, word warn min, word warn max)
DURATION_RULES = {
    LONG_PATH: ("public/props.json", "long video", None, None, None, None),
    SHORTS_PATH: ("public/props_shorts.json", "Short", 70, 110, 70, 110),
}
ABSOLUTE_DURATION_SECONDS = {
    SHORTS_PATH: (25, 60),
}


def narration_words(props_path):
    try:
        with open(props_path, encoding="utf-8") as f:
            scenes = json.load(f).get("scenes", [])
        return sum(len(str(s.get("narration_chunk") or "").split()) for s in scenes) or None
    except Exception:
        return None


def _env_float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)


def long_runtime_contract(words=None, replay_path="out/replay_inputs.json"):
    """Derive Long word and runtime limits from the approved episode metadata."""
    meta = {}
    try:
        with open(replay_path, encoding="utf-8") as f:
            replay = json.load(f)
        payload = replay.get("payload", {})
        if isinstance(payload, str):
            payload = json.loads(payload)
        meta = payload.get("_meta", {}) if isinstance(payload, dict) else {}
    except (OSError, ValueError, TypeError):
        meta = {}
    pacing = meta.get("narration_pacing") if isinstance(meta.get("narration_pacing"), dict) else {}
    wpm = _env_float("LONG_DEFAULT_WPM", 130)
    try:
        wpm = float(pacing.get("words_per_minute", wpm))
    except (TypeError, ValueError):
        pass
    min_wpm = _env_float("LONG_MIN_WPM", 110)
    max_wpm = _env_float("LONG_MAX_WPM", 160)
    tolerance = _env_float("LONG_WORD_TOLERANCE", 0.15)
    if not (min_wpm <= wpm <= max_wpm and 0 <= tolerance < 0.5):
        return {"ok": False, "error": "invalid_or_missing_long_voice_policy", "wordsPerMinute": wpm}
    try:
        target = float(meta.get("target_duration_minutes") or 0)
    except (TypeError, ValueError):
        target = 0
    source = "declared"
    if target <= 0 and words:
        target = float(words) / wpm
        source = "inferred_from_narration"
    if target <= 0:
        return {"ok": False, "error": "missing_long_runtime_metadata_and_word_count"}
    min_minutes = _env_float("LONG_MIN_TARGET_MINUTES", 6)
    max_minutes = _env_float("LONG_MAX_TARGET_MINUTES", 10)
    if not (min_minutes <= target <= max_minutes):
        return {"ok": False, "error": f"target_duration_outside_configured_range:{target}:{min_minutes}_{max_minutes}"}
    min_words = int(target * wpm * (1 - tolerance))
    max_words = int(target * wpm * (1 + tolerance) + 0.999999)
    # Runtime must be checked against the actual narration length and the
    # allowed speaking-rate range. Applying the word-count tolerance again
    # to target minutes incorrectly rejects valid faster narration (e.g.
    # 900 words at 156 WPM is valid under a 110–160 WPM voice policy).
    if words:
        # A Long episode must never pass below the product's 6-minute floor,
        # even when target_duration_minutes is missing and inferred from words.
        # Keep the narration-rate ceiling as an additional lower bound and
        # cap the upper end at the documented 10-minute maximum.
        min_seconds = max(min_minutes * 60, float(words) / max_wpm * 60)
        max_seconds = min(max_minutes * 60, float(words) / min_wpm * 60)
        runtime_basis = "actual_narration_words_voice_range_and_absolute_runtime_floor"
    else:
        min_seconds = target * 60 * (1 - tolerance)
        max_seconds = target * 60 * (1 + tolerance)
        runtime_basis = "target_duration_tolerance"
    return {
        "ok": True, "source": source, "targetMinutes": target,
        "wordsPerMinute": wpm, "tolerance": tolerance,
        "minWords": min_words,
        "maxWords": max_words,
        "minSeconds": min_seconds,
        "maxSeconds": max_seconds,
        "runtimeBasis": runtime_basis,
    }


def check_duration(p, path, duration):
    props, label, w_fail_min, w_fail_max, w_warn_min, w_warn_max = DURATION_RULES[path]
    ok = True
    errors = []
    expected = expected_seconds(props)
    p["expectedDuration"] = round(expected, 2) if expected else None
    if expected:
        render_tolerance = max(3.0, expected * 0.10)
        if abs(duration - expected) > render_tolerance:
            ok = False
            errors.append(f"{label} is {duration:.1f}s but its scenes add up to {expected:.1f}s (allowed +/-{render_tolerance:.1f}s) - render/timing problem")
    if duration < 5:
        ok = False
        errors.append(f"{label} is only {duration:.1f}s - empty render")
    words = narration_words(props)
    p["narrationWords"] = words
    if path == LONG_PATH:
        contract = long_runtime_contract(words)
        p["runtimeContract"] = contract
        if not contract.get("ok"):
            ok = False
            errors.append(contract.get("error", "long_runtime_contract_unavailable"))
        elif words is not None:
            if not (contract["minWords"] <= words <= contract["maxWords"]):
                ok = False
                errors.append(f"{label} narration has {words} words, allowed {contract['minWords']}-{contract['maxWords']} from {contract['targetMinutes']} min at {contract['wordsPerMinute']} WPM")
            if not (contract["minSeconds"] <= duration <= contract["maxSeconds"]):
                ok = False
                errors.append(f"{label} runtime is {duration:.1f}s; episode target {contract['targetMinutes']:.2f} min allows {contract['minSeconds']:.1f}-{contract['maxSeconds']:.1f}s")
    else:
        min_seconds, max_seconds = ABSOLUTE_DURATION_SECONDS[path]
        if not (min_seconds <= duration <= max_seconds):
            ok = False
            errors.append(f"{label} runtime is {duration:.1f}s; required {min_seconds}-{max_seconds}s")
        if words is not None and not (w_fail_min <= words <= w_fail_max):
            ok = False
            errors.append(f"{label} narration has {words} words, allowed {w_fail_min}-{w_fail_max} - script length problem")
        elif words is not None and not (w_warn_min <= words <= w_warn_max):
            p["durationWarning"] = f"{label} narration has {words} words, outside {w_warn_min}-{w_warn_max} target ({duration:.0f}s) - not blocking"
            print(f"::warning::{p['durationWarning']}")
    if errors:
        p["durationError"] = "; ".join(errors)
    return ok


def visual_integrity(path, label, streams):
    """Check dimensions, black screens, and persistently near-black frames."""
    errors, warnings = [], []
    video = next((x for x in streams if x.get("codec_type") == "video"), {})
    w, h = int(video.get("width") or 0), int(video.get("height") or 0)
    if not w or not h:
        errors.append("video dimensions missing")
    elif label == "Short" and not (0.54 <= w / h <= 0.59):
        errors.append(f"Short must be approximately 9:16; got {w}x{h}")
    elif label == "long video" and not (1.72 <= w / h <= 1.82):
        errors.append(f"Long must be approximately 16:9; got {w}x{h}")
    command = ["ffmpeg", "-hide_banner", "-nostats", "-i", path,
               "-vf", "blackdetect=d=2.5:pix_th=0.08:pic_th=0.98",
               "-an", "-f", "null", "-"]
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=180)
        if r.returncode:
            warnings.append("black-screen analysis unavailable")
        else:
            import re
            spans = re.findall(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)", r.stderr)
            for start, end, length in spans:
                if float(length) >= 3.0:
                    errors.append(f"extended black-screen interval {start}-{end}s ({length}s)")
    except (subprocess.TimeoutExpired, OSError) as exc:
        warnings.append(f"black-screen analysis unavailable: {exc}")

    # blackdetect only catches near-pure black. Sample one small frame per
    # second and inspect mean luma so dark placeholder backgrounds with
    # subtitles are also caught. Three consecutive low-luma samples are a
    # hard failure; isolated dark transitions remain allowed.
    dark_command = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", path,
        "-vf", "fps=1,scale=160:90,format=gray,signalstats,metadata=print",
        "-an", "-f", "null", "-",
    ]
    try:
        dark = subprocess.run(
            dark_command, capture_output=True, text=True, timeout=180
        )
        if dark.returncode == 0:
            import re
            values = [float(x) for x in re.findall(
                r"lavfi\.signalstats\.YAVG=([0-9]+(?:\.[0-9]+)?)",
                dark.stderr,
            )]
            if not values:
                warnings.append("dark-frame analysis returned no luma samples")
            run = 0
            start_index = 0
            for index, value in enumerate(values):
                if value <= 24.0:
                    if run == 0:
                        start_index = index
                    run += 1
                    if run == 3:
                        errors.append(
                            f"persistently dark frames from approximately "
                            f"{start_index}s (mean luma <= 24 for 3+ seconds)"
                        )
                        break
                else:
                    run = 0
        elif not any("dark-frame analysis unavailable" in x for x in warnings):
            warnings.append("dark-frame analysis unavailable")
    except (subprocess.TimeoutExpired, OSError) as exc:
        warnings.append(f"dark-frame analysis unavailable: {exc}")
    return errors, warnings


def check(path, kind):
    if not os.path.exists(path):
        return {"path": path, "ok": False, "error": "missing"}
    p = probe(path)
    p["path"] = path
    streams = p.get("streams", [])
    duration = float(p.get("format", {}).get("duration", 0) or 0)
    p["duration"] = duration
    has_kind = any(s.get("codec_type") == kind for s in streams)

    # Still images (thumbnails) have no media duration in ffprobe; require
    # real dimensions instead. Audio/video must have a positive duration.
    if kind == "image":
        has_dimensions = any(
            s.get("codec_type") == "video"
            and int(s.get("width", 0) or 0) > 0
            and int(s.get("height", 0) or 0) > 0
            for s in streams
        )
        p["ok"] = p["ok"] and has_dimensions
        return p

    p["ok"] = p["ok"] and duration > 0 and has_kind
    if kind == "video" and path in DURATION_RULES:
        # A final video must also carry an audio track (narration).
        if not any(s.get("codec_type") == "audio" for s in streams):
            p["ok"] = False
            p["error"] = "no audio track"
        p["ok"] = check_duration(p, path, duration) and p["ok"]
        label = DURATION_RULES[path][1]
        integrity_errors, integrity_warnings = visual_integrity(path, label, streams)
        p["visualIntegrityErrors"] = integrity_errors
        p["visualIntegrityWarnings"] = integrity_warnings
        if integrity_errors:
            p["ok"] = False
            p["error"] = "; ".join(filter(None, [p.get("error"), *integrity_errors]))
        for warning in integrity_warnings:
            print(f"::warning::{warning}")
    return p


def main():
    targets = [(LONG_PATH, "video"), (SHORTS_PATH, "video"),
               ("out/thumbnail.jpg", "image"), ("out/thumbnail_shorts_final.jpg", "image")]
    results = [check(path, kind) for path, kind in targets]
    audio_files = []
    if os.path.isdir("public/audio"):
        for root, _, files in os.walk("public/audio"):
            audio_files.extend(os.path.join(root, n) for n in files if n.lower().endswith(".mp3"))
    results += [check(x, "audio") for x in audio_files[:500]]
    failed = [r for r in results if not r["ok"]]
    report = {"ok": not failed, "checked": len(results), "failed": failed, "results": results}
    os.makedirs("out", exist_ok=True)
    with open("out/qc_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()