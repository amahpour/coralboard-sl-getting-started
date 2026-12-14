"""A DAC7578 on the Coralboard's Qwiic port (i2c-2), and the tool dispatcher.

One breakout at 0x4C drives channels 0-7. Channels past the last DAC are refused.
For a second breakout, set its ADDR0 pad to another address (0x48 or 0x4A) and
add it to ADDRS; it then drives channels 8-15. Never add 0x47: that is the
DAC7578 broadcast address, so i2cdetect shows it too, but it is the same chip.
VCC = VREF = the Qwiic 3.3 V rail. Writes use command 0011 (write and update channel n).
"""
import subprocess

BUS = 2
ADDRS = (0x4C,)
CHANNELS = 8 * len(ADDRS)
VREF = 3.3
MAX_VOLTS = 3.2  # safety limit: anything above is refused, not clipped


def _i2c(args):
    return subprocess.run(["i2ctransfer", "-y", str(BUS)] + args, check=True, capture_output=True, text=True).stdout


def _where(ch):
    return ADDRS[ch // 8], ch % 8


def write_code(ch, code):
    addr, n = _where(ch)
    _i2c([f"w3@0x{addr:02x}", f"0x{0x30 | n:02x}", f"0x{code >> 4:02x}", f"0x{(code & 15) << 4:02x}"])


def read_code(ch):
    addr, n = _where(ch)
    hi, lo = (int(x, 16) for x in _i2c([f"w1@0x{addr:02x}", f"0x{0x10 | n:02x}", "r2"]).split())
    return (hi << 4) | (lo >> 4)


def set_channel_voltage(channel, volts=None, millivolts=None):
    """Range-checked write, then read back. Returns a result dict."""
    try:
        ch = int(float(channel))
        v = float(volts) if volts is not None else float(millivolts) / 1000.0
    except (TypeError, ValueError):
        return {"ok": False, "error": f"bad arguments channel={channel!r} volts={volts!r}"}
    if not 0 <= ch < CHANNELS:
        return {"ok": False, "error": f"channel {ch} refused: this bench has channels 0-{CHANNELS - 1}"}
    if not 0 <= v <= MAX_VOLTS:
        return {"ok": False, "error": f"{v:.3f} V refused: outside 0-{MAX_VOLTS} V"}
    code = round(v / VREF * 4095)
    write_code(ch, code)
    back = read_code(ch)
    return {"ok": back == code, "channel": ch, "volts": round(back * VREF / 4095, 3), "code": back}


def get_channel_voltage(channel):
    try:
        ch = int(float(channel))
    except (TypeError, ValueError):
        return {"ok": False, "error": f"bad channel {channel!r}"}
    if not 0 <= ch < CHANNELS:
        return {"ok": False, "error": f"channel {ch} refused: this bench has channels 0-{CHANNELS - 1}"}
    code = read_code(ch)
    return {"ok": True, "channel": ch, "volts": round(code * VREF / 4095, 3), "code": code}


TOOLS = {"set_channel_voltage": set_channel_voltage, "get_channel_voltage": get_channel_voltage}


def dispatch(calls):
    results = []
    for name, args in calls:
        fn = TOOLS.get(name)
        try:
            r = fn(**args) if fn else {"ok": False, "error": f"no tool {name}"}
        except TypeError as e:
            r = {"ok": False, "error": f"bad arguments: {e}"}
        results.append({"call": [name, args], **r})
    return results
