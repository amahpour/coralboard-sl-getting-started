"""FunctionGemma 270M on the CPU (llama.cpp), with the instructions + tools prefix cached.

The instructions and tool schemas are ~340 tokens and identical for every command,
so they are evaluated once and the KV state is snapshotted. Each command then only
pays for its own ~15 tokens: about 0.1 s of prefill instead of 10 s.
n_batch stays at 64: llama-cpp-python keeps n_batch x 262k-vocab float logits, which
is 512 MB at the default of 512 and too much for a 2 GB board.
"""
import re
import time

import numpy as np
import llama_cpp
from jinja2 import Environment
from llama_cpp import Llama

CALL_RE = re.compile(r"<start_function_call>call:(\w+)\{(.*?)\}<end_function_call>", re.S)
ARG_RE = re.compile(r"(\w+):(?:<escape>(.*?)<escape>|([^,}]*))")


def parse_calls(text):
    calls = []
    for name, body in CALL_RE.findall(text):
        calls.append((name, {k: (esc if esc else raw) for k, esc, raw in ARG_RE.findall(body)}))
    return calls


class FunctionGemma:
    def __init__(self, model, system, tools, threads=2, max_tokens=96):
        self.llm = Llama(model, n_ctx=1024, n_threads=threads, n_batch=64, verbose=False)
        self.tmpl = Environment().from_string(self.llm.metadata["tokenizer.chat_template"])
        self.system, self.tools, self.max_tokens = system, tools, max_tokens
        full = self._render("XXXX")
        self.prefix = self.llm.tokenize(full[: full.index("<start_of_turn>user")].encode(), special=True)
        self.llm.reset()
        self.llm.eval(self.prefix)
        self.state = self.llm.save_state()
        self.n_vocab = self.llm.n_vocab()
        self.stop = {self.llm.token_eos()} | {self.llm.tokenize(s.encode(), add_bos=False, special=True)[0]
                                              for s in ("<end_of_turn>", "<start_function_response>")}

    def _render(self, user):
        return self.tmpl.render(bos_token="", add_generation_prompt=True, tools=self.tools,
                                messages=[{"role": "developer", "content": self.system},
                                          {"role": "user", "content": user}])

    def __call__(self, user):
        """Return (calls, raw_text, seconds)."""
        t = time.time()
        toks = self.llm.tokenize(self._render(user).encode(), special=True)
        assert toks[: len(self.prefix)] == self.prefix, "prefix mismatch"
        self.llm.load_state(self.state)
        self.llm.eval(toks[len(self.prefix):])
        out = []
        for _ in range(self.max_tokens):
            logits = np.ctypeslib.as_array(llama_cpp.llama_get_logits_ith(self.llm._ctx.ctx, -1), shape=(self.n_vocab,))
            nxt = int(np.argmax(logits))
            if nxt in self.stop:
                break
            out.append(nxt)
            self.llm.eval([nxt])
        raw = self.llm.detokenize(out, special=True).decode("utf-8", "replace")
        return parse_calls(raw), raw, time.time() - t
