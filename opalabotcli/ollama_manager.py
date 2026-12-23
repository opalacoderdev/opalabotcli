import os
import shutil
import subprocess
import json
import threading
import time
import urllib.request
import platform
import re
from .subprocess_utils import utf8_text_kwargs

#: The local Ollama server every helper here talks to.
OLLAMA_LOCAL_URL = "http://127.0.0.1:11434"

#: Ollama's official install commands, as its download page gives them
#: (https://ollama.com/download): a PowerShell script on Windows, a shell script
#: on macOS and Linux.
OLLAMA_INSTALL_PS = "irm https://ollama.com/install.ps1 | iex"
OLLAMA_INSTALL_SH = "curl -fsSL https://ollama.com/install.sh | sh"


class OllamaPullError(RuntimeError):
    """`ollama pull` through the API failed; the message is Ollama's own."""


def find_ollama_executable():
    """Locate the `ollama` executable, or None.

    `PATH` first. An install made by this very process (the quick start) is not
    on the `PATH` it inherited -- the Windows installer updates the user's PATH
    in the registry, which only new processes read -- so the installers' fixed
    locations are checked too. Without that, a successful install read as
    "not installed" until the user opened a new terminal.
    """
    found = shutil.which("ollama")
    if found:
        return found
    system = platform.system()
    candidates = []
    if system == "Windows":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.append(os.path.join(local_app_data, "Programs", "Ollama", "ollama.exe"))
    elif system == "Darwin":
        candidates += [
            "/Applications/Ollama.app/Contents/Resources/ollama",
            "/usr/local/bin/ollama",
            "/opt/homebrew/bin/ollama",
        ]
    else:
        candidates += ["/usr/local/bin/ollama", "/usr/bin/ollama"]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def ollama_install_command():
    """The argv that runs Ollama's official installer on this platform."""
    if platform.system() == "Windows":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", OLLAMA_INSTALL_PS]
    return ["sh", "-c", OLLAMA_INSTALL_SH]


def ollama_server_version(timeout=1.0):
    """The version the local Ollama server reports, or None when it does not answer."""
    try:
        req = urllib.request.Request(f"{OLLAMA_LOCAL_URL}/api/version", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if response.status != 200:
                return None
            data = json.loads(response.read().decode())
            return str(data.get("version") or "") or "unknown"
    except Exception:
        return None


def ensure_ollama_running(timeout=30.0, poll_interval=0.5):
    """Make sure the local Ollama server answers; start `ollama serve` if it does not.

    Returns True once the server answers. The installers normally start it (the
    Windows tray app, the Linux systemd service), but a macOS install or a stopped
    service leaves it down. The server is started detached, because it is a
    machine-wide service other programs use too, not a child of this session.
    """
    if ollama_server_version() is not None:
        return True
    executable = find_ollama_executable()
    if not executable:
        return False
    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if platform.system() == "Windows":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([executable, "serve"], **kwargs)
    except OSError:
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ollama_server_version() is not None:
            return True
        time.sleep(poll_interval)
    return False


def pull_model(model_name, on_progress=None):
    """Download *model_name* through the local server's `/api/pull`, reporting progress.

    ``on_progress(status, completed, total)`` is called for every progress line
    Ollama streams (``completed``/``total`` are byte counts, or None for a step
    without them). Runs in the caller's thread so a Ctrl+C interrupts it. Raises
    ``OllamaPullError`` with Ollama's own message when the pull fails; an already
    downloaded model only has its manifest checked, which takes a moment.
    """
    body = json.dumps({"model": model_name, "stream": True}).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_LOCAL_URL}/api/pull",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(req, timeout=60)
    except Exception as exc:
        raise OllamaPullError(f"Could not reach Ollama to download '{model_name}': {exc}") from exc
    succeeded = False
    with response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("error"):
                raise OllamaPullError(str(event["error"]))
            status = str(event.get("status") or "")
            if on_progress is not None:
                on_progress(status, event.get("completed"), event.get("total"))
            if status == "success":
                succeeded = True
    if not succeeded:
        raise OllamaPullError(f"The download of '{model_name}' ended before Ollama reported success.")


def check_ollama_status():
    """Check if Ollama is installed and running, and get its version."""
    installed = False
    running = False
    version = None
    is_supported = False

    # Check via CLI
    try:
        executable = find_ollama_executable()
        if not executable:
            raise FileNotFoundError("ollama")
        result = subprocess.run([executable, "--version"], capture_output=True, check=True, **utf8_text_kwargs())
        # Usually outputs: "ollama version is 0.3.14" or "ollama version 0.3.14"
        installed = True
        output = result.stdout.strip()
        parts = output.split()
        for p in parts:
            if p[0].isdigit():
                version = p
                break
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass

    # Check if running (port 11434) and fetch exact version
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/version", method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as response:
            if response.status == 200:
                running = True
                installed = True
                data = json.loads(response.read().decode())
                if data and "version" in data:
                    version = data["version"]
    except Exception:
        pass

    # Parse version to check if >= 0.3.5
    if version:
        try:
            match = re.search(r'(\d+)\.(\d+)\.(\d+)', version)
            if match:
                major, minor, patch = map(int, match.groups())
                if major > 0:
                    is_supported = True
                elif major == 0 and minor > 30:
                    is_supported = True
                elif major == 0 and minor == 30 and patch >= 5:
                    is_supported = True
        except Exception:
            pass

    return {
        "installed": installed,
        "running": running,
        "version": version,
        "is_supported": is_supported
    }

def install_ollama_windows():
    """Triggers the Ollama installation script for Windows."""
    if platform.system() != "Windows":
        return {"success": False, "error": "Not running on Windows."}
    
    try:
        subprocess.Popen(["powershell", "-Command", OLLAMA_INSTALL_PS], creationflags=subprocess.CREATE_NEW_CONSOLE)
        return {"success": True, "message": "Installation started in a new PowerShell window."}
    except Exception as e:
        return {"success": False, "error": str(e)}


# Guards `ollama pull` against being started twice for the same tag: the IDE can
# fire several project updates in a row, and each one used to spawn its own
# download thread for the very same model.
_PULL_LOCK = threading.Lock()
_PULLS_IN_FLIGHT: set[str] = set()


def _report(message):
    print(f"[Ollama] {message}")


def list_local_model_names():
    """Return the model tags served by the local Ollama, or None if unreachable.

    None means "unknown" (server down, not installed, malformed answer) and is
    deliberately distinct from an empty set ("reachable, nothing installed"),
    so callers can tell a missing model from a missing server.
    """
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None

    entries = payload.get("models", []) if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return None

    names = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "") or "").strip()
        if not name:
            continue
        names.add(name)
        # Ollama always reports an explicit tag ("gemma4:latest"), while a model
        # id may carry the implicit one ("gemma4"). Register both spellings so
        # an already-installed model is never re-pulled over a naming detail.
        if name.endswith(":latest"):
            names.add(name.rsplit(":", 1)[0])
    return names


def pull_model_in_background(model_name, report=None):
    """Download an Ollama model in a daemon thread, skipping what is already local.

    Returns True when a download thread was started, False when the request was
    rejected up front (blank name, or a pull of the same tag already running).
    The "already installed" check happens inside the thread, because it costs an
    HTTP round-trip that must not block the caller's request handler.
    """
    name = str(model_name or "").strip()
    if not name:
        return False

    log = report or _report

    with _PULL_LOCK:
        if name in _PULLS_IN_FLIGHT:
            return False
        _PULLS_IN_FLIGHT.add(name)

    def _run():
        try:
            local_models = list_local_model_names()
            if local_models is not None and name in local_models:
                return
            log(f"Downloading model '{name}' in the background...")
            result = subprocess.run(
                [find_ollama_executable() or "ollama", "pull", name],
                capture_output=True,
                **utf8_text_kwargs(),
            )
            if result.returncode == 0:
                log(f"Model '{name}' is ready.")
            else:
                detail = (result.stderr or result.stdout or "").strip().splitlines()
                reason = detail[-1] if detail else f"exit code {result.returncode}"
                log(f"Download of model '{name}' failed: {reason}")
        except FileNotFoundError:
            log(f"Cannot download model '{name}': the 'ollama' command was not found.")
        except Exception as e:
            log(f"Download of model '{name}' failed: {type(e).__name__}: {e}")
        finally:
            with _PULL_LOCK:
                _PULLS_IN_FLIGHT.discard(name)

    threading.Thread(target=_run, daemon=True, name=f"ollama-pull-{name}").start()
    return True
