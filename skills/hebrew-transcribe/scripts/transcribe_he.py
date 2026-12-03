"""
Local Hebrew transcription with word-level timestamps.

Writes a word list in the format HyperFrames captions use:
    [{"id": "w0", "text": "שלום", "start": 0.0, "end": 0.42}, ...]

Runs fully on this machine (faster-whisper + the ivrit-ai Hebrew model).
No audio leaves the computer. Works on Python 3.9+.

Usage:
    python transcribe_he.py INPUT [--out transcript.json] [--srt] [--model MODEL]
                                  [--device auto|cpu|cuda] [--max-line-chars 42]
"""

import argparse
import json
import os
import sys
import time

DEFAULT_MODEL = "ivrit-ai/whisper-large-v3-turbo-ct2"


def fmt_srt_time(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def build_lines(words, max_chars):
    """Group words into caption lines: break on long pauses, punctuation or length."""
    lines, cur = [], []
    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            text_len = len(" ".join(x["text"] for x in cur + [w]))
            ends_sentence = cur[-1]["text"][-1:] in ".?!"
            if gap > 0.6 or text_len > max_chars or ends_sentence:
                lines.append(cur)
                cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def write_srt(words, path, max_chars):
    # U+202B (RLE) + U+202C (PDF) keep punctuation on the correct side in players without bidi support.
    out = []
    for i, line in enumerate(build_lines(words, max_chars), 1):
        text = " ".join(w["text"] for w in line)
        out.append("%d\n%s --> %s\n‫%s‬\n" % (i, fmt_srt_time(line[0]["start"]), fmt_srt_time(line[-1]["end"]), text))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))


def main():
    ap = argparse.ArgumentParser(description="Local Hebrew transcription with word timestamps")
    ap.add_argument("input", help="audio or video file (mp3, wav, m4a, mp4, mov...)")
    ap.add_argument("--out", help="output JSON path (default: <input>.transcript.json)")
    ap.add_argument("--srt", action="store_true", help="also write an .srt subtitle file")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    ap.add_argument("--max-line-chars", type=int, default=42, help="max characters per subtitle line")
    args = ap.parse_args()

    if not os.path.isfile(args.input):
        sys.exit("ERROR: file not found: %s" % args.input)

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit("ERROR: faster-whisper is not installed. Install with: python -m pip install faster-whisper")

    device = args.device
    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    compute_type = "float16" if device == "cuda" else "int8"

    t0 = time.time()
    print("Loading model %s on %s (%s)..." % (args.model, device, compute_type), file=sys.stderr)
    model = WhisperModel(args.model, device=device, compute_type=compute_type)

    print("Transcribing %s ..." % args.input, file=sys.stderr)
    segments, info = model.transcribe(
        args.input,
        language="he",
        task="transcribe",            # never translate
        word_timestamps=True,
        vad_filter=True,              # skips silence; cuts down on invented text
        condition_on_previous_text=False,  # stops repeated-line loops
        beam_size=5,
    )

    words = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if not text:
                continue
            words.append({
                "id": "w%d" % len(words),
                "text": text,
                "start": round(float(w.start), 3),
                "end": round(float(w.end), 3),
            })
        print("  %.1fs / %.1fs" % (seg.end, info.duration), file=sys.stderr)

    out = args.out or os.path.splitext(args.input)[0] + ".transcript.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(words, f, ensure_ascii=False, indent=1)

    srt_path = None
    if args.srt:
        srt_path = os.path.splitext(out)[0] + ".srt"
        write_srt(words, srt_path, args.max_line_chars)

    summary = {
        "input": os.path.abspath(args.input),
        "transcript": os.path.abspath(out),
        "srt": os.path.abspath(srt_path) if srt_path else None,
        "duration_sec": round(info.duration, 1),
        "words": len(words),
        "processing_sec": round(time.time() - t0, 1),
        "device": device,
        "model": args.model,
    }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
