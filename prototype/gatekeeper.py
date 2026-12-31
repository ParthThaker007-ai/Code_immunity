"""Saari antibodies chalao.  Use: python gatekeeper.py [file.py]"""
import pathlib, sys
import sandbox

source = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "shop.py").read_text()
tests = sorted(pathlib.Path("antibodies").glob("test_*.py"))
blocked = 0
for t in tests:
    rc, out = sandbox.run_test(source, t.read_text())
    print(t.name, "PASS" if rc == 0 else "BLOCKED")
    if rc:
        blocked += 1
        print(out)
print(f"{len(tests)} antibodies, {blocked} blocked")
sys.exit(1 if blocked else 0)
