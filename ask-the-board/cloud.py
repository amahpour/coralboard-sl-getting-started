"""Route a chat message to Claude in the cloud.

Start a message with "ask the cloud" (or "ask sonnet", "ask opus", "cloud:"). The board sends the
message, a fresh snapshot (status + DAC), the last few chat turns and the manual cards its own NPU
search matched. Claude Sonnet 5.5 answers by default; Claude Opus 5.5 when the message names Opus.
Claude may call board tools: read-only ones run at once, set_dac asks you at the board first and
keeps the 0-3.2 V limit. Wi-Fi names, passwords and MAC addresses are removed before anything
leaves the board, and every exchange is appended to cloud_log.jsonl next to this file.

API key: ANTHROPIC_API_KEY, or the file KEY_FILE (chmod 600). Set CORAL_CLOUD_DRY=1 to print what
would be sent without calling the API.
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

import actions

LIB = "/home/root/coral-manual/cloudlib"  # anthropic SDK, installed apart from the examples venv
KEY_FILE = os.path.expanduser("~/.config/coral-manual/anthropic_key")
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloud_log.jsonl")
MODELS = {"sonnet": ("claude-sonnet-5-5", "medium", "Sonnet 5.5"), "opus": ("claude-opus-5-5", "high", "Opus 5.5")}
# $ per million tokens: input, output, cache write (5 min), cache read
PRICE = {"claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10), "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
         "claude-sonnet-5": (2.0, 10.0, 2.5, 0.20), "claude-opus-5": (5.0, 25.0, 6.25, 0.50),
         "claude-opus-4-8": (5.0, 25.0, 6.25, 0.50)}
FALLBACK_BETA = "server-side-fallback-2026-07-01"  # on a policy decline the API retries another model
MAX_CALLS = 8  # model calls per request; the last one may not call tools

SYSTEM = """You are the cloud helper for a chat assistant that runs on a Coralboard SL development board (Synaptics SL2619: two Arm Cortex-A55 cores, an NPU, 2 GB RAM, Linux). The board answers most questions on its own from its manual. When the person at the bench starts a message with "ask the cloud" (or names Sonnet, Opus or Claude), the board sends that message to you with a fresh snapshot of its state, the last few chat turns, and the manual cards its own search matched. Your reply is printed in the board's terminal.

Help the person understand or fix what is happening on their bench. Work from evidence: use the tools, which run on the board itself, to check facts before you conclude, and say which facts you measured and which you are inferring.

The bench:
- A DAC7578 breakout (12-bit, channels 0-7) on the board's Qwiic connector: I2C bus 2, address 0x4C. Address 0x47 also answers; it is the chip's broadcast address, not a second device. VCC = VREF = the Qwiic 3.3 V rail, so the board writes code = V / 3.3 x 4095, and an error in that rail scales every output by the same factor. The board refuses settings above 3.2 V.
- read_dac reads the code back from the DAC's register over I2C. It proves the write reached the chip, not that the pin is at that voltage: only a meter or a scope on the output measures that.
- A camera on /dev/video0 (controls on /dev/v4l-subdev2). NPU demos: image classification (MobileNetV2) and object detection (YOLOv8) on sample images or the camera. The NPU driver is syna_npu and its device is /dev/torq.

Tools: read-only tools run at once. set_dac changes a real output, so the board asks the person to confirm before it runs, and it refuses channels outside 0-7 and voltages outside 0-3.2 V. Call set_dac only when the person asked for a change, or when a change is the clearest next diagnostic step and you have said why. You cannot run arbitrary commands, see camera images, or read arbitrary files; when you need something like that, tell the person what to check by hand.

Write for an 80-column terminal: plain text, no markdown headings, tables or bold. Lead with the answer or the most likely cause, then up to three next checks as a numbered list. Keep it under about 12 lines unless the person asks for more."""

SAMPLE_FILES = sorted(set(actions.SAMPLES.values()))


def _tool(name, description, properties):
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(properties), "additionalProperties": False}}


TOOLS = [
    _tool("board_status", "Live board status: chip temperature, Wi-Fi IP address, free memory, free disk in /home, uptime.", {}),
    _tool("read_dac", "Read back DAC7578 channel registers over I2C: the last value written, in volts and as the "
          "12-bit code. Not a measurement of the output pin. channel: 0-7, or -1 for all channels.",
          {"channel": {"type": "integer"}}),
    _tool("set_dac", "Set one DAC7578 output (channel 0-7) to a voltage (0-3.2 V), then read the register back. "
          "The person at the board must confirm first and may decline.",
          {"channel": {"type": "integer"}, "volts": {"type": "number"}}),
    _tool("diagnostics", "Fixed read-only checks on the board. i2c: I2C buses, devices on bus 2 (i2cdetect -r) and all "
          "DAC register codes. system: kernel, load, CPU governor and frequency, temperatures, memory, disk, Python "
          "processes. camera: video devices and recent camera kernel messages. npu: NPU device, driver, processes "
          "holding it, recent NPU kernel messages. network: addresses, default route, Wi-Fi link quality. "
          "kernel_log: last 40 kernel log lines. Wi-Fi names, passwords and MAC addresses are removed.",
          {"area": {"type": "string", "enum": ["i2c", "system", "camera", "npu", "network", "kernel_log"]}}),
    _tool("classify_image", "Image classification (MobileNetV2 on the NPU) on one of the board's sample images. "
          "Returns the top label and NPU time. Takes about 6 s.",
          {"sample": {"type": "string", "enum": SAMPLE_FILES}}),
    _tool("detect_objects", "Object detection (YOLOv8 on the NPU) on a sample image, or on the live camera for "
          "1-10 seconds (seconds is ignored for samples). Returns the labels found; images stay on the board. "
          "Sample: about 6 s; camera: seconds plus about 4 s start-up.",
          {"source": {"type": "string", "enum": SAMPLE_FILES + ["camera"]}, "seconds": {"type": "integer"}}),
    _tool("search_manual", "Search the board's own manual (the fact cards its local chat answers from) with the "
          "board's NPU search. Returns the five best cards with similarity scores; 0.74 or more is a confident match.",
          {"query": {"type": "string"}}),
]

_PY_PROCS = ("for p in /proc/[0-9]*; do c=$(tr '\\0' ' ' < $p/cmdline 2>/dev/null); "
             "case \"$c\" in *python*) echo \"pid ${p#/proc/}: $c\" | cut -c1-110;; esac; done")
DIAG = {
    "i2c": ["ls /dev/i2c-*", "i2cdetect -y -r 2", "@dac_codes"],  # -r: this controller has no SMBus Quick Write
    "system": ["uname -r", "cat /proc/loadavg",
               "for c in /sys/devices/system/cpu/cpu[0-9]*; do echo \"${c##*/}: $(cat $c/cpufreq/scaling_governor "
               "2>/dev/null) $(( $(cat $c/cpufreq/scaling_cur_freq 2>/dev/null || echo 0) / 1000 )) MHz\"; done",
               "for z in /sys/class/thermal/thermal_zone*; do echo \"$(cat $z/type): $(( $(cat $z/temp) / 1000 )) C\"; done",
               "grep -E 'MemTotal|MemAvailable' /proc/meminfo", "df -h / /home", _PY_PROCS],
    "camera": ["ls -l /dev/video* /dev/v4l-subdev* /dev/media* 2>&1", "v4l2-ctl --list-devices 2>&1 | head -n 20",
               "dmesg | grep -i -E 'csi|isp|sensor|camera|video|v4l' | tail -n 15"],
    "npu": ["ls -l /dev/torq /dev/dma_heap 2>&1", "lsmod | grep -i -E 'npu|torq'",
            "for p in /proc/[0-9]*; do ls -l $p/fd 2>/dev/null | grep -q /dev/torq && echo \"holds /dev/torq: pid "
            "${p#/proc/} $(tr '\\0' ' ' < $p/cmdline | cut -c1-80)\"; done",
            "dmesg | grep -i -E 'npu|torq' | tail -n 15"],
    "network": ["ip -4 -o addr show | awk '{print $2, $4}'", "ip route show default", "cat /sys/class/net/wlan0/operstate",
                "cat /proc/net/wireless"],
    "kernel_log": ["dmesg | tail -n 40"],
}

_ASK = re.compile(r"^\s*(?:(?:hey|ok|okay|please|can you|could you|would you)[\s,]+)*(?:(?:ask|use|try|send (?:this|it|that) to|"
                  r"route (?:this|it|that) (?:to|through)|check with|escalate (?:this |it )?to)\s+(?:the\s+)?"
                  r"(?P<a>cloud|sonnet|opus|claude)\b|(?P<b>cloud|sonnet|opus|claude)\s*[:,])", re.I)
_MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)


def wants_cloud(text):
    """'sonnet' or 'opus' when the message asks for the cloud, else None."""
    m = _ASK.match(text)
    if not m:
        return None
    who = (m.group("a") or m.group("b")).lower()
    return "opus" if who == "opus" or re.search(r"\b(?:use|using|with|on|ask)\s+opus\b", text, re.I) else "sonnet"


def preload():
    """Import the SDK ahead of time (about 10 s on the board); the chat calls this in a background thread."""
    try:
        _sdk()
    except Exception:
        pass


def _sdk():
    if os.path.isdir(LIB) and LIB not in sys.path:
        sys.path.insert(0, LIB)
    import anthropic
    return anthropic


def _key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    try:
        return open(KEY_FILE).read().strip() or None
    except OSError:
        return None


class _Redactor:
    """Removes Wi-Fi names and passwords known to this board, and MAC addresses. Never prints them."""

    def __init__(self):
        pat = re.compile(r'^\s*(?:ssid|psk|id|password|sae_password|wep_key\d)\s*=\s*"?(.*?)"?\s*$', re.M | re.I)
        vals = set()
        for f in (glob.glob("/etc/wpa_supplicant*.conf") + glob.glob("/etc/wpa_supplicant/*.conf")
                  + glob.glob("/etc/NetworkManager/system-connections/*") + glob.glob("/var/lib/NetworkManager/*.nmconnection")):
            try:
                vals.update(pat.findall(open(f, errors="ignore").read()))
            except OSError:
                pass
        for cmd in (["wpa_cli", "-i", "wlan0", "status"], ["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"]):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
            except Exception:
                continue
            vals.update(pat.findall(out))
            vals.update(l.rsplit(":", 1)[0].replace("\\:", ":") for l in out.splitlines() if l.endswith(":802-11-wireless"))
        self.secrets = sorted((v for v in vals if len(v) >= 4), key=len, reverse=True)
        self.hits = 0

    def __call__(self, s):
        for v in self.secrets:
            s, n = re.subn(re.escape(v), "[wifi]", s, flags=re.I); self.hits += n
        s, n = _MAC.subn("xx:xx:xx:xx:xx:xx", s); self.hits += n
        return s


_red = None


def _redactor():
    global _red
    if _red is None:
        _red = _Redactor()
    return _red


def _sh(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (p.stdout + p.stderr).strip("\n").rstrip() or "(no output)"
    except subprocess.TimeoutExpired:
        return "(timed out)"


def _diagnostics(area):
    out = []
    for cmd in DIAG[area]:
        if cmd == "@dac_codes":
            try:
                d = actions._dac()
                body = ", ".join(f"ch{c} code {d.read_code(c)}" for c in range(d.CHANNELS))
            except Exception as e:
                body = f"DAC read failed: {e}"
            out.append(f"$ (DAC register codes)\n{body}")
        else:
            out.append(f"$ {cmd if len(cmd) < 70 else cmd[:67] + '...'}\n{_sh(cmd)}")
    return "\n".join(out)


def _run_tool(name, inp, search, confirm):
    """Returns (text, is_error)."""
    if name == "board_status":
        return actions.status(""), False
    if name == "read_dac":
        d = actions._dac(); ch = inp["channel"]
        if ch != -1 and not 0 <= ch < d.CHANNELS:
            return f"No channel {ch}: this DAC has channels 0-{d.CHANNELS - 1}.", True
        return json.dumps([d.get_channel_voltage(c) for c in (range(d.CHANNELS) if ch == -1 else [ch])]), False
    if name == "set_dac":
        d = actions._dac(); ch, v = inp["channel"], float(inp["volts"])
        if not 0 <= ch < d.CHANNELS:
            return f"Refused by the board: no channel {ch} (channels 0-{d.CHANNELS - 1}).", True
        if not 0 <= v <= d.MAX_VOLTS:
            return f"Refused by the board: {v:.3f} V is outside 0-{d.MAX_VOLTS} V. Nothing was changed.", True
        if not confirm(f"Cloud asks to set DAC channel {ch} to {v:.3f} V. Allow? [y/N] "):
            return "The person declined. Nothing was changed.", False
        return json.dumps(d.set_channel_voltage(ch, volts=v)), False
    if name == "diagnostics":
        return _diagnostics(inp["area"]), False
    if name == "classify_image":
        return actions.classify(inp["sample"]), False
    if name == "detect_objects":
        if inp["source"] == "camera":
            return actions.detect(f"camera {max(1, min(int(inp['seconds']), 10))} seconds"), False
        return actions.detect(inp["source"]), False
    if name == "search_manual":
        return search(inp["query"]) or "(no cards)", False
    return f"Unknown tool {name}.", True


def _history(hist):
    lines = []
    for h in hist[-6:]:
        lines.append(f"  you: {h['you'][:300]}")
        lines.append(f"  board ({h['route']}): {h['board'][:500]}")
    return "\n".join(lines) or "  (nothing yet)"


def ask(text, model_key, hist, search, confirm, say=print):
    """Send one request to the cloud and run its tool calls on the board. Returns the reply text."""
    model, effort, label = MODELS[model_key]
    t0 = time.perf_counter()
    red = _redactor()
    snap = f"- {actions.status('')}\n- {actions.read_dac('')}"
    cards = search(text)
    context = (f"Message typed at the board: {text}\n\nBoard snapshot, taken just now:\n{snap}\n\n"
               f"Recent chat on the board, oldest first:\n{_history(hist)}\n\n"
               f"Manual cards the board's own search matched to the message:\n{cards}")
    context = red(context)
    turns = min(len(hist), 6)
    say(f"  [cloud] asking {label} with: status, DAC, last {turns} turn{'s' * (turns != 1)}, "
        f"{len(cards.splitlines())} manual cards")
    if os.environ.get("CORAL_CLOUD_DRY"):
        return "(dry run, nothing sent)\n" + context
    key = _key()
    if not key:
        return f"The cloud route has no API key. Put one in {KEY_FILE} (chmod 600) or set ANTHROPIC_API_KEY."
    try:
        sdk = _sdk()
    except ImportError:
        return f"The cloud route needs the anthropic SDK in {LIB}."
    client = sdk.Anthropic(api_key=key, timeout=120.0, max_retries=2)
    messages = [{"role": "user", "content": context}]
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    log = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "message": text, "sent": context, "steps": []}
    use = dict(i=0, o=0, cw=0, cr=0); cost = 0.0; calls = 0; reply = ""; served = model
    try:
        while True:
            calls += 1
            resp = client.beta.messages.create(
                model=model, max_tokens=16000, system=system, tools=TOOLS, messages=messages,
                thinking={"type": "adaptive"}, output_config={"effort": effort},
                tool_choice={"type": "none"} if calls >= MAX_CALLS else {"type": "auto"},
                cache_control={"type": "ephemeral"}, betas=[FALLBACK_BETA], fallbacks="default")
            u = resp.usage; served = resp.model or model
            i, o = u.input_tokens or 0, u.output_tokens or 0
            cw, cr = u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0
            for k, n in zip("i o cw cr".split(), (i, o, cw, cr)):
                use[k] += n
            p = PRICE.get(served, PRICE[model]); cost += (i * p[0] + o * p[1] + cw * p[2] + cr * p[3]) / 1e6
            if resp.stop_reason == "refusal":
                cat = getattr(getattr(resp, "stop_details", None), "category", None)
                reply = f"The cloud model declined this request ({cat or 'no category given'})."
                break
            content = list(resp.content)
            fb = max((j for j, b in enumerate(content) if b.type == "fallback"), default=-1)
            # after a fallback, echo only text and fallback blocks from before the switch point
            echo = [b for j, b in enumerate(content) if j > fb or b.type in ("text", "fallback")] if fb >= 0 else content
            live = content[fb + 1:]
            texts = [b.text for b in live if b.type == "text" and b.text.strip()]
            uses = [b for b in live if b.type == "tool_use"]
            if resp.stop_reason == "tool_use" and uses:
                for t in texts:
                    say("  [cloud] " + " ".join(t.split())[:150])
                messages.append({"role": "assistant", "content": echo})
                results = []
                for b in uses:
                    say(f"  [cloud] {b.name} {json.dumps(b.input)}" if b.input else f"  [cloud] {b.name}")
                    try:
                        out, err = _run_tool(b.name, b.input, search, confirm)
                    except Exception as e:  # a failing tool goes back to the model as an error
                        out, err = f"{type(e).__name__}: {e}", True
                    out = red(out)
                    log["steps"].append({"tool": b.name, "input": b.input, "result": out, "error": err})
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, **({"is_error": True} if err else {})})
                messages.append({"role": "user", "content": results})
                continue
            reply = "\n".join(texts).strip() or "(the cloud sent no text)"
            if resp.stop_reason == "max_tokens":
                reply += "\n(cut off: the reply hit its length limit)"
            break
    except KeyboardInterrupt:
        reply = "Cancelled."
    except sdk.AuthenticationError:
        reply = "The cloud rejected the API key."
    except sdk.PermissionDeniedError as e:
        reply = f"The API key isn't allowed to do that: {e.message}"
    except sdk.RateLimitError:
        reply = "The cloud is rate-limiting this key. Try again in a minute."
    except sdk.BadRequestError as e:
        reply = f"The cloud rejected the request: {e.message}"
    except sdk.APIStatusError as e:
        reply = f"The cloud returned an error ({e.status_code}): {e.message}"
    except sdk.APIConnectionError:
        reply = "Couldn't reach the cloud. Is the board online?"
    dt = time.perf_counter() - t0
    short = served.replace("claude-", "").replace("-5-5", "-5.5")
    stats = (f"  [cloud {short} | {calls} call{'s' * (calls != 1)}, {len(log['steps'])} tool{'s' * (len(log['steps']) != 1)} | "
             f"in {(use['i'] + use['cw'] + use['cr']) / 1000:.1f}k ({use['cr'] / 1000:.1f}k cached), out {use['o'] / 1000:.1f}k | "
             f"${cost:.3f} | {dt:.0f} s]")
    log.update(reply=reply, served_by=served, calls=calls, usage=use, cost_usd=round(cost, 5), secs=round(dt, 1),
               redactions=red.hits)
    with open(LOG, "a") as f:
        f.write(json.dumps(log) + "\n")
    return reply + "\n" + stats
