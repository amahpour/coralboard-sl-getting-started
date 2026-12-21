# Walkthrough 4 — Ask the board

Every device ships with a manual nobody reads. Here the board is its own
manual: type a question about it and it answers, or ask it to do something and
it runs its own demo. It says "the manual doesn't cover that" instead of
making something up, and nothing leaves the board.

```mermaid
flowchart LR
    T[You type] --> E[EmbeddingGemma<br/>turns it into numbers · NPU · 0.4 s]
    E --> M{Best match among<br/>about 470 cards}
    M -->|a fact card| A[Quote its answer<br/>word for word]
    M -->|a 'not covered' card| N[Say the manual<br/>doesn't cover it]
    M -->|an action card| R[Read the settings<br/>with plain rules]
    R --> D[Run it: status, classify,<br/>detect, set or read the DAC]
```

Every block of output is real, captured on 2026-12-21. Long outputs are
trimmed where marked with `…`. Each command says where it runs: **PC** is your
Linux machine, **board** is a shell on the Coralboard.

**Time:** about 20 minutes.
**You need:** a board that finished [walkthrough 2](02-full-kit.md) (camera and
object detection) and [walkthrough 3](03-voice-dac.md) (the DAC7578 on
`i2c-2`). The DAC steps are optional.

---

## Step 1 — Copy it to the board

The code is in [`ask-the-board/`](../ask-the-board/):

| File | What it does |
|---|---|
| [`chat3.py`](../ask-the-board/chat3.py) | The chat you type into |
| [`embed.py`](../ask-the-board/embed.py) | Turns text into numbers with EmbeddingGemma on the NPU |
| [`cardsearch.py`](../ask-the-board/cardsearch.py) | Finds the closest card, then quotes it, says "not covered", or runs an action |
| [`actions.py`](../ask-the-board/actions.py) | The five things it can do: status, classify, detect, set the DAC, read the DAC |
| [`cloud.py`](../ask-the-board/cloud.py) | The optional "ask the cloud" (see step 2) |
| `*.jsonl`, `*.npz` | The 468 cards, and the same cards as numbers |

It reuses what's already on the board: the Python environment and the picture
demos from walkthroughs 1 and 2, and `dac.py` from walkthrough 3.

**PC:** from this repository, download the search model (466 MB). It's Google's
EmbeddingGemma 2, built for this NPU by Synaptics. The long number pins the
version the cards were made with:

```bash
mkdir -p ask-the-board/model && for f in config.json embeddinggemma2_manifest.json tokenizer.json token_embeddings.npy text_body_s128.vmfb; do curl -L --fail -o ask-the-board/model/$f https://huggingface.co/Synaptics/Google-EmbeddingGemma-2/resolve/3d0c57170cef5962f13701fb7380e70e5275997e/$f; done
```

**PC:** make the two folders on the board, then push the model to where
Synaptics' examples keep theirs, and the code next to it:

```bash
adb shell mkdir -p /home/root/sl2610-examples/models/Synaptics/Google-EmbeddingGemma-2 /home/root/coral-manual/v2
```

```bash
adb push ask-the-board/model/* /home/root/sl2610-examples/models/Synaptics/Google-EmbeddingGemma-2/
```

```
…
5 files pushed, 0 skipped. 14.2 MB/s (465928661 bytes in 31.243s)
```

```bash
adb push ask-the-board/*.py ask-the-board/*.jsonl ask-the-board/*.npz /home/root/coral-manual/v2/
```

```
…
13 files pushed, 0 skipped. 2.8 MB/s (4759643 bytes in 1.602s)
```

---

## Step 2 — Start the chat

**PC:** open a shell on the board, with the out-of-memory guard from
[K7](../README.md#k7):

```bash
adb shell
```

**Board:**

```bash
echo 0 > /proc/self/oom_score_adj
cd /home/root/coral-manual/v2 && /home/root/sl2610-examples/.venv/bin/python chat3.py
```

It loads the search model onto the NPU, which takes about 11 seconds:

```
…
Ready in 11.3s. Ask about the Coralboard, or ask it to do something; start with "ask the cloud" to ask Claude. Ctrl-D quits.
```

"Ask the cloud" is an optional extra that sends one question to Claude with
your own API key. This walkthrough doesn't use it, so nothing here leaves the
board.

Every reply starts with a 0.4-second search on the NPU, so answers come back
in about half a second. After each one, the chat prints a line in brackets with
the card or action it matched, how close the match was, and the time it took:

```
  [Wi-Fi and SSH | best 0.78 | search 0.49s]
```

Those lines are left out below. To hide them, start the chat with
`chat3.py --quiet`.

---

## Step 3 — Ask it something

```
> What can you do?
I'm this board's manual. Ask me about the Coralboard SL and its demos, or ask me to do something: check my status, classify a sample picture, find objects in a picture or on the camera, or set and read the DAC.

> What's the root password?
Root on the Coralboard SL has no password, so set one with `passwd`. You log in to the Coralboard SL as `root`, with no password.

> Where's the camera connector?
The Coralboard SL's CSI camera connector is between the two halves of the mikroBUS socket.

> What's connected to your Qwiic port?
On this Coralboard SL, the Qwiic port (J8, I2C bus 2) holds one TI DAC7578 breakout at address 0x4C. …
```

Every answer is a card written from the board's manual, quoted word for word.
When two cards fit almost equally well, you get both, which is why some
answers have two sentences.

**Why not let a language model write the answers?** We tried. A small chat
model (360 million parameters) that fits next to everything else got facts
wrong even when it was handed the right card: it said the root password was
`root`.

---

## Step 4 — Ask it something it doesn't know

```
> Does your Wi-Fi support 5 GHz?
The manual doesn't cover that.

> Can you run Windows?
My manual doesn't cover running Android or Windows on the board.
```

It has 151 cards for questions the manual doesn't answer, so it can say so
instead of quoting the nearest fact.

It isn't perfect. Two ways of asking the same thing:

```
> How powerful is your NPU?
My manual doesn't cover monitoring NPU usage.

> How powerful is the Coralboard's NPU?
The SL2619 chip has a 1 TOPS NPU (neural processing unit). The Coralboard SL's NPU is called Torq and is built on Google's Coral NPU.
```

It matches your words against its cards, and "your NPU" landed closer to a
card about watching NPU usage. If you get a "not covered" you don't believe,
try it with "the Coralboard" in it.

---

## Step 5 — Ask it to do something

```
> How hot are you running right now?
Right now: chip temperature 47 °C, Wi-Fi IP 192.168.…, 1181 MB memory free, 948.9M free in /home, up 0 h …

> Classify the cat picture
cat.jpg: Persian cat (NPU 9 ms; 6 s including start-up).

> Detect the objects in the bus picture
bus.jpg: bus, person x4 (NPU 11 ms; 6 s including start-up).
```

The two picture demos are walkthroughs 1 and 2's, started from the chat. The
NPU part takes about 10 ms; the rest is starting the demo.

Now the live camera, with a computer mouse in front of it:

```
> What do you see on the camera?
In 92 camera frames I saw: mouse.
```

It watches for 5 seconds and lists what it was at least half sure of in three
or more frames. Three things decide whether it gets it right:

- **It has to know the object.** The detector knows 80 everyday things: people,
  cups, bottles, phones, computer mice, scissors, chairs. It doesn't know a
  screwdriver; pointed at one, it said it saw nothing. It also misses things it
  should know: a dark handmade mug flickered between "mouse", "vase" and "cup".
- **It has to see all of it, from a familiar side.** Stand the computer mouse
  on end against a plain background (ours was a blue folder), buttons facing the
  camera, with some space above it. Set up like that, it was right every time.
  With its top at the edge of the picture or cut off, the answer was "nothing"
  or "vase", and lying down it came and went. Tape it in place: it tips over
  easily.
- **Light.** The camera starts with its automatic exposure, gain and white
  balance off, which gives a dark, green picture. The chat turns them on before
  it looks. A lamp on the subject and a plain background still help.

---

## Step 6 — Move a voltage

Connect the DAC from walkthrough 3 and put a scope probe on one of its outputs,
with the ground clip on the DAC's GND. Ours is on output 3; use the number yours
is on. Set the scope to 0.5 V per division with 0 V at the bottom of the screen,
so 2 V sits on the middle line.

```
> Set channel three to two volts
Channel 3 is now 2.000 V (read back).

> What voltage is channel three at?
DAC: ch3 2.00 V.

> Set the DAC to one volt
Which channel (0-7)? I won't guess.

> Set channel three to five volts
5 V is outside 0-3.2 V, so I won't set it.

> Set channel 12 to one volt
There is no channel 12. This DAC has channels 0-7.

> Turn channel three off
Channel 3 is now 0.000 V (read back).
```

On the scope, the first message moves the trace up to the middle line (2.01 V),
the refused ones leave it there, and the last one drops it back to the bottom.

The channel and the voltage are read from your words by plain rules, not by a
model. In walkthrough 3 the voice assistant's model sometimes guessed a
channel; this one asks.

The breakout uses its 3.3 V supply as the DAC's reference, so an output is only
as accurate as that supply. For this walkthrough we powered the breakout from a
bench supply set to 3.3 V instead of the Qwiic cable: supply ground to the
breakout's GND, the cable's red wire disconnected, and its ground, SDA and SCL
still connected. Never use 5 V: the breakout's pull-ups would put it on the
board's I2C pins.

---

## How good is it?

Two sets of questions it had never seen, written from the manual and scored
once, on 2026-12-15:

| Test | Right |
|---|---|
| 60 questions the manual answers | 56 |
| 40 questions it doesn't cover: said so | 28 |
| 70 requests to do something: right action, right settings | 53 |
| 30 messages that weren't requests: left alone | 29 |

The weak spot is admitting it doesn't know: 12 of 40 uncovered questions got a
nearby fact instead. Since then it got a "What can you do?" card, two
corrected cards about the camera's dark, green picture, and fixes to how it
reads numbers ("three point three volts"). The table is from before those
changes.

---

## Things that will catch you out

- **Phrasing matters.** It matches your words against its cards. "The
  Coralboard's NPU" finds the answer; "your NPU" doesn't.
- **The camera needs a known object and light.** See step 5.
- **"Read back" is the DAC's setting, not the voltage on the pin.** The board
  can't measure the pin. When our scope showed 1.1 V for a 2 V setting, the
  setting was right and the connection to that output was bad. Moving the probe
  to another output fixed it.
- **Leave the chat before unplugging anything.** Ctrl-D quits; then shut the
  board down with `adb shell poweroff`.
