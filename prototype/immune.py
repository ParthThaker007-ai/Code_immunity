"""Ek incident -> verified antibody.  Use: python immune.py INC1"""
import ast, json, pathlib, sys, time
import memory, sandbox
from llm import ask

APP = pathlib.Path("shop.py")
TESTS = pathlib.Path("antibodies")

def audit(event, **data):
    with open("audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%F %T"), "event": event, **data}) + "\n")

def console(test, fix, warning):
    print(f"\n--- TEST ---\n{test}\n--- FIX ---\n{fix}\n{warning}")
    return input("Approve? (y/n): ").strip().lower() in ("y", "yes")

def find(source, name):
    for n in ast.parse(source).body:
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    raise ValueError(f"function {name} nahi mila")

def replace(source, name, new_code):
    """Sirf ek function badlo, baaki file waisi hi rahe."""
    new = ast.get_source_segment(new_code, find(new_code, name))
    old = find(source, name)
    lines = source.splitlines()
    lines[old.lineno - 1:old.end_lineno] = new.splitlines()
    return "\n".join(lines) + "\n"

def immunize(incident, approve=console, tries=3, log=print):
    source, name = APP.read_text(encoding="utf-8"), incident["function"]
    audit("start", incident=incident["id"])
    code = ast.get_source_segment(source, find(source, name))
    report = incident["report"]
    past = [f'{p["report"]} CAUSE: {p["cause"]}' for p in memory.recall(report)]

    cause = ask("Investigator",
                f"Code:\n{code}\nIncident: {report}\nSimilar past: {past}\n"
                "Give the root cause in one sentence.", "cause")
    log(f"Root cause: {cause}")
    audit("root_cause", text=cause)

    test, test_note, fix_note = None, "", ""
    for attempt in range(1, tries + 1):
        if test is None:   # ek baar proof mil gaya to test wahi rehta hai
            candidate = ask("Antibody Maker",
                            f"Incident: {report}\nCode:\n{code}\nWrite a pytest file that does "
                            f"'from shop import {name}' and asserts the EXPECTED behaviour. {test_note}", "test")
            rc, out = sandbox.run_test(source, candidate)
            if rc != 1:   # 1 = test fail hua; baaki sab proof nahi hai
                test_note = f"Your last test did not fail on the buggy code: {out}"
                log(f"Try {attempt}: bug reproduce nahi hua\n{out}")
                continue
            test = candidate
        fix = ask("Fixer",
                  f"Incident: {report}\nCause: {cause}\nCode:\n{code}\nTest:\n{test}\n"
                  f"Return the corrected function {name} only. Handle every case in the "
                  f"incident and test. {fix_note}", "code")
        try:
            fixed = replace(source, name, fix)
        except (SyntaxError, ValueError) as e:
            fix_note = f"Your last fix was invalid: {e}"
            log(f"Try {attempt}: fix invalid")
            continue
        rc, out = sandbox.run_test(fixed, test)
        if rc != 0:
            fix_note = f"Your last fix:\n{fix}\nIt failed the test: {out}"
            log(f"Try {attempt}: fix fail\n{fix}\n{out}")
            continue

        broken = [t.name for t in sorted(TESTS.glob("test_*.py"))
                  if sandbox.run_test(source, t.read_text(encoding="utf-8"))[0] == 0
                  and sandbox.run_test(fixed, t.read_text(encoding="utf-8"))[0] != 0]
        if broken:
            fix_note = f"Your fix broke earlier tests: {broken}"
            log(f"Try {attempt}: purane tests toot gaye {broken}")
            continue

        try:
            variants = ask("Attacker",
                           f"Incident: {report}\nFixed code:\n{fix}\nWrite a pytest file (from shop "
                           f"import {name}) with 3 edge cases of the SAME bug.", "test")
            arc, aout = sandbox.run_test(fixed, variants)
            warning = "" if arc == 0 else "Attacker ka test fail hua, check karo:\n" + aout
        except (KeyError, ValueError) as e:
            warning = f"Attacker test nahi bana paya: {e}"
        log(warning or "Attacker: fix bach gaya")
        audit("proposal", test=test, fix=fix, warning=warning)

        ok = approve(test, fix, warning)
        audit("decision", incident=incident["id"], approved=ok)
        if not ok:
            return "rejected"
        APP.write_text(fixed, encoding="utf-8")
        TESTS.mkdir(exist_ok=True)
        (TESTS / f"test_{incident['id'].lower()}.py").write_text(test, encoding="utf-8")
        memory.remember(incident, cause)
        return "immunized"
    return "confirm nahi hua"

if __name__ == "__main__":
    incidents = {i["id"]: i for i in json.loads(pathlib.Path("incidents.json").read_text())}
    if len(sys.argv) != 2 or sys.argv[1] not in incidents:
        sys.exit("Use: python immune.py INC1 (INC1 se INC8)")
    print(immunize(incidents[sys.argv[1]]))
