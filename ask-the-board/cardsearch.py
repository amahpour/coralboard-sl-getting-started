"""The card search and the answer rule.
A card's score is its best phrasing (each phrasing embedded with the answer as a document).
Refuse when the best score is under t, or when a "not covered" card beats the best real card
by at least none_margin. Otherwise quote the best real card, plus the runner-up when its score
is within delta of the best (two sentences at most)."""
import json
import numpy as np

REFUSAL = "I don't know. That isn't covered in my manual."


class CardIndex:
    def __init__(self, sources, emb):
        """sources: [(cards.jsonl path, key prefix)], emb: {key: vector}. Cards with sec "NONE" are
        "not covered" cards. A key "<prefix>:<id>:doc:<j>" must exist for every phrasing j."""
        self.cards, rows, owner, self.phrasing = [], [], [], []
        for path, prefix in sources:
            for c in map(json.loads, (l for l in open(path) if l.strip())):
                ci = len(self.cards); self.cards.append(c)
                for j, q in enumerate(c["q"]):
                    rows.append(emb[f"{prefix}:{c['id']}:doc:{j}"]); owner.append(ci); self.phrasing.append(q)
        self.D = np.stack(rows).astype(np.float32); self.owner = np.array(owner)
        self.none = np.array([c["sec"] == "NONE" for c in self.cards])
        self.act = np.array([c["sec"] == "ACTION" for c in self.cards])

    def scores(self, v):
        s = np.full(len(self.cards), -1.0); np.maximum.at(s, self.owner, self.D @ v); return s

    def closest(self, v, k=4):
        """The k best cards for a message: [(score, card, the phrasing that matched)]."""
        s = self.D @ v; best = {}
        for i in np.argsort(-s):
            best.setdefault(self.owner[i], (float(s[i]), self.cards[self.owner[i]], self.phrasing[i]))
            if len(best) == k:
                break
        return list(best.values())

    def answer(self, v, t=0.74, none_margin=0.03, delta=0.0, act_margin=0.0, text=None, k_kw=None, k_strong=None):
        """Returns (reply, info). info["why"] == "action" means: run info["card"]["action"]; reply is None."""
        s = self.scores(v)
        real = np.where(self.none | self.act, -9.0, s); nn = np.where(self.none, s, -9.0)
        if self.act.any() and text is not None and k_kw is not None:
            import actions
            kw = None if actions.is_howto(text) else actions.keyword_action(text)
            if kw is not None:
                cand = [i for i, c in enumerate(self.cards) if c.get("action") == kw]
                a1 = max(cand, key=lambda i: s[i])
                k = k_strong if (k_strong is not None and actions.strong_evidence(text, kw)) else k_kw
                if s[a1] >= max(real.max(), nn.max()) - k:
                    return None, {"why": "action", "card": self.cards[a1], "best": float(s.max()), "act": float(s[a1]), "real": float(real.max())}
            return self._facts(s, real, nn, t, none_margin, delta)
        if self.act.any():
            a1 = int(np.argmax(np.where(self.act, s, -9.0)))
            if s[a1] >= t and s[a1] >= real.max() + act_margin and s[a1] >= nn.max():
                return None, {"why": "action", "card": self.cards[a1], "best": float(s.max()), "act": float(s[a1]), "real": float(real.max())}
        return self._facts(s, real, nn, t, none_margin, delta)

    def _facts(self, s, real, nn, t, none_margin, delta):
        i1, i2 = np.argsort(-real)[:2]; n1 = int(np.argmax(nn))
        info = {"best": float(s.max()), "real": float(s[i1]), "none": float(s[n1]), "card": self.cards[i1], "none_card": self.cards[n1]}
        if s.max() < t:
            return REFUSAL, dict(info, why="low score")
        if s[n1] >= s[i1] + none_margin:
            return self.cards[n1]["a"], dict(info, why="not covered")
        ans = self.cards[i1]["a"]
        if delta > 0 and s[i2] >= s[i1] - delta:
            ans += " " + self.cards[i2]["a"]; info["second"] = self.cards[i2]
        return ans, dict(info, why="answer")
