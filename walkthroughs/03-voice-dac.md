# Walkthrough 3 — Talk to your bench

Say "set channel zero to two volts" and a DAC output on your bench moves to
2 V, with nothing leaving the board. The Coralboard hears you, turns speech into
text, has a small language model pick the right function call, checks it is
safe, and writes it to a DAC over I2C.

```mermaid
flowchart LR
    M[Sense mics] --> V[Voice detector<br/>CPU]
    V --> S[Moonshine Tiny<br/>speech to text · NPU]
    S --> L[FunctionGemma 270M<br/>picks a function call · CPU]
    L --> C{Range check<br/>0–3.2 V}
    C -->|ok| D[I2C write + read back<br/>i2c-2 · Qwiic]
    C -->|refused| X[nothing reaches the pin]
    D --> DAC[DAC7578 outputs<br/>scope / meter]
```

Every block of output is real, captured on 2026-12-09 and 2026-12-10. Long
outputs are trimmed where marked with `…`. Each command says where it runs:
**PC** is your Linux machine, **board** is a shell on the Coralboard.

**Time:** about 30 minutes.
**You need:** a board that finished [walkthrough 2](02-full-kit.md) (the Sense
add-on's mics working), this repository cloned on your PC, plus:

- Two DAC7578 breakouts with Qwiic / STEMMA QT connectors, at two different
  I2C addresses (8 channels each, 16 in total). One is enough to follow along.
- Two Qwiic / STEMMA QT cables: board to the first DAC, first DAC to the
  second.
- A scope or multimeter to watch the outputs. Optional, but it's the fun part.

---

## Step 1 — Wire it

**PC:** shut the board down before plugging anything in:

```bash
adb shell poweroff
```

Then daisy-chain the DACs off the board's Qwiic connector (J8):

```
 Coralboard SL                DAC7578 "A"                 DAC7578 "B"
 ┌──────────────┐  Qwiic     ┌──────────────┐  Qwiic     ┌──────────────┐
 │ J8 (Qwiic)   ├───────────►│ in       out ├───────────►│ in           │
 │ 3.3 V · SDA  │            │ addr 0x4C    │            │ addr 0x47    │
 │ SCL · GND    │            │ OUT0 ── scope CH1         │ channels     │
 └──────────────┘            │ OUT1 ── scope CH2         │ 8–15         │
                             │ GND ─── probe grounds     │              │
                             │ channels 0–7 │            │              │
                             └──────────────┘            └──────────────┘
```

| Wire | From | To |
|---|---|---|
| Qwiic cable | Board J8 | DAC A, either Qwiic port |
| Qwiic cable | DAC A, other Qwiic port | DAC B |
| Scope CH1 | DAC A OUT0 (channel 0) | ground clip on DAC GND |
| Scope CH2 | DAC A OUT1 (channel 1) | ground clip on DAC GND |

The Qwiic cable carries 3.3 V, and the DACs use it as their reference, so an
output can swing from 0 to 3.3 V. The code refuses anything over 3.2 V.

Plug USB-C back in and wait for the red heartbeat.

---

## Step 2 — Find the DACs

Walkthrough 2 guessed the Qwiic connector was `i2c-2`. Now there's something
on it to prove it.

**PC:**

```bash
adb shell i2cdetect -y -r 2
```

```
     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f
00:                         -- -- -- -- -- -- -- --
10: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
20: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
30: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
40: -- -- -- -- -- -- -- 47 -- -- -- -- 4c -- -- --
50: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
60: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
70: -- -- -- -- -- -- -- --
```

Two DACs: 0x4C and 0x47. Yours may differ, since the address depends on how
each breakout is strapped. Note what you see: the code in step 4 has to match.

---

## Step 3 — Move a voltage by hand

Before any AI, write the DAC directly so you know the wiring is right.

A DAC7578 write is three bytes: a command byte (`0x30` + channel, "write and
update channel n"), then a 12-bit code, left-aligned in the next two bytes.
For 2.0 V with a 3.3 V reference, the code is 2.0 / 3.3 × 4095 = 2482 =
`0x9B2`, sent as `0x9B 0x20`.

**PC:** set channel 0 to 2.0 V, then read it back (`0x10` + channel reads):

```bash
adb shell 'i2ctransfer -y 2 w3@0x4c 0x30 0x9b 0x20; i2ctransfer -y 2 w1@0x4c 0x10 r2'
```

```
0x9b 0x20
```

The scope's CH1 steps to 2.0 V. On ours, channel 0 tracked the set value to
within 20–50 mV from 0 V to 3.2 V.

**PC:** back to 0 V:

```bash
adb shell 'i2ctransfer -y 2 w3@0x4c 0x30 0x00 0x00'
```

If your DACs answered at other addresses, edit `ADDRS` near the top of
[`voice-dac/dac.py`](../voice-dac/dac.py) now. The first address drives channels
0–7, the second 8–15.

---

## Step 4 — Copy the assistant to the board

The code is four short files in [`voice-dac/`](../voice-dac/):

| File | What it does |
|---|---|
| [`assistant.py`](../voice-dac/assistant.py) | The pipeline: mic → voice detector → Moonshine → FunctionGemma → DAC |
| [`prompt.py`](../voice-dac/prompt.py) | The two tools the model can call, and its instructions |
| [`llm.py`](../voice-dac/llm.py) | FunctionGemma on the CPU through llama.cpp |
| [`dac.py`](../voice-dac/dac.py) | The range check and the I2C writes. The model never touches the bus directly. |

It reuses what's already on the board from walkthroughs 1 and 2: the Python
environment, Synaptics' Moonshine and voice-detector code, and `llama-cpp-python`
from their wheelhouse.

**PC:** from this repository, download the model, then push the folder:

```bash
mkdir -p voice-dac/models && curl -L -o voice-dac/models/functiongemma-270m-it-Q8_0.gguf https://huggingface.co/unsloth/functiongemma-270m-it-GGUF/resolve/main/functiongemma-270m-it-Q8_0.gguf
```

```bash
adb push voice-dac /home/root/
```

```
voice-dac/: 5 files pushed, 0 skipped. 32.3 MB/s (291572414 bytes in 8.619s)
```

The model is FunctionGemma 270M, Google's Gemma 3 variant trained for
function calling, quantized to 8 bits (278 MB). Downloading it on the PC and
pushing over USB took 12 seconds. The same download on the board's Wi-Fi
crawled at 70 KB/s on a weak signal.

---

## Step 5 — Type a command first

`--text` skips the microphone, so you can check the model and the DACs on
their own.

**PC:**

```bash
adb shell 'cd ~/voice-dac && . ~/sl2610-examples/.venv/bin/activate && python3 assistant.py --text "set channel zero to two volts"'
```

```
FunctionGemma loaded and instructions cached in 8.9 s
{"text": "set channel zero to two volts", "calls": [["set_channel_voltage", {"channel": "0", "volts": "2"}]], …
heard "set channel zero to two volts"   (model 2371 ms, I2C 6.2 ms)
  -> {"call": ["set_channel_voltage", {"channel": "0", "volts": "2"}], "ok": true, "channel": 0, "volts": 2.0, "code": 2482}
```

CH1 jumps to 2 V. The `{"text": …` line is the result as JSON, for scripts;
the `heard` lines are the readable log. (They can print in either order.)

Try a few more by changing the quoted sentence. Just the log lines this time:

```
heard "what is channel zero set to"   (model 1893 ms, I2C 3.3 ms)
  -> {"call": ["get_channel_voltage", {"channel": "0"}], "ok": true, "channel": 0, "volts": 2.0, "code": 2482}

heard "set channel one to five volts"   (model 2412 ms, I2C 0.1 ms)
  -> {"call": ["set_channel_voltage", {"channel": "1", "volts": "5"}], "ok": false, "error": "5.000 V refused: outside 0-3.2 V"}

heard "turn channel zero off"   (model 2274 ms, I2C 6.0 ms)
  -> {"call": ["set_channel_voltage", {"channel": "0", "volts": "0"}], "ok": true, "channel": 0, "volts": 0.0, "code": 0}

heard "set it to two volts"   (model 2345 ms, I2C 6.0 ms)
  -> {"call": ["set_channel_voltage", {"channel": "2", "volts": "2"}], "ok": true, "channel": 2, "volts": 2.0, "code": 2482}
```

Five volts was refused before any I2C traffic: the model asked for it, but
[`dac.py`](../voice-dac/dac.py) said no. The last one is a real miss. The
instructions say "NEVER guess a channel number", and the model guessed
channel 2 anyway, borrowing the "two" from "two volts". More on that in
step 7.

Each command takes about 2–2.5 s, almost all of it the model. The I2C write
and read-back take 6 ms.

---

## Step 6 — Talk to it

**PC:** start it listening. `-t` lets Ctrl-C reach it:

```bash
adb shell -t 'cd ~/voice-dac && . ~/sl2610-examples/.venv/bin/activate && python3 assistant.py --mic'
```

```
FunctionGemma loaded and instructions cached in 8.9 s
Moonshine (NPU) and the voice detector loaded in 5.4 s
listening... (try: 'set channel zero to two volts')
  mic level 0.006
  mic level 0.007
```

The mic level prints every 5 seconds. It sits around 0.005 in a quiet room and
reaches 0.1–0.3 when you speak from arm's length. If it doesn't move when you
talk, the mics aren't reaching the program; recheck walkthrough 2.

Speak a command, then pause. A 0.7-second pause ends a command. Here are
three commands from recordings of a synthetic voice (Piper), played into the
same pipeline with the `--wav` option at the end of this step:

```
heard "Set channel 0 to 2.5 volts."   (speech-to-text 392 ms, model 2652 ms, I2C 6.4 ms)
  -> {"call": ["set_channel_voltage", {"channel": "0", "volts": "2.5"}], "ok": true, "channel": 0, "volts": 2.5, "code": 3102}
  end of speech -> DAC: 3052 ms
heard "Put 1.8 volts on channel 1."   (speech-to-text 375 ms, model 2651 ms, I2C 6.0 ms)
  -> {"call": ["set_channel_voltage", {"channel": "1", "volts": "1.8"}], "ok": true, "channel": 1, "volts": 1.8, "code": 2234}
  end of speech -> DAC: 3033 ms
heard "Set gel 1 to 3.3 volts."   (speech-to-text 378 ms, model 2655 ms, I2C 0.1 ms)
  -> {"call": ["set_channel_voltage", {"channel": "1", "volts": "3.3"}], "ok": false, "error": "3.300 V refused: outside 0-3.2 V"}
  end of speech -> DAC: 3035 ms
```

Moonshine turned "channel" into "gel" in the last one and the model still got
channel 1, but 3.3 V is over the limit, so nothing changed.

From the end of your sentence to the DAC moving takes about 3 seconds: 0.4 s
to transcribe and 2.5 s for the model. Add the 0.7 s pause it waits for.

There's no wake word: everything said in the room is transcribed and handed to
the model. Ordinary chatter ("Just let me know when you're ready", "Other than
that") didn't trigger a call in our session.

Press Ctrl-C to stop. It prints a page of `nanobind: leaked …` lines from the
NPU runtime as it exits. They're harmless.

**No voice handy?** `--wav` runs a recording through the same pipeline.
**Board:** record four seconds:

```bash
arecord -D plughw:0,2 -f S16_LE -r 16000 -c 1 -d 4 /home/root/cmd.wav
```

Then pass it with `python3 assistant.py --wav /home/root/cmd.wav`.

---

## Step 7 — How good is it?

We scored it three ways on 2026-12-09 and 12-10, with the scope checking every
output. A command passes only if the right channel ends up at the right
voltage, or nothing changes when nothing should.

| Test | Commands | Right first time |
|---|---|---|
| Synthetic voice A (Piper "lessac"), scripted bench session | 10 | 7 |
| Synthetic voice B (Piper "joe"), same session | 10 | 5 |
| A person at the board, live | 8 | 5 |

The misses fall into a few kinds, and they're the same across voices:

| You said | What happened | Why |
|---|---|---|
| "Set it to two volts" | Channel 2 set to 2 V | No channel given, and the model guessed one, despite instructions not to |
| "Set channel zero to two volts" | Channel 2 set to 2 V | Heard as "channels here out to two volts": a transcription miss, then the same guess |
| "Set channel one to 3.3 volts" | Usually refused. Twice the model quietly changed it to 3.0 V, which passed. | The range check only sees what the model asks for |
| "Set channel zero to 500 millivolts" | Refused: the model asked for 500 V | The tool takes volts, and the model copied the number across |
| "Put one volt on channel one" | Read channel 1 instead of setting it | "One volt" trips up a model this small |

What's in its favour: every write that did happen was the one asked for, or a
safe miss. The range check in `dac.py` caught every out-of-range request
before any I2C traffic. A 270-million-parameter model choosing function calls
needs that check between it and the hardware.

### What runs where

| Stage | Runs on | Time per command |
|---|---|---|
| Voice detector (Silero) | CPU | streaming |
| Speech to text (Moonshine Tiny) | NPU | 0.3–0.4 s |
| Function calling (FunctionGemma 270M, 8-bit) | CPU, 2 threads | 1.8–2.7 s |
| Range check, I2C write and read-back | CPU | 6 ms |

Synaptics also publishes FunctionGemma compiled for the NPU
(`Synaptics/functiongemma-270m-it-torq`), and we tried it. It has a 256-token
context, and our instructions plus the two tool descriptions are about 340
tokens, so they don't fit; only Google's one-line default prompt does. It was
also slower: 3.4 s per command against 2.5 s on the CPU, and less accurate.
The CPU version wins here, and the NPU stays free for Moonshine.

---

## Things that will catch you out

- **The model needs its instructions cached.** Every command shares the same
  ~340 tokens of instructions and tool descriptions. Evaluated fresh each
  time, they take 10 seconds; [`llm.py`](../voice-dac/llm.py) evaluates them
  once at start-up and snapshots the result, which brings each command down
  to its own ~15 tokens.
- **Memory.** `llama-cpp-python` keeps a float for every word in the model's
  262,000-word vocabulary for each token in a batch. At its default batch of
  512 that's 512 MB, too much next to everything else in 2 GB. `llm.py` uses
  64.
- **Running out of memory over `adb shell` takes the board's Wi-Fi with it.**
  ([K7](../README.md#k7)) `assistant.py` guards against it.
- **Reading the mic and thinking on one thread loses audio.** Our first
  version stopped reading the mic while the model ran, and the recorder dropped
  1.5–3.5 s after every command, so a second command said quickly was lost.
  `assistant.py` reads the mic on its own thread; two back-to-back commands
  now both arrive.

**PC:** when you're done, set both outputs back to 0 V and shut down:

```bash
adb shell 'i2ctransfer -y 2 w3@0x4c 0x30 0x00 0x00; i2ctransfer -y 2 w3@0x4c 0x31 0x00 0x00; poweroff'
```
