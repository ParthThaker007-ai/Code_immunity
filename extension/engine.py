"""CodeImmunity engine. VS Code se JSON lines par baat karta hai."""
import ast, hashlib, json, math, os, pathlib, re, subprocess, sys, tempfile, time, urllib.request

HOST = os.getenv("OLLAMA_HOST_URL", "http://localhost:11434")
MODEL = os.getenv("MODEL") or "qwen2.5-coder:7b"
IMAGE = "codeimmunity-sandbox"
SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".codeimmunity"}

def emit(type, **data):
    print(json.dumps({"type": type, **data}), flush=True)

def log(text):
    emit("log", text=text)

def read():
    return json.loads(sys.stdin.readline() or '{"action":"reject"}')

def http(path, body=None):
    req = urllib.request.Request(HOST + path, json.dumps(body).encode() if body else None,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)

REASONER = os.getenv("REASONER") or MODEL

def ask(role, prompt, key, model=None):
    out = http("/api/chat", {
        "model": model or MODEL, "stream": False, "format": "json",
        "options": {"temperature": 0.1, "num_ctx": 8192},
        "messages": [{"role": "system", "content": f'You are the {role} agent. Reply only as JSON: {{"{key}": "<string>"}}'},
                     {"role": "user", "content": prompt}]})
    return str(json.loads(out["message"]["content"])[key])

def mask(text):
    return re.sub(r"(?i)(api[_-]?key|token|password|secret)(\s*[=:]\s*)\S+", r"\1\2***", text)

def functions(source):
    return [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]

def files(root):
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for n in names:
            if n.endswith(".py"):
                yield pathlib.Path(d) / n

def locate(root, req):
    """Stack trace ki aakhri workspace wali line, warna cursor wali jagah."""
    spots = [(f, int(l)) for f, l in re.findall(r'File "(.+?)", line (\d+)', req.get("trace", ""))]
    if req.get("file"):
        spots.insert(0, (req["file"], req["line"]))
    for file, line in reversed(spots):
        path = (root / file).resolve()
        if path.is_file() and path.is_relative_to(root) and path.stem.isidentifier() and not path.stem.startswith("test_"):
            for n in functions(path.read_text(encoding="utf-8")):
                if n.lineno <= line <= n.end_lineno:
                    return path, n.name
    raise ValueError("Workspace mein top-level function nahi mila")

def related(root, report, code):
    """Codebase RAG: milte-julte functions, file:line ke saath."""
    chunks = []
    for f in files(root):
        try:
            text = f.read_text(encoding="utf-8")
            for n in functions(text):
                src = ast.get_source_segment(text, n)
                if src != code:
                    chunks.append((f"{f.relative_to(root).as_posix()}:{n.lineno}", src[:1500]))
        except (SyntaxError, UnicodeError):
            continue
    if not chunks:
        return []
    try:
        q, *vecs = http("/api/embed", {"model": "nomic-embed-text",
                                       "input": [report + code] + [c[1] for c in chunks[:200]]})["embeddings"]
    except OSError:
        log("Embedding model nahi mila, RAG skip")
        return []
    score = lambda v: sum(a * b for a, b in zip(q, v)) / (math.hypot(*q) * math.hypot(*v) or 1)
    return [c for _, c in sorted(zip(vecs, chunks), key=lambda x: score(x[0]), reverse=True)[:3]]

def run_test(filename, source, test):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d)
        p.chmod(0o755)
        (p / filename).write_text(source, encoding="utf-8")
        (p / "test_ab.py").write_text(test, encoding="utf-8")
        r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--memory", "512m",
                            "-v", f"{d}:/work:ro", "-w", "/work", IMAGE, "timeout", "60",
                            "python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_ab.py"],
                           capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode >= 125:
            raise RuntimeError("Sandbox error: " + r.stderr)
        return r.returncode, r.stdout[-1500:]

def replace(source, name, new_code):
    new = next((n for n in functions(new_code) if n.name == name), None)
    if not new:
        raise ValueError("fix mein function nahi hai")
    old = next(n for n in functions(source) if n.name == name)
    lines = source.splitlines()
    lines[old.lineno - 1:old.end_lineno] = ast.get_source_segment(new_code, new).splitlines()
    return "\n".join(lines) + "\n"

def immunize(root):
    req = read()
    path, name = locate(root, req)
    source = path.read_text(encoding="utf-8")
    code = ast.get_source_segment(source, next(n for n in functions(source) if n.name == name))
    report = mask((req.get("report", "") + "\n" + req.get("trace", "")).strip())
    log(f"Detector: {path.name} ka function {name}")
    refs = related(root, report, code)
    log("Sources: " + (", ".join(r[0] for r in refs) or "koi nahi"))
    context = f"Incident: {report}\nCode:\n{code}\nRelated code:\n{refs}\n"
    cause = ask("Investigator", context + "Root cause in one sentence.", "cause")
    log("Root cause: " + cause)

    test, fixed, note = None, None, ""
    no_raise = "raise" not in report.lower()
    if no_raise:
        context += "Rule: the function must RETURN a sensible value for the failing input. Raising any exception is not a fix.\n"
    for attempt in range(1, 4):
        if test is None:
            cand = ask("Antibody Maker", context + f"Write a pytest file using 'from {path.stem} import {name}' "
                       f"asserting the EXPECTED behaviour. {note}", "test")
            rc, out = run_test(path.name, source, cand)
            if no_raise and "raises(" in cand:
                note = "Do not use pytest.raises. Assert a returned value."
                log(f"Try {attempt}: test error ko sahi maan raha tha, reject kiya")
                continue
            if rc != 1:
                note = "Your test did not fail on the buggy code: " + out
                log(f"Try {attempt}: bug reproduce nahi hua\n{out}")
                continue
            test = cand
        try:
            cand = replace(source, name, ask("Fixer", context + f"Test:\n{test}\nReturn corrected function {name} only. {note}", "code"))
        except (SyntaxError, ValueError) as e:
            note = f"Invalid fix: {e}"
            continue
        rc, out = run_test(path.name, cand, test)
        if rc == 0:
            fixed = cand
            break
        note = "Your fix failed: " + out
        log(f"Try {attempt}: fix fail\n{out}")
    if not fixed:
        return emit("done", result="Confirm nahi hua")

    store = root / ".codeimmunity"
    rel = path.relative_to(root).as_posix()
    antibody = store / "tests" / (rel[:-3].replace("/", "__") + f"__{name}.py")
    while True:
        warning = ""
        if antibody.exists():
            old = antibody.read_text(encoding="utf-8").split("\n", 1)[1]
            if run_test(path.name, fixed, old)[0] != 0:
                warning = "WARNING: ye fix purana antibody todta hai"
        emit("review", file=str(path), before=source, after=fixed, test=test, warning=warning, cause=cause)
        answer = read()
        if answer["action"] == "rerun":
            new = answer["test"]
            before, after = run_test(path.name, source, new)[0], run_test(path.name, fixed, new)
            if before == 1 and after[0] == 0:
                test = new
                log("Edited test: purane code par FAIL, naye par PASS")
            else:
                log(f"Edited test proof nahi hai (purana={before}, naya={after[0]}). Pehla test hi rahega.\n{after[1]}")
            continue
        break
    if answer["action"] != "approve":
        return emit("done", result="Rejected")
    if warning:
        return emit("done", result="Approve nahi ho sakta: purana antibody toot raha hai")
    if path.read_text(encoding="utf-8") != source:
        return emit("done", result="File beech mein badal gayi, dobara chalao")
    antibody.parent.mkdir(parents=True, exist_ok=True)
    (store / "undo.json").write_text(json.dumps({
        "file": rel, "before": source, "after": fixed, "test": antibody.name,
        "old_test": antibody.read_text(encoding="utf-8") if antibody.exists() else None}), encoding="utf-8")
    path.write_text(fixed, encoding="utf-8")
    antibody.write_text(f"# target: {rel}\n{test}", encoding="utf-8")
    with open(store / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%F %T"), "file": rel, "function": name, "cause": cause,
                            "sources": [r[0] for r in refs]}) + "\n")
    emit("done", result="Immunized", files=[str(path), str(antibody)])

SMOKE = 'import runpy\n\ndef test_runs():\n    runpy.run_path("{}", run_name="__main__")\n'

def fingerprint(node):
    return hashlib.sha256(ast.dump(node).encode()).hexdigest()

def outside(source):
    return [ast.dump(n) for n in ast.parse(source).body if not isinstance(n, ast.FunctionDef)]

def solve(root):
    req = read()
    path = pathlib.Path(req["file"]).resolve()
    if not path.is_relative_to(root) or not path.stem.isidentifier():
        return emit("done", result="Ye file workspace ki Python file honi chahiye")
    source = path.read_text(encoding="utf-8")
    test = SMOKE.format(path.name)
    rc, error = run_test(path.name, source, test)
    if rc == 0:
        return emit("done", result="Sandbox mein error nahi aaya. File save ki hai?")
    log("Error reproduce hua:\n" + error)
    store = root / ".codeimmunity"
    book = store / "memory.json"
    known = json.loads(book.read_text(encoding="utf-8")) if book.exists() else {}
    after, cause, remembered = source, "", False
    for n in functions(source):
        hit = known.get(fingerprint(n))
        if hit:
            after, cause, remembered = replace(after, n.name, hit["code"]), hit["cause"], True
    if remembered and run_test(path.name, after, test)[0] != 0:
        after, remembered = source, False
    if not remembered:
        note, after = "", None
        module_error = not any(n.lineno <= int(l) <= n.end_lineno for n in functions(source)
                               for l in re.findall(r"(?:test_ab|" + re.escape(path.stem) + r")\.py\D+(\d+)", error)[-1:])
        for attempt in range(1, 4):
            log(f"Reasoning agent: try {attempt}")
            try:
                cand = ask("Reasoning debugger", f"File {path.name}:\n{source}\nError:\n{error}\n"
                           "Think step by step about the root cause. Fix it inside the functions and return the COMPLETE "
                           f"corrected file. Do not delete calls or hide errors with try/except. {note}", "code", REASONER)
                if not module_error and outside(cand) != outside(source):
                    note = "You changed code outside the functions. Do not."
                    log(note)
                    continue
                if cand.count("except") > source.count("except"):
                    note = "Do not add except blocks."
                    log(note)
                    continue
                rc, out = run_test(path.name, cand, test)
            except (SyntaxError, ValueError, KeyError) as e:
                note = f"Invalid answer: {e}"
                log(note)
                continue
            if rc == 0:
                after = cand.rstrip() + "\n"
                break
            note = "Your last fix still failed:\n" + out
            log(note)
        if after is None:
            return emit("done", result="3 try mein solve nahi hua. Output dekho.")
        try:
            cause = ask("Investigator", f"Error:\n{error}\nFixed file:\n{after}\nRoot cause in one sentence.", "cause", REASONER)
        except (ValueError, KeyError):
            cause = error.strip().splitlines()[-1]
        emit("review", file=str(path), before=source, after=after, test=test, warning="", cause=cause)
        answer = read()
        while answer["action"] == "rerun":
            emit("review", file=str(path), before=source, after=after, test=test, warning="", cause=cause)
            answer = read()
        if answer["action"] != "approve":
            return emit("done", result="Rejected")
    if path.read_text(encoding="utf-8") != source:
        return emit("done", result="File beech mein badal gayi, dobara chalao")
    new = {n.name: n for n in functions(after)}
    for n in functions(source):
        m = new.get(n.name)
        if m and fingerprint(m) != fingerprint(n):
            known[fingerprint(n)] = {"code": ast.get_source_segment(after, m), "cause": cause}
    rel = path.relative_to(root).as_posix()
    antibody = store / "tests" / (rel[:-3].replace("/", "__") + "__solve.py")
    antibody.parent.mkdir(parents=True, exist_ok=True)
    (store / "undo.json").write_text(json.dumps({
        "file": rel, "before": source, "after": after, "test": antibody.name,
        "old_test": antibody.read_text(encoding="utf-8") if antibody.exists() else None}), encoding="utf-8")
    path.write_text(after, encoding="utf-8")
    antibody.write_text(f"# target: {rel}\n{test}", encoding="utf-8")
    book.write_text(json.dumps(known), encoding="utf-8")
    with open(store / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%F %T"), "file": rel, "function": "solve", "cause": cause,
                            "sources": ["memory"] if remembered else []}) + "\n")
    emit("done", result="Yaad tha, fix apply kar diya" if remembered else "Solve aur immunize ho gaya",
         files=[str(path), str(antibody)])

def gate(root, only=None):
    total = blocked = 0
    bad = None
    for t in sorted((root / ".codeimmunity" / "tests").glob("*.py")):
        head, test = t.read_text(encoding="utf-8").split("\n", 1)
        target = root / head.removeprefix("# target: ")
        if only and target.resolve() != pathlib.Path(only).resolve():
            continue
        total += 1
        rc, out = run_test(target.name, target.read_text(encoding="utf-8"), test) if target.is_file() else (2, "file nahi mili")
        blocked += rc != 0
        if rc and target.is_file():
            func = t.stem.split("__")[-1]
            line = next((n.lineno for n in functions(target.read_text(encoding="utf-8")) if n.name == func), None)
            if line:
                bad = {"file": str(target), "line": line, "name": func,
                       "report": f"Purana bug wapas aaya. Ye test pass hona chahiye:\n{test}"}
        log(f"{t.name}: " + ("PASS" if rc == 0 else "BLOCKED\n" + out))
    emit("done", result=f"{total} antibodies, {blocked} blocked", blocked=blocked, bad=bad)
    return blocked

def undo(root):
    f = root / ".codeimmunity" / "undo.json"
    if not f.exists():
        return emit("done", result="Undo karne ko kuch nahi")
    u = json.loads(f.read_text(encoding="utf-8"))
    path = root / u["file"]
    if path.read_text(encoding="utf-8") != u["after"]:
        return emit("done", result="File baad mein badli hai, undo nahi kiya")
    path.write_text(u["before"], encoding="utf-8")
    test = root / ".codeimmunity" / "tests" / u["test"]
    if u["old_test"] is None:
        test.unlink(missing_ok=True)
    else:
        test.write_text(u["old_test"], encoding="utf-8")
    f.unlink()
    emit("done", result="Undo ho gaya", files=[str(path)])

def health(root):
    ok = lambda *c: subprocess.run(c, capture_output=True).returncode == 0
    problems = []
    try:
        if not ok("docker", "info"):
            problems.append("Docker chalu nahi")
        elif not ok("docker", "image", "inspect", IMAGE):
            problems.append("Sandbox image nahi: 'CodeImmunity: Setup' chalao")
    except FileNotFoundError:
        problems.append("Docker install nahi")
    try:
        if not any(m["name"].startswith(MODEL) for m in http("/api/tags")["models"]):
            problems.append(f"Model nahi: ollama pull {MODEL}")
    except OSError:
        problems.append("Ollama chalu nahi")
    emit("done", result=", ".join(problems) or "Ready", ok=not problems)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    cmd, root = sys.argv[1], pathlib.Path(sys.argv[2]).resolve()
    try:
        code = {"run": immunize, "gate": gate, "solve": solve, "undo": undo, "health": health}[cmd](root, *sys.argv[3:])
        sys.exit(1 if cmd == "gate" and code else 0)
    except Exception as e:
        emit("done", result=f"Error: {e}")
        sys.exit(1)
