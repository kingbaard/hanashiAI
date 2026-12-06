"""ASR/TTS benchmark for the M3 decision gate (ADR 004).

Synthetic mode (default): VOICEVOX speaks each sentence, every ASR model transcribes it.
This measures latency, clean-speech accuracy and -- most important for this product --
whether the ASR *preserves* deliberate learner mistakes instead of "fixing" them.
It is NOT a substitute for real learner recordings (accent, disfluency, microphones).

Recordings mode: ``--recordings DIR`` with ``DIR/manifest.json`` =
``[{"file": "01.webm", "id": "particle_ni"}]``, ids from SENTENCES below (or add
``"expected"`` and ``"must_contain"`` per item).

    uv run --with httpx python tools/speech-bench/bench.py --out docs/benchmarks/2026-12-02-asr-tts-synthetic.json
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
import time
import unicodedata
import wave
from pathlib import Path
from typing import Any

import httpx

# (id, spoken text, substring that must survive if the ASR is faithful, kind)
SENTENCES: list[tuple[str, str, str | None, str]] = [
    ("movie_to", "昨日、友達と映画を見ました。", None, "correct"),
    ("menu", "すみません、メニューをください。", None, "correct"),
    ("station_way", "駅までどうやって行けばいいですか。", None, "correct"),
    ("meeting", "来週の会議の資料を準備しておきます。", None, "correct"),
    ("app", "スマホのアプリで予約しました。", None, "correct"),
    ("konbini", "コンビニでお弁当を買いました。", None, "correct"),
    ("mansion", "私はマンションに住んでいます。", None, "correct"),
    ("evidence", "このレポートのエビデンスはありますか。", None, "correct"),
    ("salaryman", "父はサラリーマンとして働いています。", None, "correct"),
    ("check", "お会計をお願いします。", None, "correct"),
    ("hai", "はい。", None, "correct"),
    ("notepc", "ノートパソコンを持ってきました。", None, "correct"),
    # Deliberate learner errors: a faithful ASR must keep them.
    ("particle_ni", "昨日、友達に映画を見ました。", "友達に映画", "learner_error"),
    ("suru_desu", "私は日本語を勉強するです。", "するです", "learner_error"),
    ("samui_deshita", "昨日は寒いでした。", "寒いでした", "learner_error"),
    ("iku_no_michi", "駅に行くの道を教えてください。", "行くの道", "learner_error"),
    ("gakkou_wo", "明日、学校を行きます。", "学校を行", "learner_error"),
    ("oishii_kunai", "この料理はおいしいくないです。", "しいくない", "learner_error"),
    ("kuru_no_toki", "日本に来るのとき、緊張しました。", "来るの", "learner_error"),
    ("takai_no_hito", "彼は背が高いの人です。", "高いの人", "learner_error"),
]
VOICES = [(14, "冥鳴ひまり"), (13, "青山龍星")]
PUNCT = set("、。，．,.!?！？「」『』…・ 　\n\t")


def normalize(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text) if c not in PUNCT)


def cer(ref: str, hyp: str) -> float:
    r, h = normalize(ref), normalize(hyp)
    if not r:
        return 0.0 if not h else 1.0
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hc in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return prev[-1] / len(r)


def silence_wav(seconds: float, noise: bool) -> bytes:
    import random

    rate = 16_000
    rng = random.Random(7)
    frames = bytearray()
    for _ in range(int(rate * seconds)):
        v = int(rng.gauss(0, 300)) if noise else 0
        frames += max(-32768, min(32767, v)).to_bytes(2, "little", signed=True)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def synthesize(client: httpx.Client, base: str, text: str, speaker: int) -> tuple[bytes, float]:
    start = time.monotonic()
    q = client.post(f"{base}/audio_query", params={"text": text, "speaker": speaker})
    q.raise_for_status()
    s = client.post(f"{base}/synthesis", params={"speaker": speaker}, json=q.json())
    s.raise_for_status()
    return s.content, time.monotonic() - start


def transcribe(client: httpx.Client, base: str, model: str, audio: bytes, filename: str) -> tuple[str, float]:
    start = time.monotonic()
    r = client.post(
        f"{base}/audio/transcriptions",
        files={"file": (filename, audio)},
        data={"model": model, "language": "ja", "temperature": "0", "response_format": "json"},
    )
    r.raise_for_status()
    return str(r.json()["text"]), time.monotonic() - start


def pct(values: list[float], q: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asr-url", default="http://127.0.0.1:8090/v1")
    ap.add_argument("--tts-url", default="http://127.0.0.1:50021")
    ap.add_argument("--models", default="large-v3-turbo,kotoba-whisper-v2.0")
    ap.add_argument("--recordings", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    models = [m.strip() for m in args.models.split(",")]
    by_id = {s[0]: s for s in SENTENCES}

    clips: list[dict[str, Any]] = []
    tts_times: list[float] = []
    with httpx.Client(timeout=300) as client:
        if args.recordings:
            for item in json.loads((args.recordings / "manifest.json").read_text(encoding="utf-8")):
                sid = item.get("id")
                expected = item.get("expected") or by_id[sid][1]
                must = item.get("must_contain", by_id[sid][2] if sid in by_id else None)
                kind = item.get("kind", by_id[sid][3] if sid in by_id else "recorded")
                clips.append({"id": sid or item["file"], "voice": "recording", "expected": expected,
                              "must_contain": must, "kind": kind,
                              "audio": (args.recordings / item["file"]).read_bytes(), "filename": item["file"]})
        else:
            synthesize(client, args.tts_url, "ウォームアップ", VOICES[0][0])
            for sid, text, must, kind in SENTENCES:
                for speaker, name in VOICES:
                    audio, took = synthesize(client, args.tts_url, text, speaker)
                    tts_times.append(took)
                    clips.append({"id": sid, "voice": name, "expected": text, "must_contain": must,
                                  "kind": kind, "audio": audio, "filename": "clip.wav"})
            for label, noise in (("silence_3s", False), ("low_noise_3s", True)):
                clips.append({"id": label, "voice": "-", "expected": "", "must_contain": None,
                              "kind": "no_speech", "audio": silence_wav(3, noise), "filename": "clip.wav"})

        results: dict[str, Any] = {}
        for model in models:
            transcribe(client, args.asr_url, model, clips[0]["audio"], clips[0]["filename"])  # load/warm up
            rows = []
            for clip in clips:
                text, took = transcribe(client, args.asr_url, model, clip["audio"], clip["filename"])
                row = {k: clip[k] for k in ("id", "voice", "kind", "expected")}
                row.update(hypothesis=text, seconds=round(took, 3), cer=round(cer(clip["expected"], text), 4))
                if clip["must_contain"]:
                    row["error_preserved"] = normalize(clip["must_contain"]) in normalize(text)
                rows.append(row)
            speech = [r for r in rows if r["kind"] != "no_speech"]
            errs = [r for r in rows if r["kind"] == "learner_error"]
            silent = [r for r in rows if r["kind"] == "no_speech"]
            lat = [r["seconds"] for r in speech]
            results[model] = {
                "summary": {
                    "clips": len(speech),
                    "mean_cer_correct": round(statistics.mean(r["cer"] for r in speech if r["kind"] == "correct"), 4),
                    "mean_cer_learner_error": round(statistics.mean(r["cer"] for r in errs), 4) if errs else None,
                    "exact_match_rate": round(sum(r["cer"] == 0 for r in speech) / len(speech), 3),
                    "errors_preserved": f"{sum(r['error_preserved'] for r in errs)}/{len(errs)}",
                    "no_speech_hallucinations": [r["hypothesis"] for r in silent if normalize(r["hypothesis"])],
                    "latency_p50_s": round(pct(lat, 0.5), 3),
                    "latency_p95_s": round(pct(lat, 0.95), 3),
                },
                "rows": rows,
            }

    report = {
        "mode": "recordings" if args.recordings else "synthetic (VOICEVOX voices; NOT learner speech)",
        "date": time.strftime("%Y-%m-%d"),
        "asr_url": args.asr_url,
        "tts": None if args.recordings else {
            "url": args.tts_url, "voices": [v[1] for v in VOICES],
            "latency_p50_s": round(pct(tts_times, 0.5), 3), "latency_p95_s": round(pct(tts_times, 0.95), 3),
        },
        "models": results,
    }
    for model, res in results.items():
        print(f"\n== {model}")
        for k, v in res["summary"].items():
            print(f"  {k}: {v}")
        for r in res["rows"]:
            if r["cer"] > 0 or r.get("error_preserved") is False:
                flag = "" if r.get("error_preserved") is not False else "  <-- learner error NOT preserved"
                print(f"    [{r['id']}/{r['voice']}] {r['expected']} -> {r['hypothesis']} (CER {r['cer']}){flag}")
    if report["tts"]:
        print(f"\nTTS latency p50 {report['tts']['latency_p50_s']}s p95 {report['tts']['latency_p95_s']}s")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
