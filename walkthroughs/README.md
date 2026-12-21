# Walkthroughs

Follow-along tutorials. Each one is a sequence of copy-pasteable commands with
the real output beside them, so you can work through it at your own pace and
check yourself at every step.

The output in these files is captured from actual runs on a Coralboard SL. If a
command prints something different for you, that's a real difference worth
chasing, not a typo in the docs.

| # | Walkthrough | What you need |
|---|---|---|
| 1 | [Zero to first AI](01-zero-to-first-ai.md): flash the card, boot, get online over USB, classify an image and run Gemma 3 on the NPU | Coralboard SL, microSD card and reader, USB-C data cable, a Linux PC |
| 2 | [The full kit](02-full-kit.md): Wi-Fi, SSH, object detection on the live camera, and the Sense add-on's mics | Walkthrough 1, plus the Wi-Fi module and Sense add-on |
| 3 | [Talk to your bench](03-voice-dac.md): say a voltage and a DAC output moves. Speech to text on the NPU, a function-calling model on the CPU, I2C on the Qwiic port, all offline | Walkthrough 2, plus a DAC7578 Qwiic breakout and cable; a scope or meter helps |
| 4 | [Ask the board](04-ask-the-board.md): type a question and the board answers from its own manual, says when it doesn't know, and runs its own demos. The search runs on the NPU and nothing goes to the cloud | Walkthroughs 2 and 3; the DAC is optional |
