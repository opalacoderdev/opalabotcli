"""A .env the program may not read does not stop it from starting."""

import subprocess
import sys

SCRIPT = """
import dotenv
real = dotenv.load_dotenv
def refused(*args, **kwargs):
    if not args and "dotenv_path" not in kwargs:  # the search, not a named file
        raise PermissionError(13, "Permission denied", "/home/someone/.env")
    return real(*args, **kwargs)
dotenv.load_dotenv = refused
import opalabotcli.config
import litellm
print("started")
"""


def test_an_unreadable_dotenv_is_reported_and_the_program_starts():
    run = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "started"  # stdout belongs to the ACP protocol
    assert "'/home/someone/.env' cannot be read" in run.stderr
