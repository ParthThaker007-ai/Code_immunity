"""AI ka code sirf yahan chalta hai: Docker, bina network ke."""
import pathlib, subprocess, tempfile

def run_test(source, test_code):
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d)
        p.chmod(0o755)
        (p / "shop.py").write_text(source)
        (p / "test_ab.py").write_text(test_code)
        r = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--memory", "512m",
             "-v", f"{d}:/work:ro", "-w", "/work", "codeimmunity-sandbox",
             "timeout", "60", "python", "-B", "-m", "pytest", "-q",
             "-p", "no:cacheprovider", "test_ab.py"],
            capture_output=True, text=True)
        if r.returncode >= 125:
            raise RuntimeError("Sandbox error: " + r.stderr)
        return r.returncode, r.stdout[-1500:]
