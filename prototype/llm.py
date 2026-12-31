import json, os, urllib.request

HOST = os.getenv("OLLAMA_HOST_URL", "http://localhost:11434")
MODEL = os.getenv("MODEL", "qwen2.5-coder:7b")
EMBED = os.getenv("EMBED_MODEL", "nomic-embed-text")

def _post(path, body):
    req = urllib.request.Request(HOST + path, json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)

def ask(role, prompt, key):
    """Model se JSON maango aur ek key ki string value lo."""
    system = f'You are the {role} agent. Reply only as JSON: {{"{key}": "<string>"}}'
    out = _post("/api/chat", {
        "model": MODEL, "stream": False, "format": "json",
        "options": {"temperature": 0.1, "num_ctx": 8192},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": prompt}]})
    return str(json.loads(out["message"]["content"])[key])

def embed(texts):
    return _post("/api/embed", {"model": EMBED, "input": texts})["embeddings"]
