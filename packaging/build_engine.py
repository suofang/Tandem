"""Build the single-file terminal command and Electron sidecar with Nuitka."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parent.parent
    output = root / "build" / "nuitka"
    output.mkdir(parents=True, exist_ok=True)
    executable = "tdm.exe" if os.name == "nt" else "tdm"
    engine = root / "build" / "engine" / executable
    engine.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "nuitka", "--mode=onefile", "--assume-yes-for-downloads",
        "--lto=no", f"--jobs={min(os.cpu_count() or 1, 4)}",
        f"--output-dir={output}", f"--output-filename={executable}",
        "--include-package=tandem", "--include-package=textual.widgets",
        "--include-package-data=textual", "--include-package-data=tandem",
        # Bundle the terminal dependencies as bytecode while compiling Tandem's modules.
        "--noinclude-custom-mode=textual:bytecode", "--noinclude-custom-mode=pygments:bytecode",
        "--noinclude-custom-mode=markdown_it:bytecode",
    ]
    if sys.platform.startswith("linux"):
        cmd.append("--static-libpython=no")
    if os.name == "nt":
        cmd.extend(("--msvc=latest", "--windows-console-mode=force"))

    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env.get("PATH", "")))
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(root), env.get("PYTHONPATH"))))
    env.setdefault("NUITKA_CACHE_DIR", str(root / "build" / "nuitka-cache"))
    subprocess.run([*cmd, "packaging/entrypoint.py"], cwd=root, env=env, check=True)

    built = output / executable
    with tempfile.TemporaryDirectory() as home:
        probe_env = env | {"TDM_HOME": home}
        subprocess.run([built, "--version"], env=probe_env, check=True, timeout=30)
        subprocess.run([built, "--help"], env=probe_env, stdout=subprocess.DEVNULL, check=True, timeout=30)
    subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_client.py", "-v"],
        cwd=root, env=env | {"TDM_TEST_ENGINE": str(built)}, check=True,
    )
    shutil.copy2(built, engine)
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, encoding="ascii",
                                         stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = ""
    engine.with_name("build-info.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")


if __name__ == "__main__":
    main()
