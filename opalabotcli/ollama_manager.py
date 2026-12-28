import hashlib
import os
import shutil
import subprocess
import json
import logging
import tarfile
import tempfile
import threading
import time
import urllib.request
import platform
import re
from .atomic_file import write_text_atomic
from .subprocess_utils import utf8_text_kwargs

logger = logging.getLogger(__name__)

#: The local Ollama server every helper here talks to.
OLLAMA_LOCAL_URL = "http://127.0.0.1:11434"

#: Ollama's official install commands, as its download page gives them
#: (https://ollama.com/download): a PowerShell script on Windows, a shell script
#: on macOS and Linux.
OLLAMA_INSTALL_PS = "irm https://ollama.com/install.ps1 | iex"
OLLAMA_INSTALL_SH = "curl -fsSL https://ollama.com/install.sh | sh"


#: Ollama's releases, where its official installers download from too.
OLLAMA_LATEST_RELEASE_API = "https://api.github.com/repos/ollama/ollama/releases/latest"


class OllamaPullError(RuntimeError):
    """`ollama pull` through the API failed; the message is Ollama's own."""


class OllamaInstallError(RuntimeError):
    """The per-user Ollama install could not be done; the message says why."""


def user_ollama_dir():
    """Where `install_ollama_for_user` puts Ollama: the data folder's ``ollama/``."""
    from .config import get_opalabot_home

    return os.path.join(get_opalabot_home(), "ollama")


def user_ollama_executable():
    return os.path.join(user_ollama_dir(), "bin", "ollama")


def installs_ollama_itself():
    """Whether the quick start installs Ollama itself instead of running Ollama's installer.

    On Linux. Ollama's ``install.sh`` there unpacks a ``.tar.zst`` with the
    ``zstd`` program, which Ubuntu does not install by default (Ollama has
    published only ``.tar.zst`` for Linux since v0.14.0), and it needs ``sudo``.
    The same archive is unpacked here by Python, for this user only. Windows and
    macOS keep Ollama's own installers, which need neither.
    """
    return platform.system() == "Linux"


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
        candidates += ["/usr/local/bin/ollama", "/usr/bin/ollama", user_ollama_executable()]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def ollama_install_command():
    """The argv that runs Ollama's official installer on this platform."""
    if platform.system() == "Windows":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", OLLAMA_INSTALL_PS]
    return ["sh", "-c", OLLAMA_INSTALL_SH]


def _zstd():
    """The zstd module: the standard library's from Python 3.14, else ``backports.zstd``."""
    try:
        from compression import zstd
    except ImportError:
        try:
            from backports import zstd
        except ImportError as exc:
            raise OllamaInstallError(
                "Unpacking Ollama needs zstd support in Python: Python 3.14, or the "
                "backports.zstd package on 3.11 to 3.13 (reinstall opalabotcli to get it)."
            ) from exc
    return zstd


def linux_archive_name(machine=None):
    """The name of Ollama's Linux archive for this processor."""
    value = str(machine or platform.machine()).lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(value)
    if not arch:
        raise OllamaInstallError(f"Ollama publishes no Linux build for this processor ({value}).")
    return f"ollama-linux-{arch}.tar.zst"


def _http_get(url, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": "opalabotcli"})
    return urllib.request.urlopen(request, timeout=timeout)


def latest_linux_release(machine=None, opener=None):
    """``{version, name, url, size, sha256}`` of the newest Linux archive.

    The checksum is the one GitHub records for the release asset, or else the
    release's ``sha256sum.txt``. Without one there is no install: an archive
    that cannot be checked is not unpacked into the user's data folder.
    """
    opener = opener or _http_get
    name = linux_archive_name(machine)
    try:
        with opener(OLLAMA_LATEST_RELEASE_API) as response:
            release = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise OllamaInstallError(f"Could not read Ollama's latest release ({exc}).") from exc
    assets = {str(a.get("name") or ""): a for a in release.get("assets") or [] if isinstance(a, dict)}
    asset = assets.get(name)
    if not asset:
        raise OllamaInstallError(f"Ollama's latest release ({release.get('tag_name')}) has no {name}.")
    digest = str(asset.get("digest") or "")
    sha256 = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
    if not sha256 and "sha256sum.txt" in assets:
        try:
            with opener(assets["sha256sum.txt"]["browser_download_url"]) as response:
                listing = response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            raise OllamaInstallError(f"Could not read the checksums of Ollama's release ({exc}).") from exc
        for line in listing.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].lstrip("*").removeprefix("./") == name:
                sha256 = parts[0].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise OllamaInstallError(f"Ollama's release publishes no SHA-256 checksum for {name}; not installing it.")
    return {
        "version": str(release.get("tag_name") or "").lstrip("v"),
        "name": name,
        "url": str(asset.get("browser_download_url") or ""),
        "size": int(asset.get("size") or 0),
        "sha256": sha256,
    }


#: Unpacked size over archive size, measured on v0.40.25 for amd64 (1.76 GB to
#: 2.6 GB), with a margin. The archive itself is streamed, never stored.
_UNPACKED_TO_ARCHIVE_RATIO = 1.7


class _HashingReader:
    """A read-only stream that hashes and counts what passes through it."""

    def __init__(self, raw, on_progress=None, total=0):
        self._raw = raw
        self._on_progress = on_progress
        self._total = total
        self.read_bytes = 0
        self.sha256 = hashlib.sha256()

    def readable(self):
        return True

    def read(self, size=-1):
        data = self._raw.read(size if size and size > 0 else 1 << 20)
        if data:
            self.sha256.update(data)
            self.read_bytes += len(data)
            if self._on_progress:
                self._on_progress(self.read_bytes, self._total)
        return data

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def drain(self):
        while self.read(1 << 20):
            pass


def install_ollama_for_user(release=None, on_progress=None, opener=None):
    """Download Ollama's Linux archive and unpack it into `user_ollama_dir`.

    No administrator rights and no program besides Python: the archive is
    streamed through Python's zstd decompressor into ``tarfile`` (with the
    ``data`` filter, so no entry lands outside the folder). It is unpacked into
    a staging folder next to the target, and moved into place only once the
    download's SHA-256 matches the release's; an earlier install there is
    replaced. There is no system service: `ensure_ollama_running` starts the
    server when a turn needs it. Returns the executable's path.
    """
    zstd = _zstd()
    if not hasattr(tarfile, "data_filter"):
        raise OllamaInstallError("Unpacking Ollama safely needs Python 3.11.4 or later (tarfile filters).")
    opener = opener or _http_get
    release = release or latest_linux_release(opener=opener)
    target = user_ollama_dir()
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    needed = int((release.get("size") or 0) * _UNPACKED_TO_ARCHIVE_RATIO)
    free = shutil.disk_usage(parent).free
    if needed and free < needed:
        raise OllamaInstallError(
            f"Ollama needs about {needed / 1e9:.1f} GB in {parent}, which has {free / 1e9:.1f} GB free."
        )
    staging = tempfile.mkdtemp(prefix=".ollama-install-", dir=parent)
    try:
        try:
            with opener(release["url"], timeout=120) as response:
                reader = _HashingReader(response, on_progress, release.get("size") or 0)
                with zstd.ZstdFile(reader) as unpacked, tarfile.open(fileobj=unpacked, mode="r|") as archive:
                    archive.extractall(staging, filter="data")
                reader.drain()
        except (OSError, tarfile.TarError, zstd.ZstdError, EOFError) as exc:
            raise OllamaInstallError(f"Could not download and unpack {release['name']}: {exc}") from exc
        if reader.sha256.hexdigest() != release["sha256"]:
            raise OllamaInstallError(
                f"The downloaded {release['name']} does not match the release's SHA-256; nothing was installed."
            )
        executable = os.path.join(staging, "bin", "ollama")
        if not os.path.isfile(executable):
            raise OllamaInstallError(f"{release['name']} has no bin/ollama; nothing was installed.")
        previous = None
        if os.path.exists(target):
            previous = f"{target}.old-{os.getpid()}"
            os.replace(target, previous)
        os.replace(staging, target)
        if previous:
            shutil.rmtree(previous, ignore_errors=True)
    finally:
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
    return user_ollama_executable()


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


#: Set by a program that runs this one and wants to end the server with itself (a window):
#: the file where the process id of a server started here is written.
PID_FILE_VARIABLE = "OPALABOTCLI_OLLAMA_PID_FILE"


def ensure_ollama_running(timeout=30.0, poll_interval=0.5):
    """Make sure the local Ollama server answers; start `ollama serve` if it does not.

    Returns True once the server answers. The installers normally start it (the
    Windows tray app, the Linux systemd service), but a macOS install or a stopped
    service leaves it down. The server is started detached, because it is a
    machine-wide service other programs use too, not a child of this session.
    `PID_FILE_VARIABLE` tells whoever wants to end it which one was started here;
    a server that already answered is never written there.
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
        server = subprocess.Popen([executable, "serve"], **kwargs)
    except OSError:
        return False
    pid_file = os.environ.get(PID_FILE_VARIABLE)
    if pid_file:
        try:
            write_text_atomic(pid_file, f"{server.pid}\n")
        except OSError as exc:
            logger.warning("The Ollama server's process id could not be written to %s: %s", pid_file, exc)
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
