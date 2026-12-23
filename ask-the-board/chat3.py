#!/usr/bin/env python3
"""Ask the Coralboard about itself, or ask it to do something (v3).

  1. EmbeddingGemma-2 on the NPU embeds what you typed (~0.4 s).
  2. It is matched against fact cards compiled from the manual, "not covered" cards and
     action cards (cardsearch.py has the rule; the same code is what the evaluator scores).
  3. A fact: the best card's answer, word for word (plus the runner-up when nearly tied).
     Not covered: says so. An action: actions.py runs it on the board and reports back.
  4. A message that starts with "ask the cloud" (or "ask sonnet", "ask opus", "cloud:") goes to
     Claude in the cloud instead, with the board's state and recent chat (cloud.py).

Usage: python chat3.py [--quiet | --explain]
Your own cards: put them in my_cards.jsonl and run "embed.py my_cards.jsonl my_cards.npz".
"""
import argparse
import os
import sys
import threading
import time

import numpy as np

import actions
import cloud
import embed  # NPU embedder (EmbeddingGemma-2, text body S=128)
from cardsearch import CardIndex


def explain(eg, idx, row, ids, v, info, a):
    """--explain: what happened to one message, from the text to the decision."""
    kind = lambda c: {"NONE": "not covered", "ACTION": "action"}.get(c["sec"], "fact")
    print(f"  text     {embed.text_for(row)}")
    print(f"  tokens   {len(ids)} of 128: {' '.join(eg.tokenizer.id_to_token(i) for i in ids)}")
    print(f"  NPU      128 x 512 numbers in, 128 x 768 out, {eg.text[128].last_ms:.0f} ms")
    print(f"  vector   768 numbers: {' '.join(f'{x:+.3f}' for x in v[:6])} ...")
    for i, (s, c, q) in enumerate(idx.closest(v)):
        print(f"  {'closest' if i == 0 else '':<8} {s:.3f} {kind(c)}: {q}")
    if info["why"] == "action":
        rule = f"your words ask for \"{info['card']['action']}\" and its card scores {info['act']:.3f}, close enough: run it"
    elif info["why"] == "low score":
        rule = f"the best score, {info['best']:.3f}, is under {a.gate}: say I don't know"
    elif info["why"] == "not covered":
        rule = f"\"not covered\" {info['none']:.3f} beats the best fact, {info['real']:.3f}, by {a.none_margin} or more: say so"
    else:
        rule = (f"best fact {info['real']:.3f}, best \"not covered\" {info['none']:.3f}" if info["real"] >= info["none"] else
                f"\"not covered\" {info['none']:.3f} leads the best fact, {info['real']:.3f}, but by less than {a.none_margin}")
        rule += ": quote the fact" + (f", and the next one, within {a.delta} of it" if "second" in info else "")
    print(f"  rule     {rule}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", type=float, default=0.74)
    ap.add_argument("--none-margin", type=float, default=0.07)
    ap.add_argument("--delta", type=float, default=0.02)
    ap.add_argument("--act-margin", type=float, default=0.0)
    ap.add_argument("--k-kw", type=float, default=0.02)
    ap.add_argument("--k-strong", type=float, default=0.06)
    ap.add_argument("--actions", default="actions_v2.jsonl:act2")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--explain", action="store_true", help="show how each reply was found")
    a = ap.parse_args()

    t0 = time.perf_counter()
    Z = {}
    for f in ("emb_2.npz", "emb_3.npz", "emb_4.npz", "emb_5.npz", "my_cards.npz"):
        if os.path.exists(f):
            d = np.load(f); Z.update(zip(d["keys"].tolist(), d["emb"]))
    af, ap_ = a.actions.split(":")
    src = [("cards_v2b.jsonl", "card2"), ("boundary_v3.jsonl", "card3"), ("cards_about.jsonl", "card5"), (af, ap_), ("my_cards.jsonl", "my_cards")]
    try:
        idx = CardIndex([s for s in src if os.path.exists(s[0])], Z)
    except KeyError as e:
        sys.exit(f"No numbers for card {e}. After changing my_cards.jsonl, run: embed.py my_cards.jsonl my_cards.npz")
    t1 = time.perf_counter(); eg = embed.load(); load_s = time.perf_counter() - t1
    if a.explain:
        mb = {f: os.path.getsize(os.path.join(embed.MD, f)) / 1e6 for f in ("text_body_s128.vmfb", "token_embeddings.npy")}
        print(f"  NPU      text_body_s128.vmfb, {mb['text_body_s128.vmfb']:.0f} MB, loaded in {load_s:.1f}s")
        print(f"  CPU      token_embeddings.npy, {mb['token_embeddings.npy']:.0f} MB: {eg.lut.shape[1]} numbers for each of {eg.lut.shape[0]:,} tokens")
        print(f"  cards    {len(idx.cards)} cards, {len(idx.D):,} phrasings, {idx.D.shape[1]} numbers each")
    print(f"Ready in {time.perf_counter() - t0:.1f}s. Ask about the Coralboard, or ask it to do something; "
          f"start with \"ask the cloud\" to ask Claude. Ctrl-D quits.", flush=True)
    threading.Thread(target=cloud.preload, daemon=True).start()  # the SDK takes ~10 s to import

    def search(query, k=5):  # the board's own manual search, for the cloud route
        ids, _ = embed.ids_for(eg, {"text": query, "prompt": "query"})
        s = idx.scores(eg.embed_ids(ids))
        top = [i for i in np.argsort(-s) if not (idx.none[i] or idx.act[i])][:k]
        return "\n".join(f"  [{s[i]:.2f}] Q: {idx.cards[i]['q'][0]}  A: {idx.cards[i]['a']}" for i in top)

    def confirm(prompt):
        try:
            return input("  " + prompt).strip().lower() in ("y", "yes")
        except EOFError:
            return False

    hist = []  # recent turns, sent along with cloud requests

    while True:
        try:
            q = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            continue
        if q.lower() in ("quit", "exit", "bye"):
            break
        who = cloud.wants_cloud(q)
        if who:
            try:
                reply = cloud.ask(q, who, hist, search, confirm)
            except Exception as e:  # the cloud route failing must not kill the chat
                reply = f"The cloud route failed: {type(e).__name__}: {e}"
            print(reply)
            hist.append({"you": q, "board": reply.rsplit("\n", 1)[0], "route": f"cloud {who}"})
            continue
        t = time.perf_counter()
        row = {"text": q, "prompt": "query"}
        ids, _ = embed.ids_for(eg, row)
        v = eg.embed_ids(ids)
        reply, info = idx.answer(v, a.gate, a.none_margin, a.delta, a.act_margin, text=q, k_kw=a.k_kw, k_strong=a.k_strong)
        search_s = time.perf_counter() - t
        if a.explain:
            explain(eg, idx, row, ids, v, info, a)
        if info["why"] == "action":
            name = info["card"]["action"]
            t = time.perf_counter()
            try:
                reply = actions.ACTIONS[name](q)
            except Exception as e:  # an action failing must not kill the chat
                reply = f"That didn't work: {type(e).__name__}: {e}"
            print(reply)
            hist.append({"you": q, "board": reply, "route": f"action {name}"})
            if not a.quiet:
                print(f"  [action {name} | match {info['act']:.2f} | search {search_s:.2f}s, run {time.perf_counter() - t:.1f}s]")
            continue
        print(reply)
        hist.append({"you": q, "board": reply, "route": "manual" if info["why"] == "answer" else info["why"]})
        if not a.quiet:
            tag = info["card"]["sec"] if info["why"] == "answer" else info["why"]
            print(f"  [{tag} | best {info['best']:.2f} | search {search_s:.2f}s]")


if __name__ == "__main__":
    main()
