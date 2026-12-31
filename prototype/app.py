"""Web dashboard: python app.py  ->  http://127.0.0.1:8000  (sirf isi computer par)"""
import json, pathlib, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import immune, sandbox

PORT = 8000
lock = threading.Lock()
answered = threading.Event()
job = {"busy": False, "id": None, "log": [], "review": None, "result": None}
decision = False

def incidents():
    return json.loads(pathlib.Path("incidents.json").read_text(encoding="utf-8"))

def state():
    done = {p.stem[5:].upper() for p in immune.TESTS.glob("test_*.py")}
    return {"job": job, "incidents": [{**i, "immune": i["id"] in done} for i in incidents()]}

def review(test, fix, warning):
    answered.clear()
    job["review"] = {"test": test, "fix": fix, "warning": warning}
    answered.wait()
    job["review"] = None
    return decision

def gatekeeper():
    source = immune.APP.read_text(encoding="utf-8")
    blocked = 0
    tests = sorted(immune.TESTS.glob("test_*.py"))
    for t in tests:
        rc, out = sandbox.run_test(source, t.read_text(encoding="utf-8"))
        blocked += rc != 0
        job["log"].append(f"{t.name}: " + ("PASS" if rc == 0 else "BLOCKED\n" + out))
    return f"{len(tests)} tests, {blocked} blocked"

def work(task):
    try:
        job["result"] = task()
    except Exception as e:  # UI ko har error dikhna chahiye
        job["result"] = f"Error: {e}. Docker aur Ollama chalu hain?"
    finally:
        job["busy"] = False

def start(label, task):
    with lock:
        if job["busy"]:
            return False
        job.update(busy=True, id=label, log=[], review=None, result=None)
    threading.Thread(target=work, args=(task,), daemon=True).start()
    return True

class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.local():
            return self.send(403, {})
        if self.path == "/":
            return self.send(200, pathlib.Path("ui.html").read_bytes(), "text/html")
        if self.path == "/api/state":
            return self.send(200, state())
        self.send(404, {})

    def do_POST(self):
        global decision
        # Custom header: doosri website aapke browser se ye API nahi chala sakti
        if not self.local() or self.headers.get("X-App") != "codeimmunity":
            return self.send(403, {})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.send(400, {})
        ok = False
        if self.path == "/api/run":
            inc = next((i for i in incidents() if i["id"] == body.get("id")), None)
            ok = bool(inc) and start(inc["id"], lambda: immune.immunize(
                inc, approve=review, log=lambda m: job["log"].append(m)))
        elif self.path == "/api/decide" and job["review"] and not answered.is_set():
            decision = body.get("approve") is True
            answered.set()
            ok = True
        elif self.path == "/api/gate":
            ok = start("Gatekeeper", gatekeeper)
        self.send(200 if ok else 409, {"ok": ok})

    def log_message(self, *args):
        pass

if __name__ == "__main__":
    print(f"Kholo: http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
