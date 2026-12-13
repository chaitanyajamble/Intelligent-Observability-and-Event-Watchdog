"""One-step launcher: sets up dependencies, then starts the API and the dashboard.

Ctrl+C stops both. Keep this file free of new-version syntax so that an old
Python can still print the "please upgrade" message.
"""
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "backend" / "requirements.txt"
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
IMPORT_CHECK = ("import fastapi, uvicorn, streamlit, sqlalchemy, pandas, plotly, "
                "pydantic, multipart, dotenv, requests")


def say(message):
    print("[watchdog] " + message, flush=True)


def works(python, code):
    try:
        return subprocess.call([str(python), "-c", code], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL) == 0
    except OSError:
        return False


def ready_python():
    """Return an interpreter that has every dependency, installing them if needed."""
    if works(sys.executable, IMPORT_CHECK):
        return sys.executable

    stamp = VENV / "requirements.sha256"
    wanted = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    if not works(VENV_PYTHON, "import pip"):  # missing, half-built, or copied from another PC
        say("Creating a private environment in .venv ...")
        shutil.rmtree(str(VENV), ignore_errors=True)
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    installed = stamp.read_text() if stamp.exists() else ""
    if installed != wanted or not works(VENV_PYTHON, IMPORT_CHECK):
        say("Installing dependencies. The first time needs internet and a few minutes ...")
        subprocess.check_call([str(VENV_PYTHON), "-m", "pip", "install",
                               "--disable-pip-version-check", "-r", str(REQUIREMENTS)])
        stamp.write_text(wanted)
    return str(VENV_PYTHON)


def free_port(first):
    for port in range(first, first + 20):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port between %d and %d." % (first, first + 19))


def api_is_up(url):
    # An empty ProxyHandler stops a system or office proxy from intercepting local calls.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url + "/health", timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def serve(python):
    port = free_port(8000)
    if port != 8000:
        say("Port 8000 is busy, so the API will use port %d." % port)
    url = "http://127.0.0.1:%d" % port
    env = dict(os.environ, API_BASE_URL=url)
    say("Starting the API at %s ..." % url)
    processes = [subprocess.Popen(
        [python, "-m", "uvicorn", "backend.main:app", "--port", str(port)], cwd=str(ROOT), env=env)]
    try:
        deadline = time.time() + 90  # first start can be slow while antivirus scans new files
        while not api_is_up(url):
            if processes[0].poll() is not None:
                say("The API stopped during startup. The error is printed above.")
                return 1
            if time.time() > deadline:
                say("The API did not respond within 90 seconds.")
                return 1
            time.sleep(0.5)
        say("API is up. Starting the dashboard. If no browser opens, visit the URL shown below.")
        processes.append(subprocess.Popen(
            [python, "-m", "streamlit", "run", "frontend/dashboard.py"], cwd=str(ROOT), env=env))
        while all(p.poll() is None for p in processes):
            time.sleep(1)
        say("A server stopped unexpectedly. The error is printed above.")
        return 1
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()


def main():
    if sys.version_info < (3, 11):
        say("Python 3.11 or newer is required. This is Python %d.%d." % sys.version_info[:2])
        say("Install it from https://www.python.org/downloads/ and run this again.")
        return 1
    if not REQUIREMENTS.exists() or not (ROOT / "frontend" / "dashboard.py").exists():
        say("Project files are missing. Extract the whole zip, then run from the extracted folder.")
        return 1
    try:
        return serve(ready_python())
    except KeyboardInterrupt:
        say("Stopped.")
        return 0
    except subprocess.CalledProcessError:
        say("Setup failed. Copy the messages above and send them for a fix.")
        return 1
    except Exception as exc:
        say("Could not start: %s: %s" % (type(exc).__name__, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
