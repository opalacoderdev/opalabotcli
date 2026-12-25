"""The quick start at the terminal (PROJECT_DESIGN 2.20.3).

`opalabotcli --cli` on an install with nothing in the model catalog -- no provider
connection and no model -- opens on this menu instead of the project list:
local Ollama, OpenRouter, OpenCode Go, manual registration, or skip. Each ready
option ends with a model registered and made the global default, so the first
message runs. `/quickstart` opens the same menu at any time.

The catalog work is ``opalabotcli/quickstart.py``; this module only asks and
reports. Nothing is installed, downloaded or stored before the user picks the
option that does it, and installing Ollama asks once more, naming what it
installs and where (on Linux, Ollama's archive unpacked into the data folder;
elsewhere, Ollama's own installer).
"""

from __future__ import annotations

import subprocess
import sys

from rich.markup import escape as _escape

from . import local_models, quickstart
from . import terminal as T
from .cli_commands import REPLState, _registry
from .i18n import _


def _pull_with_progress(model_name: str) -> None:
    """Download a model through Ollama with a progress bar; raises OllamaPullError."""
    from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

    from .ollama_manager import pull_model

    with Progress(
        TextColumn("  {task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=T.console,
        transient=True,
    ) as progress:
        task = progress.add_task(model_name, total=None)

        def on_progress(status: str, completed, total) -> None:
            # A layer's status is "pulling <sha256 digest>"; the digest says nothing.
            label = status.split(" ")[0] if status.startswith("pulling ") else status
            if total:
                progress.update(task, description=label, total=total, completed=completed or 0)
            else:
                progress.update(task, description=label)

        pull_model(model_name, on_progress)


def _install_ollama_for_user() -> bool:
    """Linux: unpack Ollama's official archive into the data folder, after asking."""
    from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

    from .ollama_manager import (
        OllamaInstallError, check_ollama_status, install_ollama_for_user, latest_linux_release, user_ollama_dir,
    )

    try:
        release = latest_linux_release()
    except OllamaInstallError as exc:
        T.error(_("cli_quickstart_ollama_install_failed", reason=str(exc)))
        return False
    T.warning(_(
        "cli_quickstart_ollama_missing_user",
        version=release["version"], size=f"{release['size'] / 1e9:.1f} GB", path=user_ollama_dir(),
    ))
    if not T.confirm(_("cli_quickstart_ollama_user_install_confirm"), default=True):
        return False
    try:
        with Progress(
            TextColumn("  {task.description}"), BarColumn(), DownloadColumn(), TransferSpeedColumn(),
            console=T.console, transient=True,
        ) as progress:
            task = progress.add_task(release["name"], total=release["size"] or None)
            install_ollama_for_user(
                release, on_progress=lambda done, _total: progress.update(task, completed=done),
            )
    except OllamaInstallError as exc:
        T.error(_("cli_quickstart_ollama_install_failed", reason=str(exc)))
        return False
    if not check_ollama_status().get("installed"):
        T.error(_("cli_quickstart_ollama_not_found_after_install"))
        return False
    return True


def _install_ollama() -> bool:
    """Install Ollama, after asking. True when installed.

    Linux unpacks Ollama's archive for this user (`ollama_manager.installs_ollama_itself`);
    Windows and macOS run Ollama's official installer in this terminal.
    """
    from .ollama_manager import check_ollama_status, installs_ollama_itself, ollama_install_command

    if installs_ollama_itself():
        return _install_ollama_for_user()
    command = ollama_install_command()
    T.warning(_("cli_quickstart_ollama_missing"))
    T.console.print(f"  [bold]{_escape(command[-1])}[/bold]")
    if not T.confirm(_("cli_quickstart_ollama_install_confirm"), default=True):
        return False
    try:
        code = subprocess.call(command)
    except OSError as exc:
        T.error(_("cli_quickstart_ollama_install_failed", reason=str(exc)))
        return False
    if code != 0:
        T.error(_("cli_quickstart_ollama_install_failed", reason=f"exit code {code}"))
        return False
    if not check_ollama_status().get("installed"):
        T.error(_("cli_quickstart_ollama_not_found_after_install"))
        return False
    return True


def _local_model_label(model: local_models.LocalModel, total_gb: float | None, downloaded: set[str]) -> str:
    """One line of the list: size, memory, inputs and licence, then what to know before picking it."""
    label = _(
        "cli_quickstart_local_model", label=model.label, size=f"{model.download_gb:.1f} GB",
        memory=f"{model.memory_gb:.1f} GB", licence=model.licence,
        inputs=_("cli_quickstart_local_text_images" if model.images else "cli_quickstart_local_text"),
    )
    if model.restricted_licence:
        label += _("cli_quickstart_local_restricted")
    if model.name in downloaded:
        label += _("cli_quickstart_local_downloaded")
    if not local_models.fits_in_memory(model, total_gb):
        label += _("cli_quickstart_local_too_big", total=f"{total_gb:.1f} GB")
    return label


def choose_local_model() -> local_models.LocalModel | None:
    """Let the user pick a local model; None when they would rather not install one."""
    from .ollama_manager import list_local_model_names

    total_gb = local_models.total_memory_gb()
    downloaded = list_local_model_names() or set()  # the server may be down: then nothing is marked
    offered = {_local_model_label(m, total_gb, downloaded): m for m in local_models.load_local_models()}
    choice = T.choose(_("cli_quickstart_local_title"), [*offered, _("cli_quickstart_local_none")])
    return offered.get(choice)


def _enough_disk(model: local_models.LocalModel) -> bool:
    """Whether to go on with the download: asks when the disk looks too full for it."""
    from .ollama_manager import list_local_model_names

    if model.name in (list_local_model_names() or set()):
        return True
    free = local_models.free_disk_gb()
    if free is None or free > model.download_gb:
        return True
    T.warning(_("cli_quickstart_local_low_disk", size=f"{model.download_gb:.1f} GB", free=f"{free:.1f} GB"))
    # Asked, not refused: Ollama may run as another user, with its models on another disk.
    return T.confirm(_("cli_quickstart_local_low_disk_confirm"), default=False)


def setup_local_ollama() -> dict | None:
    """Let the user pick a model, install Ollama if needed, download the model and register it."""
    from .ollama_manager import OllamaPullError, check_ollama_status, ensure_ollama_running

    choice = choose_local_model()
    if choice is None:
        return None

    status = check_ollama_status()
    if not status.get("installed"):
        if not _install_ollama():
            return None
    elif status.get("version") and not status.get("is_supported"):
        T.warning(_("cli_quickstart_ollama_outdated", version=status["version"]))

    T.info(_("cli_quickstart_ollama_starting"))
    if not ensure_ollama_running():
        T.error(_("cli_quickstart_ollama_not_running"))
        return None

    if not _enough_disk(choice):
        return None
    name = choice.name
    T.info(_("cli_quickstart_ollama_pulling", model=name))
    try:
        _pull_with_progress(name)
    except OllamaPullError as exc:
        T.error(_("cli_quickstart_ollama_pull_failed", model=name, reason=str(exc)))
        return None
    return quickstart.register_local_ollama_model(name, thinking=choice.thinking, images=choice.images)


async def setup_openrouter() -> dict | None:
    """Sign in with OpenRouter; the sign-in registers `openrouter/free`."""
    from .cli_catalog import openrouter_sign_in

    result = await openrouter_sign_in()
    if not result:
        return None
    model = result.get("default_model")
    if not isinstance(model, dict) or not model.get("id"):
        # Never pick a model the sign-in did not provide.
        T.error(_("cli_quickstart_openrouter_no_model"))
        return None
    return quickstart.grant_catalog_feature(model["id"])


def setup_opencode_go() -> dict | None:
    """Ask for the OpenCode Go key (without echo) and register Claude Haiku under it."""
    from .cli_catalog import _WizardCancelled, _prompt_line

    T.info(_("cli_quickstart_opencode_intro", url=quickstart.OPENCODE_GO_DOCS_URL))
    try:
        key = _prompt_line(_("cli_quickstart_opencode_key"), secret=True)
    except _WizardCancelled as exc:
        T.warning(str(exc))
        return None
    if not key:
        T.warning(_("cli_action_cancelled"))
        return None
    return quickstart.register_opencode_go(key)


async def run_quickstart() -> dict | None:
    """The quick-start menu. Returns the model now set as the default, or None.

    A ready option that fails reports why and comes back to the menu, so the
    user can pick another one. Typing `cancel` leaves the menu; `exit` leaves
    the application, as at every other prompt.
    """
    local = _("cli_quickstart_option_local")
    openrouter = _("cli_quickstart_option_openrouter")
    opencode = _("cli_quickstart_option_opencode", model=quickstart.OPENCODE_GO_MODEL_NAME)
    manual = _("cli_quickstart_option_manual")
    skip = _("cli_quickstart_option_skip")

    while True:
        try:
            choice = T.choose(_("cli_quickstart_title"), [local, openrouter, opencode, manual, skip])
        except (T.UserCancelled, EOFError):
            return None
        if choice == skip:
            T.console.print(f"[dim]{_escape(_('cli_quickstart_skipped'))}[/dim]")
            return None
        if choice == manual:
            T.console.print(f"[dim]{_escape(_('cli_quickstart_manual_hint'))}[/dim]")
            return None

        try:
            if choice == local:
                model = setup_local_ollama()
            elif choice == openrouter:
                model = await setup_openrouter()
            else:
                model = setup_opencode_go()
        except (KeyboardInterrupt, T.UserCancelled):
            T.warning(_("cli_action_cancelled"))
            model = None
        except ValueError as exc:
            T.error(str(exc))
            model = None

        if model and model.get("id"):
            quickstart.make_default(model["id"])
            T.success(_("cli_quickstart_ready", id=model["id"]))
            return model
        T.console.print(f"[dim]{_escape(_('cli_quickstart_try_another'))}[/dim]")


async def offer_at_startup() -> dict | None:
    """Open the quick start when the catalog is empty and someone is at the keyboard."""
    if not quickstart.catalog_is_empty():
        return None
    if not sys.stdin.isatty():
        return None
    T.section(_("cli_quickstart_welcome_title"))
    T.console.print(f"[dim]{_escape(_('cli_quickstart_welcome'))}[/dim]")
    return await run_quickstart()


@_registry.register(
    "/quickstart", "/quick-start", cli_only=True,
    description="Set up a ready-to-use model in one step (local Ollama, OpenRouter, OpenCode Go)",
    details="Offers three ready configurations and registers the chosen one as the\n"
            "global default model:\n\n"
            "  local Ollama   you pick a small model from a list; installs Ollama if needed,\n"
            "                 downloads the model and runs it on this machine\n"
            "  OpenRouter     signs in in the browser and adds the free model openrouter/free\n"
            f"  OpenCode Go    asks for your OpenCode Go key and adds {quickstart.OPENCODE_GO_MODEL_NAME}\n\n"
            "Opens by itself the first time the CLI starts with an empty model catalog.\n"
            "Step by step instead: /add-provider, then /add-model.",
)
async def cmd_quickstart(state: REPLState, args: list[str]) -> str:
    model = await run_quickstart()
    if model and state is not None:
        # The project's own default, when it has one, wins over the global default.
        current = str(getattr(state.project, "model", "") or "").strip()
        if current and current != model["id"]:
            T.console.print(f"[dim]{_escape(_('cli_quickstart_project_has_model', current=current, id=model['id']))}[/dim]")
        state.invalidate_memgpt()
    return "continue"
