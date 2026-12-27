"""``opalabotcli setup``: the first steps without a menu, for a front-end that shows its own
(docs/specs/gui_cli_contract.md §13).

``setup status`` tells what is set up. ``setup features`` gives a model groups of tools.

``setup local`` is the local model of the quick start.
``--list`` describes the models, the machine and Ollama; ``--model <id>`` downloads one and
registers it. Nothing asks: what the quick start would ask about is refused with a ``code``
that names the option which consents to it, so the front-end can put the question itself.

With ``--json`` stdout carries JSON only: one object for ``--list``, one object per line for
``--model``, the last one ``done`` or ``error``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import signal
import subprocess
import sys

from . import local_models


class SetupError(RuntimeError):
    """The setup stopped. ``code`` is for programs, the message for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _Reporter:
    """Writes the events of a setup, as JSON lines or as text."""

    def __init__(self, out, as_json: bool):
        self._out = out
        self._json = as_json
        self._last = None

    def emit(self, event: str, **data) -> None:
        if self._json:
            line = json.dumps({"event": event, **data})
        elif event == "progress":
            line = f"  {data['status']}" + (f" {data['percent']}%" if data["percent"] is not None else "")
        else:
            line = data["message"]
        print(line, file=self._out, flush=True)

    def progress(self, step: str, status: str, completed, total) -> None:
        """One event per change of status or percentage (every tenth in text), not per chunk."""
        percent = int(100 * (completed or 0) / total) if total else None
        shown = percent if self._json or percent is None else percent // 10 * 10
        if (step, status, shown) == self._last:
            return
        self._last = (step, status, shown)
        self.emit("progress", step=step, status=status, completed=completed, total=total, percent=percent)


def describe() -> dict:
    """The models, whether each fits this machine, and the state of Ollama."""
    from . import ollama_manager

    total_gb, free_gb = local_models.total_memory_gb(), local_models.free_disk_gb()
    downloaded = ollama_manager.list_local_model_names()
    status = ollama_manager.check_ollama_status()
    return {
        "models": [
            {
                "id": m.name, "label": m.label, "download_gb": m.download_gb, "memory_gb": m.memory_gb,
                "licence": m.licence, "restricted_licence": m.restricted_licence,
                "thinking": m.thinking, "images": m.images,
                "fits_memory": local_models.fits_in_memory(m, total_gb),
                # None: the server is not answering, so nobody knows.
                "downloaded": None if downloaded is None else m.name in downloaded,
            }
            for m in local_models.load_local_models()
        ],
        "machine": {"memory_gb": total_gb, "free_disk_gb": free_gb},
        "ollama": {
            "installed": status["installed"], "running": status["running"],
            "version": status["version"], "supported": status["is_supported"],
            # What --install-ollama runs; None where opalabotcli unpacks Ollama itself.
            "install_command": None if ollama_manager.installs_ollama_itself()
            else ollama_manager.ollama_install_command()[-1],
        },
    }


def _print_list(info: dict) -> None:
    for model in info["models"]:
        notes = [f"{model['download_gb']:.1f} GB download", f"{model['memory_gb']:.1f} GB of memory",
                 "text and images" if model["images"] else "text", model["licence"]]
        if model["restricted_licence"]:
            notes.append("licence restricts commercial use by revenue")
        if model["downloaded"]:
            notes.append("already downloaded")
        if not model["fits_memory"]:
            notes.append(f"too large for this machine ({info['machine']['memory_gb']:.1f} GB)")
        print(f"{model['id']}\n  {model['label']}: {', '.join(notes)}")
    if not info["ollama"]["installed"]:
        print("\nOllama is not installed; --install-ollama installs it.")


def _install_ollama(report: _Reporter) -> None:
    from . import ollama_manager

    report.emit("step", step="install_ollama", message="Installing Ollama...")
    try:
        if ollama_manager.installs_ollama_itself():
            release = ollama_manager.latest_linux_release()
            ollama_manager.install_ollama_for_user(
                release, on_progress=lambda done, total: report.progress(
                    "install_ollama", release["name"], done, total))
        else:
            # The installer's own output is not ours: it goes to stderr.
            code = subprocess.call(ollama_manager.ollama_install_command(), stdin=subprocess.DEVNULL, stdout=2)
            if code != 0:
                raise SetupError("ollama_install_failed", f"Ollama's installer ended with exit code {code}.")
    except (ollama_manager.OllamaInstallError, OSError) as exc:
        raise SetupError("ollama_install_failed", str(exc)) from exc
    if not ollama_manager.check_ollama_status()["installed"]:
        raise SetupError("ollama_install_failed", "Ollama was not found after its installer finished.")


def setup_model(name: str, report: _Reporter, *, install_ollama: bool = False,
                ignore_disk: bool = False, make_default: bool = False) -> None:
    """Download *name* and register it; raises SetupError. Nothing is registered on failure."""
    from . import models_store, ollama_manager, quickstart

    model = next((m for m in local_models.load_local_models() if m.name == name), None)
    if model is None:
        raise SetupError("unknown_model", f"'{name}' is not in the list; see opalabotcli setup local --list.")

    status = ollama_manager.check_ollama_status()
    if not status["installed"]:
        if not install_ollama:
            raise SetupError("ollama_missing", "Ollama is not installed. Add --install-ollama to install it.")
        _install_ollama(report)
    elif status["version"] and not status["is_supported"]:
        report.emit("warning", code="ollama_outdated",
                    message=f"Ollama {status['version']} is older than opalabotcli supports; update it.")

    report.emit("step", step="start_ollama", message="Starting Ollama...")
    if not ollama_manager.ensure_ollama_running():
        raise SetupError("ollama_not_running", "The Ollama server did not start.")

    if name not in (ollama_manager.list_local_model_names() or set()):
        free = local_models.free_disk_gb()
        if free is not None and free <= model.download_gb and not ignore_disk:
            # Consent, not a hard stop: Ollama may run as another user, on another disk.
            raise SetupError("low_disk", f"The download takes {model.download_gb:.1f} GB and {free:.1f} GB are "
                                         "free. Add --ignore-disk to download anyway.")
    report.emit("step", step="download", message=f"Downloading {name}...")
    try:
        ollama_manager.pull_model(name, lambda status, done, total: report.progress("download", status, done, total))
    except ollama_manager.OllamaPullError as exc:
        raise SetupError("download_failed", str(exc)) from exc

    entry = quickstart.register_local_ollama_model(name, thinking=model.thinking, images=model.images)
    # A default the user already has is theirs; only --default replaces it.
    if make_default or not models_store.get_default_model_id():
        quickstart.make_default(entry["id"])
    is_default = models_store.get_default_model_id() == entry["id"]
    report.emit("done", model=entry["id"], default=is_default,
                message=f"{entry['id']} is ready" + (" and is the default model." if is_default else "."))


def status() -> dict:
    """What a front-end needs to know before the first chat: is there a model, and what may it use."""
    from . import CONTRACT_VERSION, __version__, models_store

    models = models_store.load_models()
    default = models_store.get_model(models_store.get_default_model_id())
    return {
        "name": "opalabotcli", "version": __version__, "contract": CONTRACT_VERSION,
        "models": len(models), "default_model": _model_features(default) if default else None,
    }


def _model_features(model: dict) -> dict:
    from .config import auto_num_ctx
    from .prompt_profiles import min_context_tokens, normalize_features

    features = normalize_features(model.get("prompt_features"))
    window = model.get("num_ctx") or auto_num_ctx(model["id"], allow_network=False)[0]
    return {"id": model["id"], "features": features, "context_window": int(window) if window else None,
            # What the profile and the features ask of the window.
            "context_needed": min_context_tokens(model.get("prompt_profile"), features) or None}


def add_features(model_id: str, wanted: list[str]) -> dict:
    """Give *model_id* the groups in *wanted*, keeping the ones it has; raises SetupError."""
    from . import models_store
    from .prompt_profiles import FEATURE_IDS, normalize_features

    unknown = [name for name in wanted if name not in FEATURE_IDS]
    if unknown or not wanted:
        raise SetupError("unknown_feature", f"Unknown feature: {', '.join(unknown) or 'none given'}. "
                                            f"Features: {', '.join(FEATURE_IDS)}.")
    model = models_store.get_model(model_id)
    if model is None:
        raise SetupError("unknown_model", f"No model '{model_id}' in the catalog.")
    features = normalize_features([*(model.get("prompt_features") or []), *wanted])
    models_store.add_or_update_model({**model, "prompt_features": features, "previous_id": model_id})
    return _model_features(models_store.get_model(model_id))


def _interrupt(_signum, _frame):
    raise KeyboardInterrupt


def _print_model(model: dict) -> None:
    print(f"{model['id']}: {', '.join(model['features']) or 'no features'}")
    window, needed = model["context_window"], model["context_needed"]
    if window and needed and window < needed:
        print(f"Its context window ({window} tokens) is smaller than these features need ({needed}).")


def _print_status(info: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(info))
        return 0
    print(f"opalabotcli {info['version']}, contract {info['contract']}, {info['models']} model(s)")
    if info["default_model"]:
        _print_model(info["default_model"])
    else:
        print("No default model.")
    return 0


def _run_features(args) -> int:
    try:
        model = add_features(args.model, [name.strip() for name in args.add.split(",") if name.strip()])
    except SetupError as exc:
        if args.json:
            print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}))
        else:
            print(f"Error: {exc}")
        return 1
    if args.json:
        print(json.dumps({"model": model}))
    else:
        _print_model(model)
    return 0


def main(argv: list[str]) -> int:
    """``opalabotcli setup status | features | local``."""
    parser = argparse.ArgumentParser(prog="opalabotcli setup", description="Set up opalabotcli without its menus.")
    kinds = parser.add_subparsers(dest="kind", required=True)
    local = kinds.add_parser("local", help="A model that runs on this machine, through Ollama")
    action = local.add_mutually_exclusive_group(required=True)
    action.add_argument("--list", action="store_true", help="The models offered, this machine and Ollama's state")
    action.add_argument("--model", metavar="ID", help="Download this model of the list and register it")
    local.add_argument("--install-ollama", action="store_true", help="With --model: install Ollama if it is missing")
    local.add_argument("--ignore-disk", action="store_true", help="With --model: download even if the disk looks full")
    local.add_argument("--default", action="store_true",
                       help="With --model: make it the default model even if there is one already")
    local.add_argument("--json", action="store_true", help="Print JSON: one object, or one per line with --model")
    state = kinds.add_parser("status", help="The version, how many models there are and the default one")
    state.add_argument("--json", action="store_true", help="Print one JSON object")
    features = kinds.add_parser("features", help="Give a model more groups of tools, such as read and write")
    features.add_argument("--model", metavar="ID", required=True, help="The model's id in the catalog")
    features.add_argument("--add", metavar="NAMES", required=True, help="Comma-separated groups to add")
    features.add_argument("--json", action="store_true", help="Print one JSON object")
    args = parser.parse_args(argv)
    if args.kind == "status":
        return _print_status(status(), args.json)
    if args.kind == "features":
        return _run_features(args)
    if args.list and (args.install_ollama or args.ignore_disk or args.default):
        local.error("--install-ollama, --ignore-disk and --default go with --model")

    if args.list:
        info = describe()
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            _print_list(info)
        return 0

    report = _Reporter(sys.stdout, args.json)
    # A front-end cancels by ending the process; unwinding removes a half-unpacked Ollama.
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        # Whatever a library prints must not land among the events.
        with contextlib.redirect_stdout(sys.stderr):
            setup_model(args.model, report, install_ollama=args.install_ollama,
                        ignore_disk=args.ignore_disk, make_default=args.default)
        return 0
    except SetupError as exc:
        report.emit("error", code=exc.code, message=str(exc) if args.json else f"Error: {exc}")
        return 1
    except KeyboardInterrupt:
        report.emit("error", code="cancelled", message="Cancelled.")
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
