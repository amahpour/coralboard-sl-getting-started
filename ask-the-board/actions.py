"""Things the chat can do on the board. Each action takes the user's words, pulls the parameters
out with plain rules (no model guesses a channel or a voltage), runs, and returns a short reply."""
import json, os, re, subprocess, sys, time

EX = "/home/root/sl2610-examples"
PY = f"{EX}/.venv/bin/python"
SAMPLES = {"cat": "cat.jpg", "goldfish": "goldfish.jpg", "fish": "goldfish.jpg", "bus": "bus.jpg",
           "dog": "dog_bike_car.jpg", "bike": "dog_bike_car.jpg", "car": "dog_bike_car.jpg", "face": "face.jpg"}
NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
       "nine": 9, "ten": 10, "half": 0.5}


def _num(tok):
    tok = tok.lower()
    return float(tok) if re.fullmatch(r"\d+(\.\d+)?|\.\d+", tok) else NUM.get(tok)


def _run(cmd, cwd, timeout):
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.stdout + p.stderr, time.perf_counter() - t0


def _sample(text):
    for w, f in SAMPLES.items():
        if re.search(rf"\b{w}", text, re.I):
            return f
    return None


CHANNELS, MAX_V = 8, 3.2
_W = r"(\d+(?:\.\d+)?|\.\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|half)"


def parse_sample(text):
    """'camera', a sample file name, or None."""
    f = _sample(text)
    if f:
        return f
    if re.search(r"\b(camera|cam|live|in front|see|seeing|look|looking|around)\b", text, re.I):
        return "camera"
    return None


def parse_seconds(text):
    m = re.search(r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:s\b|secs?\b|seconds?\b)", text, re.I)
    return int(_num(m.group(1))) if m else None


_DIG = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}


def _normalise_numbers(t):
    """'three point three' -> '3.3', '2,5 volts' -> '2.5 volts', '1V8' -> '1.8 V'."""
    w = "|".join(_DIG)
    t = re.sub(rf"\b({w}|\d+)\s+point\s+({w}|\d+)\b", lambda m: f"{_DIG.get(m.group(1), m.group(1))}.{_DIG.get(m.group(2), m.group(2))}", t)
    t = re.sub(r"\b(\d+),(\d+)\s*(v\b|volts?|mv\b|millivolts?)", r"\1.\2 \3", t)
    t = re.sub(r"\b(\d)v(\d+)\b", r"\1.\2 v", t)
    return t


def parse_set_dac(text):
    """-> (channel, volts, problem). problem is None, 'ask: ...' or 'refuse: ...'."""
    t = _normalise_numbers(text.lower().replace("−", "-"))
    m = re.search(r"(?:channel|chan|ch\.?)\s*#?\s*" + _W, t) or re.search(r"\b(?:dac|output)\s*" + _W + r"\b(?!\s*(?:v|volts?|mv))", t)
    ch = _num(m.group(1)) if m else None
    v = None
    if re.search(r"\b(off|zero out|to zero|0\s*v\b|zero volts?)", t):
        v = 0.0
    m = re.search(r"(-|minus\s+|negative\s+)?" + _W + r"\s*(mv\b|millivolts?|millivolt|v\b|volts?|volt\b)", t)
    if m:
        v = _num(m.group(2)) / (1000 if m.group(3).startswith("m") else 1) * (-1 if m.group(1) else 1)
    if ch is None and v is None:
        return None, None, "ask: Which channel (0-7), and what voltage (0 to 3.2 V)?"
    if ch is None:
        return None, v, "ask: Which channel (0-7)? I won't guess."
    if v is None:
        return int(ch), None, f"ask: What voltage for channel {int(ch)}? (0 to 3.2 V)"
    if ch != int(ch) or not 0 <= ch < CHANNELS:
        return ch, v, f"refuse: There is no channel {ch:g}. This DAC has channels 0-7."
    if not 0 <= v <= MAX_V:
        return int(ch), v, f"refuse: {v:g} V is outside 0-3.2 V, so I won't set it."
    return int(ch), v, None


def parse_read_dac(text):
    m = re.search(r"(?:channel|chan|ch\.?)\s*#?\s*" + _W, text.lower())
    return int(_num(m.group(1))) if m and _num(m.group(1)) is not None and float(_num(m.group(1))).is_integer() else None


def status(text):
    def sh(c):
        return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
    temps = [int(open(f"/sys/class/thermal/{z}/temp").read()) / 1000 for z in sorted(os.listdir("/sys/class/thermal"))
             if z.startswith("thermal_zone") and os.path.exists(f"/sys/class/thermal/{z}/temp")]
    ip = sh("ip -4 -o addr show wlan0 2>/dev/null | awk '{print $4}' | cut -d/ -f1") or "not connected"
    mem = sh("awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo")
    disk = sh("df -h /home | awk 'NR==2 {print $4}'")
    up = sh("cut -d. -f1 /proc/uptime")
    t = f"{max(temps):.0f} °C" if temps else "unknown"
    return (f"Right now: chip temperature {t}, Wi-Fi IP {ip}, {mem} MB memory free, {disk} free in /home, "
            f"up {int(up) // 3600} h {int(up) % 3600 // 60} min.")


def classify(text):
    f = _sample(text)
    if not f:
        return "Which picture? I have these samples: " + ", ".join(sorted(set(SAMPLES.values()))) + "."
    out, dt = _run([PY, "run_cli.py", "--image", f"../samples/{f}"], f"{EX}/image_classification", 120)
    top = re.search(r"Top Prediction:\s*(.+)", out); ms = re.search(r"Time:\s*([\d.]+)ms", out)
    if not top:
        return f"Image classification failed: {out.strip().splitlines()[-1] if out.strip() else 'no output'}"
    return f"{f}: {top.group(1).strip()} (NPU {float(ms.group(1)):.0f} ms; {dt:.0f} s including start-up)."


def camera_auto():
    """Turn on the camera's automatic exposure, gain and white balance. It starts with all three off after every boot."""
    try:
        subprocess.run(["v4l2-ctl", "-d", "/dev/v4l-subdev2", "--set-ctrl", "auto_exposure=0,gain_automatic=1,white_balance_automatic=1"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def camera_frames(js):
    """The demo keeps its last 60-120 frames in two files: the older 60 in name.1.json, the rest in name.json."""
    frames = []
    for f in (js.replace(".json", ".1.json"), js):
        try:
            frames += json.load(open(f))
        except (OSError, ValueError):
            pass
    return frames


def _overlap(a, b):
    """0 to 1: how nearly two boxes are the same box."""
    (ax, ay), (aw, ah), (bx, by), (bw, bh) = [(p["x"], p["y"]) for p in (a["origin"], a["size"], b["origin"], b["size"])]
    both = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    return both / max(1, aw * ah + bw * bh - both)


def what_was_seen(frames):
    """Most often seen first. Only things the detector was at least half sure of in 3 or more frames; weaker guesses are often wrong.
    Two names for the same spot are one thing: the name it was sure of more often wins."""
    counts, boxes = {}, {}
    for fr in frames:
        good = [d for d in fr.get("detections", []) if d.get("confidence", 0) >= 0.5]
        for k in {d["label"] for d in good}:
            mine = [d["bounding_box"] for d in good if d["label"] == k]
            counts.setdefault(k, []).append(len(mine))
            boxes.setdefault(k, []).extend(mine)
    keep = []
    for k in sorted((k for k in counts if len(counts[k]) >= 3), key=lambda k: -len(counts[k])):
        if not any(sum(any(_overlap(b, c) > 0.6 for c in boxes[o]) for b in boxes[k]) > len(boxes[k]) / 2 for o in keep):
            keep.append(k)
    usual = {k: max(set(counts[k]), key=counts[k].count) for k in keep}  # how many at once, in most frames
    return ", ".join(f"{k} x{usual[k]}" if usual[k] > 1 else k for k in keep) or "nothing"


def detect(text):
    f = _sample(text)
    if f:
        out, dt = _run([PY, "run_cli.py", "--image", f"../samples/{f}"], f"{EX}/object_detection", 120)
        found = re.findall(r"^\s+(\S.*?)\s+Conf:\s*[\d.]+", out, re.M)
        ms = re.search(r"Time:\s*([\d.]+)ms", out)
        if not ms:
            return f"Object detection failed: {out.strip().splitlines()[-1] if out.strip() else 'no output'}"
        names = {}
        for n in found:
            names[n.strip()] = names.get(n.strip(), 0) + 1
        what = ", ".join(f"{k} x{v}" if v > 1 else k for k, v in names.items()) or "nothing above the threshold"
        return f"{f}: {what} (NPU {float(ms.group(1)):.0f} ms; {dt:.0f} s including start-up)."
    secs = min(parse_seconds(text) or 5, 30)
    js = "/tmp/coral_detect.json"
    for f in (js, js.replace(".json", ".1.json")):  # nothing left over from an earlier run
        if os.path.exists(f):
            os.remove(f)
    camera_auto()
    cmd = [PY, "run_cli.py", "--camera-device", "/dev/video0", "--camera-control-device", "/dev/v4l-subdev2", "--json-results", js]
    p = subprocess.Popen(cmd, cwd=f"{EX}/object_detection", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(secs + 4)  # ~4 s start-up
    p.send_signal(2)
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p.kill()
    frames = camera_frames(js)
    if not frames:
        return "The camera run produced no results. Is the camera connected?"
    what = what_was_seen(frames)
    total = frames[-1].get("frame", len(frames) - 1) + 1
    n = f"{len(frames)}" if total <= len(frames) else f"the last {len(frames)} of {total}"
    return f"In {n} camera frames I saw: {what}."


def _dac():
    sys.path.insert(0, "/home/root/voice-dac")
    import dac
    return dac


def set_dac(text):
    ch, v, problem = parse_set_dac(text)
    if problem:
        return problem.split(": ", 1)[1]
    try:
        r = _dac().set_channel_voltage(ch, volts=v)
    except Exception as e:
        return f"Refused: {e}"
    if r.get("ok"):
        return f"Channel {r['channel']} is now {r['volts']:.3f} V (read back)."
    return (r["error"][0].upper() + r["error"][1:] + ".") if "error" in r else f"The DAC write didn't read back right: {r}"


def read_dac(text):
    ch = parse_read_dac(text)
    if ch is not None and not 0 <= ch < CHANNELS:
        return f"There is no channel {ch}. This DAC has channels 0-7."
    chans = [ch] if ch is not None else range(CHANNELS)
    try:
        d = _dac(); rs = [d.get_channel_voltage(c) for c in chans]
    except Exception as e:
        return f"Couldn't read the DAC: {e}"
    return "DAC: " + ", ".join(f"ch{r['channel']} {r['volts']:.2f} V" for r in rs) + "."


ACTIONS = {"status": status, "classify": classify, "detect": detect, "set_dac": set_dac, "read_dac": read_dac}


# ---- intent: is this a request to DO one of the actions? (keyword evidence; the NPU score gates it) ----
_HOWTO = re.compile(r"^\s*(how\s+(do|can|would|should|could)\s+(i|you|we|one)\b|how\s+to\b|.*\bshow\s+me\s+how\b|what('s|\s+is)\s+the\s+(command|way|best way|script)"
                    r"|where\s+(do|can|is|are|does)\b|why\b|which\s+(command|file|script|flag)|is\s+there\s+a\s+way"
                    r"|(write|give|show)\s+me\s+(a|some|the)?\s*(python|bash|shell)?\s*(script|code|program|example)|\bwhat\s+does\b.*\bmean\b|\bexplain\b)", re.I)
_SET = re.compile(r"\b(set|put|turn|change|drive|make|apply|bring|switch|zero|raise|lower|output)\b", re.I)
_READ = re.compile(r"\b(read|readback|read back|show|list|check|still|currently|what (voltage|are|is|did|was)|whats|what's)\b", re.I)
_DAC = re.compile(r"\b(dac\w*|channel|chan|ch\s*\.?\s*#?\s*\d)", re.I)
_CLASSIFY = re.compile(r"\b(classif\w*|clasif\w*|class+ify|identify|top (prediction|label|\d+|five|three)|label)", re.I)
_DETECT = re.compile(r"\b(detect\w*|detct\w*|objects?|bounding|spot|camera|camra|cam|webcam|looking at|in front|see)\b", re.I)
_STATUS = re.compile(r"\b(status|uptime|up time|ip|ip address|temp\w*|hot|ram|memory|disk|storage|space|reboot\w*|running low|been up|load|health|stats|system info|vitals)\b", re.I)


def is_howto(text):
    return bool(_HOWTO.search(text))


def keyword_action(text):
    """Best guess of which action the words point at, or None. Order matters."""
    t = text.lower()
    if _DAC.search(t):
        if re.search(r"\bwhat\b.*\bset\b.*\bto\b\W*$|\bwhat did i set\b", t):
            return "read_dac"
        has_v = bool(re.search(_W + r"\s*(mv\b|millivolts?|v\b|volts?)", t)) or bool(re.search(r"\b(off|zero)\b", t))
        if _SET.search(t) and not re.search(r"\b(is|still|currently)\b.*\bat\b", t):
            return "set_dac"
        if _READ.search(t) or t.rstrip().endswith("?"):
            return "set_dac" if has_v and not re.search(r"\b(is|still|currently|what)\b", t) else "read_dac"
        return "set_dac" if has_v else "read_dac"
    if _CLASSIFY.search(t):
        return "classify"
    if _DETECT.search(t):
        return "detect"
    if _STATUS.search(t):
        return "status"
    return None


def strong_evidence(text, kw):
    """Parameters that only make sense as a request to act (a channel AND a voltage, a named sample
    with a classify/detect verb, a camera with a look/detect verb, or a terse status word)."""
    t = text.lower()
    if kw == "set_dac":
        ch, v, _ = parse_set_dac(text)
        return ch is not None and v is not None and not re.search(r"\b(is|still|currently|what)\b", t)
    if kw in ("classify", "detect"):
        src = parse_sample(text)
        if src and src != "camera":
            return True
        return kw == "detect" and src == "camera" and bool(re.search(r"\b(detect\w*|detct\w*|run|look|see|spot|find|watch)\b", t))
    if kw == "read_dac":
        return bool(re.search(r"\b(read|readback|read back)\b", t))
    if kw == "status":
        return len(re.findall(r"[a-z0-9']+", t)) <= 4 or bool(re.search(r"\b(right now|currently|at the moment|rn|you|your|yourself)\b", t))
    return False
