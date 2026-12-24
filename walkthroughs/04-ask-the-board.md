# Walkthrough 4 — Ask the board

Every device ships with a manual nobody reads. Here the board is its own
manual: type a question about it and it answers, or ask it to do something and
it runs its own demo. It says "the manual doesn't cover that" instead of
making something up, and nothing leaves the board.

No LLM writes the answers. A small model on the NPU finds the right one in the
manual, and the chat quotes it. How we made that manual comes first. Steps 1 to
6 are the demo. Steps 7 to 9 look inside it and add a fact of your own.

```mermaid
flowchart LR
    T[You type] --> E[EmbeddingGemma<br/>turns it into numbers · NPU · 0.4 s]
    E --> M{Best match among<br/>about 470 cards}
    M -->|a fact card| A[Quote its answer<br/>word for word]
    M -->|a 'not covered' card| N[Say the manual<br/>doesn't cover it]
    M -->|an action card| R[Read the settings<br/>with plain rules]
    R --> D[Run it: status, classify,<br/>detect, set or read the DAC]
```

Every block of output is real, captured on the board on 2026-12-21 and
2026-12-23. Long outputs are trimmed where marked with `…`.
Each command says where it runs: **PC** is your Linux machine, **board** is a
shell on the Coralboard.

**Time:** about 30 minutes.
**You need:** a board that finished [walkthrough 2](02-full-kit.md) (camera and
object detection) and [walkthrough 3](03-voice-dac.md) (the DAC7578 on
`i2c-2`). The DAC steps are optional.

---

## How we made it

The model on the NPU is an **embedding model**. It can't write a word. You give
it a text and it gives back 768 numbers, called an embedding. Texts that mean
similar things get similar numbers, so the board can find the card that's
closest to your question.

There's nothing to do in this part: step 1 copies the results to the board.

### 1. Google trained the model

[EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2) started as a
Gemma 4 language model. Google changed it to read a whole text at once and give
back numbers instead of writing. Then they trained it on pairs that belong
together, such as a question and its answer, in many languages:

- **First it mostly copied a bigger model.** It learned to match the numbers
  that Gemini Embedding 2 gives for the same texts.
- **Then it learned from the pairs themselves.** The numbers of texts that
  belong together were pulled closer, and the others were pushed apart.

In total it went through about 2.9 trillion tokens: pieces of words, but also of
pictures, sound and video, which we don't use. The details are in
[Google's report](https://arxiv.org/abs/2610.37364).

### 2. Synaptics put it on the NPU

They shrank the model and compiled it for this chip. Step 8 shows how.

### 3. We gave it our manual

This isn't training, because the model stays as it is. We gave it text and saved
the numbers it gave back:

1. **The manual.** Claude condensed this repository's walkthroughs, the READMEs
   of Synaptics' examples and a few things we measured on the board into about
   3,000 words.
2. **The cards.** From that manual, Claude wrote cards with one answer and a few
   ways to ask for it. This is one of them:

   ```json
   {"id": "c141", "sec": "Wi-Fi and SSH", "q": ["How do I set a root password?", "change password", "The board has no password, how do I secure it?"], "a": "Root on the Coralboard SL has no password, so set one with `passwd`."}
   ```

3. **The numbers.** `embed.py` gave the model each way to ask, together with its
   answer, and saved what came back. In step 9 you do the same with a card of
   your own. For the second way to ask above:

   ```
   in   title: Wi-Fi and SSH | text: change password Root on the Coralboard SL has no password, so set one with `passwd`.
   out  768 numbers: +0.002 +0.035 +0.034 -0.059 +0.020 +0.013 ...
   ```

| Kind of card | Cards | Ways to ask |
|---|---|---|
| Answers | 296 | 891 |
| Questions the manual doesn't cover | 167 | 501 |
| Actions | 5 | 67 |
| **Total** | **468** | **1,459** |

At 0.4 s each, all 1,459 take about 10 minutes on the board, so they come
ready-made: the cards in the `.jsonl` files, their numbers in the `.npz` files.
Claude, a large language model, only helped ahead of time. It isn't on the board.

When you type a message, the board gives that to the same model and picks the
card whose numbers are closest:

```mermaid
flowchart LR
    subgraph once ["Once, ahead of time: we did this"]
        W[Our manual,<br/>3,000 words] --> C[468 cards,<br/>1,459 ways to ask] --> E1[EmbeddingGemma<br/>on the NPU] --> F[768 numbers each,<br/>saved in .npz files]
    end
    subgraph each ["Every message: the board does this"]
        T[You type] --> E2[EmbeddingGemma<br/>on the NPU] --> V[768 numbers]
    end
    F --> S{Which card<br/>is closest?}
    V --> S
```

---

## Step 1 — Copy it to the board

The code is in [`ask-the-board/`](../ask-the-board/):

| File | What it does |
|---|---|
| [`chat3.py`](../ask-the-board/chat3.py) | The chat you type into |
| [`embed.py`](../ask-the-board/embed.py) | Turns text into numbers with EmbeddingGemma on the NPU: your messages, and new cards (step 9) |
| [`cardsearch.py`](../ask-the-board/cardsearch.py) | Finds the closest card, then quotes it, says "not covered", or runs an action |
| [`actions.py`](../ask-the-board/actions.py) | The five things it can do: status, classify, detect, set the DAC, read the DAC |
| [`cloud.py`](../ask-the-board/cloud.py) | The optional "ask the cloud" (see step 2) |
| `*.jsonl`, `*.npz` | Our 468 cards, and the numbers the model gave back for them |

It reuses what's already on the board: the Python environment and the picture
demos from walkthroughs 1 and 2, and `dac.py` from walkthrough 3.

**PC:** from this repository, download the search model (466 MB). It's Google's
EmbeddingGemma 2, built for this NPU by Synaptics; step 8 says what each file
is. The long number pins the version the cards were made with:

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
13 files pushed, 0 skipped. 26.0 MB/s (4763507 bytes in 0.175s)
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

It loads the search model onto the NPU, which takes about 11 seconds the first
time after a boot and about 6 after that:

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

It has 167 cards for questions the manual doesn't answer, so it can say so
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

## Step 7 — Look inside an answer

Your message goes through the same model as our cards did. To watch it work,
leave the chat with Ctrl-D and start it again with `--explain`:

**Board:**

```bash
/home/root/sl2610-examples/.venv/bin/python chat3.py --explain
```

```
…
  NPU      text_body_s128.vmfb, 165 MB, loaded in 5.9s
  CPU      token_embeddings.npy, 268 MB: 512 numbers for each of 262,144 tokens
  cards    468 cards, 1,459 phrasings, 768 numbers each
Ready in 6.0s. Ask about the Coralboard, or ask it to do something; start with "ask the cloud" to ask Claude. Ctrl-D quits.

> What's the root password?
  text     task: search result | query: What's the root password?
  tokens   16 of 128: <bos> task : ▁search ▁result ▁| ▁query : ▁What ' s ▁the ▁root ▁password ? <eos>
  NPU      128 x 512 numbers in, 128 x 768 out, 417 ms
  vector   768 numbers: -0.013 +0.025 +0.025 -0.035 -0.013 +0.033 ...
  closest  0.778 fact: How do I set a root password?
           0.761 fact: What user do I log in as?
           0.760 fact: adb shell
           0.748 not covered: How do I set up a non-root account for safety?
  rule     best fact 0.778, best "not covered" 0.748: quote the fact, and the next one, within 0.02 of it
Root on the Coralboard SL has no password, so set one with `passwd`. You log in to the Coralboard SL as `root`, with no password.
```

| Line | What happens | Where |
|---|---|---|
| `text` | The chat puts a label in front. The model expects one label on questions and another on documents | CPU |
| `tokens` | The text is cut into pieces from a fixed list of 262,144, and each piece is swapped for its 512 numbers from a table. `▁` is a space; `<bos>` and `<eos>` mark the start and the end | CPU |
| `NPU` | 24 layers work on all the pieces together, so each one picks up meaning from the words around it. There are always 128 places; the empty ones are ignored | NPU |
| `vector` | The pieces are averaged into one list of 768 numbers and scaled to length 1 | CPU |
| `closest` | That list is compared with each of the 1,459 saved ones: multiply number by number and add it all up (a dot product). The higher the score, the closer the meaning; 1 is a perfect match. All of them together take about 7 ms | CPU |
| `rule` | Plain code decides. Best score under 0.74: "I don't know". A "not covered" card has to beat the best fact by 0.07. A second fact within 0.02 of the best is quoted too | CPU |

It also shows why step 4's question about the NPU went wrong:

```
> How powerful is your NPU?
  …
  closest  0.867 not covered: npu usage?
           0.854 not covered: npu efficiency?
           0.840 not covered: supported npu ops?
           0.832 not covered: How do I estimate how much current the board pulls when the NPU is busy?
  rule     "not covered" 0.867 beats the best fact, 0.785, by 0.07 or more: say so
My manual doesn't cover monitoring NPU usage.
```

A request like "Set channel three to two volts" has to pass two checks: plain
rules spot the request in your words, and its action card has to score close to
the best card.

---

## Step 8 — How the model got onto the NPU

Synaptics did the hard part, and step 1 downloaded the result. They took
Google's model, fixed its input at 128 tokens, shrank its weights to 8 bits, and
compiled it into a `.vmfb` file, a program for this NPU. They compared its
numbers with the original model's and got 0.997, where 1 is identical.

We use only the text part of the model, which has 270 million parameters. It
comes in two halves:

| File | Size | Used by | What it is |
|---|---|---|---|
| `tokenizer.json` | 32 MB | CPU | The list that cuts text into tokens |
| `token_embeddings.npy` | 268 MB | CPU | The first half: 512 numbers for each of the 262,144 tokens. It stays on the SD card, and only the rows for your words are read |
| `text_body_s128.vmfb` | 165 MB | NPU | The second half: the 24 layers, compiled for 128 tokens |
| `config.json`, `embeddinggemma2_manifest.json` | 7 KB | CPU | Sizes and settings |

Synaptics measured 0.39 s per text on the NPU. The same model on the board's two
CPU cores took 4.8 s.

Loading it and running it comes down to three calls. This is
[`embed.py`](../ask-the-board/embed.py), shortened:

```python
# 1. load the whole file into memory
net = VMFBInferenceRunner("text_body_s128.vmfb", function="main",
                          load_model_to_mem=True, device_outputs=True)
# 2. copy the inputs to where the NPU can read them
tokens, mask = [net.allocate_device_array(a.astype(bfloat16)) for a in (tokens, mask)]
# 3. run it, and copy the result back
out = net.infer([tokens, mask])[0].to_host()
```

`mask` marks which of the 128 places are empty. While it starts, the chat also
runs the model once on zeros. That maps it into the NPU, so your first question
isn't the slow one.

Two things went wrong on the way (torq-runtime 2.3.1):

- **Synaptics' own demo of this model stopped with `failed to writeXram()`.** It
  hands the NPU an ordinary NumPy array. The input has to be copied over first
  (2 above).
- **Loading the file lazily, or switching the runtime to its CPU memory
  allocator, hung the NPU** until we rebooted the board. Load the whole file
  into memory (1 above) and leave the allocator alone.

---

## Step 9 — Add your own card

Now give the model a text of your own, the way we gave it our manual. Pick a
fact only you know. Ours is the oscilloscope on the bench. Before:

```
> Which oscilloscope is this?
I don't know. That isn't covered in my manual.
```

Leave the chat, write a card, and turn it into numbers:

**Board:**

```bash
cat > my_cards.jsonl <<'EOF'
{"id": "m1", "sec": "My bench", "q": ["Which oscilloscope do I have?", "my scope", "What's the oscilloscope on this bench?"], "a": "Your oscilloscope is a Rigol MSO5074."}
EOF
```

```bash
/home/root/sl2610-examples/.venv/bin/python embed.py my_cards.jsonl my_cards.npz
```

```
…
load 6.0 s, 3 texts, median 406 ms, max tokens 31, truncated 0
```

Start the chat and ask again. Your question doesn't have to match the card word
for word:

```
> Which oscilloscope is this?
Your oscilloscope is a Rigol MSO5074.

> What's on my bench?
Your oscilloscope is a Rigol MSO5074.
```

That's all it takes: one line of text and about 13 seconds. Run `embed.py` again
after every change to the file. To make it forget, delete both `my_cards` files.

"I don't know" isn't guaranteed, though. Before we added the card, "What scope am
I using?" got an answer about a touchscreen. With the card, it gets the
oscilloscope.

---

## How good is it?

The three limits in the rule (0.74, 0.07 and 0.02) were picked on questions we
had already used. Then we froze everything and tested it on two new sets written
from the manual, each scored once, on 2026-12-15:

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
changes. Claude wrote the test questions as well as the cards, so real people's
questions may score lower.

The first version did use a language model: keyword search found a section of
the manual, and a small chat model (SmolLM2, 360 million parameters) wrote the
answer. Both versions got the same 89 new questions, before most of the "not
covered" cards were added:

| Version | Right | Time per answer |
|---|---|---|
| Keyword search and a chat model | 38% | about 5 s |
| EmbeddingGemma on the NPU and quoted cards | 74% | 0.4 s |

The search made part of the difference. The manual answers 74 of those
questions. EmbeddingGemma's closest card came from the right section for 70 of
them; keyword search found the right section for 53.

---

## Things that will catch you out

- **Phrasing matters.** It matches your words against its cards. "The
  Coralboard's NPU" finds the answer; "your NPU" doesn't.
- **The camera needs a known object and light.** See step 5.
- **"Read back" is the DAC's setting, not the voltage on the pin.** The board
  can't measure the pin. Our scope once showed 1.4 V for a 2 V setting. The
  setting was right; a contact between the breakout and the probe was loose. If
  yours reads low, press the breakout and its jumper wires firmly into the
  breadboard.
- **Leave the chat before unplugging anything.** Ctrl-D quits; then shut the
  board down with `adb shell poweroff`.
