"""The tools FunctionGemma can call, and the instructions it gets with every command.

The model sees these as JSON schemas. It never sees dac.py: it only emits a call
such as set_channel_voltage(channel=0, volts=2.0), and dac.py decides whether the
call is safe before anything touches the I2C bus.
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "set_channel_voltage",
            "description": "Set one bench DAC output channel to a voltage. The output steps immediately; a scope on that channel shows it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel": {"type": "integer", "description": "DAC channel, integer 0-15"},
                    "volts": {"type": "number", "description": "Output voltage in volts, 0 to 3.2"},
                },
                "required": ["channel", "volts"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_channel_voltage",
            "description": "Report the voltage a bench DAC channel is currently set to.",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel": {"type": "integer", "description": "DAC channel, integer 0-15"},
                },
                "required": ["channel"],
            },
        },
    },
]

SYSTEM = (
    "You are a bench lab assistant built into a Coralboard. Your tools: "
    "set_channel_voltage (drive a DAC output channel 0-15 to 0-3.2 volts) and "
    "get_channel_voltage (read one back). "
    "Call a tool whenever the user asks for something a tool covers. "
    "NEVER guess a channel number. If you did not clearly hear which channel, ask "
    "'which channel?' and do not call the tool. Do not default to channel 0. "
    "Millivolts map to volts: '500 millivolts' is 0.5. "
    "If asked for something you have no tool for, say so in one short sentence instead of pretending."
)
