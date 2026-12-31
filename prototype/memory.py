"""Chhota RAG: purane verified incidents mein se milte-julte nikalo."""
import json, math, pathlib
from llm import embed

FILE = pathlib.Path("memory.jsonl")

def _cos(a, b):
    norm = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0

def recall(report, k=2):
    if not FILE.exists():
        return []
    past = [json.loads(line) for line in FILE.read_text().splitlines()]
    q, *vecs = embed([report] + [p["report"] for p in past])
    ranked = sorted(zip(vecs, past), key=lambda vp: _cos(q, vp[0]), reverse=True)
    return [p for _, p in ranked[:k]]

def remember(incident, cause):
    with FILE.open("a") as f:
        f.write(json.dumps({**incident, "cause": cause}) + "\n")
