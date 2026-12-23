#!/usr/bin/env python3
"""Embed texts with EmbeddingGemma-2 on the NPU, text body S=128 only (the only text bucket
downloaded).

Usage: python embed.py my_cards.jsonl my_cards.npz

The input is a card file (rows with "q" and "a"), or JSONL rows {"key", "text", "prompt"} where
prompt is a preprocess.PROMPTS name, or {"key", "text", "title"} for a document.
Output .npz: keys, emb [N, 768] float32, ntok, truncated."""
import argparse, json, os, sys, time
sys.path.insert(0, "/home/root/sl2610-examples/app_utils/torq_examples/EmbeddingGemma-2/src")
import numpy as np
import preprocess as pp
import runner as _runner
from runner import EmbeddingGemma2

# Notes for this board (torq-runtime 2.3.1, image scarthgap_6.12_v2.6.1):
# torq-runtime 2.3.1 defaults to the dmabuf device allocator, which needs device-backed inputs
# (image_classification passes device_io=True for this). The EmbeddingGemma-2 demo hands the
# runner plain NumPy arrays, which fails with "failed to writeXram()". Copy inputs to device
# arrays first. Loading the vmfb lazily (mmap) or using the CPU allocator hung the NPU driver.
import time as _time, ml_dtypes as _mld
def _call(self, *inputs):
    if self._impl is None:
        self._load()
    t0 = _time.perf_counter()
    dev = [self._impl.allocate_device_array(np.ascontiguousarray(x.astype(_mld.bfloat16))) for x in inputs]
    o = self._impl.infer(dev)[0]
    out = np.asarray(o.to_host() if hasattr(o, "to_host") else o).astype(np.float32)
    if any(np.any(x) for x in inputs) and (not np.any(out) or not np.all(np.isfinite(out))):
        raise RuntimeError(f"{self.path.name}: NPU returned an all-zero or non-finite output")
    self.last_ms = (_time.perf_counter() - t0) * 1e3
    return out
_runner._Component.__call__ = _call

def _load(self):  # in-memory model + device outputs, as image_classification does
    from torq.runtime import VMFBInferenceRunner
    self._impl = VMFBInferenceRunner(str(self.path), function="main", load_model_to_mem=True, device_outputs=True)
_runner._Component._load = _load

MD = "/home/root/sl2610-examples/models/Synaptics/Google-EmbeddingGemma-2"


def load():
    eg = EmbeddingGemma2(MD, modalities=("text",), warmup=False)
    eg.seq_lens = [128]
    eg.text = {128: eg.text[128]}
    eg.text[128](np.zeros((1, 128, 512), np.float32), np.zeros((1, 1, 1, 128), np.float32))  # map it into the NPU
    return eg


def card_rows(cards, prefix):
    """One document per phrasing: the question together with the card's answer."""
    title = {"NONE": "none", "ACTION": "board action"}
    return [{"key": f"{prefix}:{c['id']}:doc:{j}", "text": f"{q} {c['a']}", "title": title.get(c["sec"], c["sec"])}
            for c in cards for j, q in enumerate(c["q"])]


def text_for(r):
    """What the model reads: the text behind the label EmbeddingGemma expects for a document or a question."""
    if "title" in r:
        return f"title: {r['title'] or 'none'} | text: {r['text']}"
    return pp.PROMPTS[r["prompt"]] + r["text"] if r.get("prompt") else r["text"]


def ids_for(eg, r):
    ids = pp.text_ids(eg.tokenizer, text_for(r), None)
    if len(ids) > 128:
        return ids[:127] + ids[-1:], len(ids)
    return ids, len(ids)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("inp"); ap.add_argument("out")
    ap.add_argument("--prefix", help="start of the keys for a card file (default: the file's name)")
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(a.inp) if l.strip()]
    if "q" in rows[0]:
        rows = card_rows(rows, a.prefix or os.path.basename(a.inp).split(".")[0])
    t = time.perf_counter(); eg = load(); load_s = time.perf_counter() - t
    embs, ntok, trunc, ms = [], [], [], []
    for r in rows:
        ids, n = ids_for(eg, r)
        t = time.perf_counter(); embs.append(eg.embed_ids(ids)); ms.append((time.perf_counter() - t) * 1e3)
        ntok.append(n); trunc.append(n > 128)
    np.savez(a.out, keys=np.array([r["key"] for r in rows]), emb=np.stack(embs).astype(np.float32),
             ntok=np.array(ntok), truncated=np.array(trunc))
    print(f"load {load_s:.1f} s, {len(rows)} texts, median {np.median(ms):.0f} ms, max tokens {max(ntok)}, "
          f"truncated {sum(trunc)}", flush=True)
    eg.close()
