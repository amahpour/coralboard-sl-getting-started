"""Voice-controlled bench DAC on the Coralboard SL, fully offline.

  mic -> Silero VAD -> Moonshine Tiny (NPU) -> FunctionGemma 270M (CPU) -> range check -> I2C -> DAC7578

usage (on the board, with the sl2610-examples venv active):
  python3 assistant.py --text "set channel zero to two volts"   type instead of speaking
  python3 assistant.py --wav command.wav                         a 16 kHz mono WAV file
  python3 assistant.py --mic                                     listen on the Sense add-on mics (Ctrl-C to stop)

Logs go to stderr; one JSON line per command goes to stdout.
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time

# adb shell runs everything with adbd's oom_score_adj of -950, so if this process ever
# runs out of memory the kernel kills the board's system services (Wi-Fi included) first.
# Put it back to normal so we are the one that gets killed.
try:
    with open("/proc/self/oom_score_adj", "w") as f:
        f.write("0")
except OSError:
    pass

sys.path.insert(0, os.path.expanduser("~/sl2610-examples"))  # Synaptics' app_utils (walkthrough 1 cloned it here)
import numpy as np

from dac import dispatch
from llm import FunctionGemma
from prompt import SYSTEM, TOOLS

SR, CHUNK = 16_000, 512

ap = argparse.ArgumentParser()
g = ap.add_mutually_exclusive_group(required=True)
g.add_argument("--text", help="skip audio: send this sentence to the model")
g.add_argument("--wav", help="transcribe and act on a 16 kHz mono WAV file")
g.add_argument("--mic", action="store_true", help="listen on the Sense add-on mics")
ap.add_argument("--model", default=os.path.expanduser("~/voice-dac/models/functiongemma-270m-it-Q8_0.gguf"))
ap.add_argument("--device", default="hw:0,2", help="ALSA capture device (the Sense add-on mics are hw:0,2)")
ap.add_argument("--silence-ms", type=int, default=700, help="pause that ends a command")
ap.add_argument("--gain", type=float, default=1.0, help="digital mic gain")
args = ap.parse_args()


def log(*a):
    print(*a, file=sys.stderr, flush=True)


t = time.time()
llm = FunctionGemma(args.model, SYSTEM, TOOLS)
log(f"FunctionGemma loaded and instructions cached in {time.time() - t:.1f} s")


def act(text, asr_ms=None):
    calls, raw, llm_s = llm(text)
    t = time.time()
    results = dispatch(calls)
    r = dict(text=text, calls=calls, results=results, reply=None if calls else raw.strip(),
             asr_ms=asr_ms, llm_ms=round(llm_s * 1000), i2c_ms=round((time.time() - t) * 1000, 1))
    stt = f"speech-to-text {asr_ms} ms, " if asr_ms is not None else ""
    log(f'heard "{text}"   ({stt}model {r["llm_ms"]} ms, I2C {r["i2c_ms"]} ms)')
    for x in results:
        log("  ->", json.dumps(x))
    if r["reply"] is not None:
        log("  -> no call:", r["reply"][:120])
    return r


if args.text:
    print(json.dumps(act(args.text)))
    sys.exit()

from app_utils.npu import cleanup_npu_after_inference, setup_npu_for_inference  # noqa: E402
from app_utils.speech import MoonshineTranscriber, SileroSpeechSegmenter  # noqa: E402

setup_npu_for_inference()
try:
    t = time.time()
    asr = MoonshineTranscriber(None, tda="dmabuf")
    seg = SileroSpeechSegmenter(sample_rate=SR, chunk_size=CHUNK, threshold=0.5,
                                min_silence_duration_ms=args.silence_ms, max_speech_secs=10.0, min_segment_secs=0.20)
    log(f"Moonshine (NPU) and the voice detector loaded in {time.time() - t:.1f} s")

    def handle(piece):
        """One utterance from the voice detector -> text -> tool call -> DAC."""
        t_end = time.time()
        tr = asr.transcribe(piece)
        if not tr.text.strip():
            return
        r = act(tr.text.strip(), round(tr.stats.total_time_ms))
        r["end_of_speech_to_dac_ms"] = round((time.time() - t_end) * 1000)
        log(f"  end of speech -> DAC: {r['end_of_speech_to_dac_ms']} ms")
        print(json.dumps(r), flush=True)

    if args.wav:
        import soundfile as sf

        audio, rate = sf.read(args.wav, dtype="float32")
        assert rate == SR and audio.ndim == 1, "need a 16 kHz mono WAV"
        audio = np.concatenate([audio, np.zeros(SR, dtype=np.float32)])  # trailing silence ends the utterance
        for s in range(0, len(audio) - CHUNK + 1, CHUNK):
            piece = seg.feed(audio[s:s + CHUNK])
            if piece is not None:
                handle(piece)
    else:
        # The Sense add-on's PDM mics only offer 48 kHz, 32-bit, stereo. Take the left mic
        # and average every 3 samples down to 16 kHz for the voice detector and Moonshine.
        rec = subprocess.Popen(["arecord", "-q", "-D", args.device, "-f", "S32_LE", "-r", "48000", "-c", "2", "-t", "raw"],
                               stdout=subprocess.PIPE)
        frame_bytes = CHUNK * 3 * 2 * 4

        # Read the mic on its own thread. Reading it in the main loop stops reading while
        # the model thinks, and arecord then drops 1.5-3.5 s of audio after every command.
        frames = queue.Queue()

        def reader():
            while True:
                b = rec.stdout.read(frame_bytes)
                frames.put(b if len(b) == frame_bytes else None)
                if len(b) < frame_bytes:
                    return

        threading.Thread(target=reader, daemon=True).start()
        log("listening... (try: 'set channel zero to two volts')")
        peak, last = 0.0, time.time()
        try:
            while True:
                buf = frames.get()
                if buf is None:
                    break
                x = np.frombuffer(buf, dtype="<i4").reshape(-1, 2)[:, 0].astype(np.float32) / 2**31
                x = x.reshape(-1, 3).mean(axis=1) * args.gain
                x -= x.mean()
                peak = max(peak, float(np.abs(x).max()))
                if time.time() - last >= 5:
                    log(f"  mic level {peak:.3f}")  # ~0.005 in a quiet room, 0.1-0.3 when you talk
                    peak, last = 0.0, time.time()
                piece = seg.feed(np.clip(x, -1, 1))
                if piece is not None:
                    handle(piece)
        except KeyboardInterrupt:
            pass
        finally:
            rec.terminate()
finally:
    cleanup_npu_after_inference()
