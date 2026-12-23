"""OpalaBot CLI entry point for a source checkout: python main.py [options]

An installed package runs the same `opalabotcli.cli:main` through its console script.
"""
import io
import os
import sys

# Force UTF-8 so printing non-ASCII text never fails on a console that defaults
# to a legacy code page (Windows).
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"


def _ensure_utf8_stream(stream):
    """Return *stream* reconfigured for UTF-8, or a UTF-8 wrapper of its buffer."""
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
        return stream
    except Exception:
        pass
    buf = getattr(stream, "buffer", None)
    if buf is not None:
        return io.TextIOWrapper(buf, encoding="utf-8", errors="replace", line_buffering=True)
    return stream


sys.stdout = _ensure_utf8_stream(sys.stdout)
sys.stderr = _ensure_utf8_stream(sys.stderr)

from opalabotcli.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
