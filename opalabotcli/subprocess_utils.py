"""Subprocess helpers: Unicode-safe text decoding, and stopping a process with its children."""
import os
import subprocess

UTF8_TEXT_KWARGS = {
    "text": True,
    "encoding": "utf-8",
    "errors": "replace",
}


def utf8_text_kwargs() -> dict:
    """Return kwargs for subprocess text capture that never crashes on bytes."""
    return dict(UTF8_TEXT_KWARGS)


def kill_process_tree(proc: subprocess.Popen) -> None:
    """Kill *proc* and everything it started. It must lead its own group on POSIX."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, stdin=subprocess.DEVNULL, timeout=15,
            )
        else:
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
