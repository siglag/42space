from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

APP_NAME = "42space"
STATE_DIR = Path.home() / ".config" / APP_NAME
STATE_FILE = STATE_DIR / "state.json"
PATH_MARKER = f"# {APP_NAME}: npm global bin"
COMPLETION_MARKER = f"# {APP_NAME}: completion"


@dataclass
class State:
    machine_root: str
    npm_cache: str
    npm_prefix: str
    pnpm_store: str | None = None
    original_npm_cache: str | None = None
    original_npm_prefix: str | None = None
    original_pnpm_store: str | None = None
    original_pnpm_configured: bool = False
    enabled: bool = False


def run(command: list[str]) -> tuple[int, str, str]:
    process = subprocess.run(command, text=True, capture_output=True)
    return process.returncode, process.stdout.strip(), process.stderr.strip()


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def find_goinfre() -> Path | None:
    username = os.environ.get("USER", "user")
    user_root = Path("/goinfre") / username
    if user_root.is_dir() and os.access(user_root, os.W_OK):
        return user_root
    return None


def machine_root() -> Path:
    goinfre_user_root = find_goinfre()
    if goinfre_user_root is None:
        raise RuntimeError("/goinfre is unavailable or user storage is not writable")
    root = goinfre_user_root / APP_NAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def npm_value(key: str) -> str | None:
    if not command_exists("npm"):
        return None
    code, output, _ = run(["npm", "config", "get", key])
    return output if code == 0 else None


def pnpm_store() -> str | None:
    if not command_exists("pnpm"):
        return None
    code, output, _ = run(["pnpm", "config", "get", "store-dir"])
    if code != 0 or not output or output == "undefined":
        return None
    return output


def current_state() -> State | None:
    if not STATE_FILE.exists():
        return None
    try:
        data = json.loads(STATE_FILE.read_text())
        data.setdefault("original_pnpm_configured", False)
        return State(**data)
    except (OSError, TypeError, ValueError):
        return None


def save_state(state: State) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(asdict(state), indent=2) + "\n")


def init_state() -> State:
    root = machine_root()
    state = State(
        machine_root=str(root),
        npm_cache=str(root / "npm" / "cache"),
        npm_prefix=str(root / "npm-global"),
        pnpm_store=str(root / "pnpm" / "store") if command_exists("pnpm") else None,
    )
    for path in (state.npm_cache, state.npm_prefix, state.pnpm_store):
        if path:
            Path(path).mkdir(parents=True, exist_ok=True)
    save_state(state)
    return state


def active_shell() -> str | None:
    try:
        code, output, _ = run(["ps", "-p", str(os.getppid()), "-o", "comm="])
    except OSError:
        code, output = 1, ""

    if code == 0:
        shell = Path(output).name
        if shell in {"zsh", "bash"}:
            return shell

    shell = Path(os.environ.get("SHELL", "")).name
    if shell in {"zsh", "bash"}:
        return shell
    return None


def shell_rc() -> Path | None:
    shell = active_shell()
    if shell == "zsh":
        return Path.home() / ".zshrc"
    if shell == "bash":
        return Path.home() / ".bashrc"
    return None


def shell_rcs() -> list[Path]:
    return [Path.home() / ".zshrc", Path.home() / ".bashrc"]


def configure_path(state: State) -> Path | None:
    rc_file = shell_rc()
    if rc_file is None:
        return None

    rc_file.parent.mkdir(parents=True, exist_ok=True)
    content = rc_file.read_text() if rc_file.exists() else ""
    lines = content.splitlines()
    lines = [line for line in lines if line != PATH_MARKER]
    lines = [
        line
        for line in lines
        if not line.startswith("export PATH=\"")
        or not line.endswith(":$PATH\"")
        or state.npm_prefix not in line
    ]
    block = [
        "",
        PATH_MARKER,
        f'export PATH="{state.npm_prefix}/bin:$PATH"',
    ]
    rc_file.write_text("\n".join(lines).rstrip() + "\n" + "\n".join(block) + "\n")
    return rc_file


def configure_completion() -> Path | None:
    rc_file = shell_rc()
    shell = active_shell()
    if rc_file is None or shell is None:
        return None

    rc_file.parent.mkdir(parents=True, exist_ok=True)
    content = rc_file.read_text() if rc_file.exists() else ""
    lines = content.splitlines()
    lines = [line for line in lines if line != COMPLETION_MARKER]
    lines = [
        line
        for line in lines
        if not line.startswith('eval "$(42space --completion ')
    ]
    block = [
        "",
        COMPLETION_MARKER,
        f'eval "$(42space --completion {shell})"',
    ]
    rc_file.write_text("\n".join(lines).rstrip() + "\n" + "\n".join(block) + "\n")
    return rc_file


def remove_path_config(state: State) -> list[Path]:
    path_line = f'export PATH="{state.npm_prefix}/bin:$PATH"'
    changed: list[Path] = []

    for rc_file in shell_rcs():
        if not rc_file.exists():
            continue
        lines = rc_file.read_text().splitlines()
        filtered = [line for line in lines if line not in {PATH_MARKER, path_line}]
        if filtered != lines:
            rc_file.write_text("\n".join(filtered).rstrip() + "\n")
            changed.append(rc_file)

    return changed


def remove_completion_config() -> list[Path]:
    changed: list[Path] = []

    for rc_file in shell_rcs():
        if not rc_file.exists():
            continue
        lines = rc_file.read_text().splitlines()
        filtered = [
            line
            for line in lines
            if line != COMPLETION_MARKER
            and not line.startswith('eval "$(42space --completion ')
        ]
        if filtered != lines:
            rc_file.write_text("\n".join(filtered).rstrip() + "\n")
            changed.append(rc_file)

    return changed


def path_configured(state: State) -> bool:
    rc_file = shell_rc()
    if rc_file is None or not rc_file.exists():
        return False
    return f'export PATH="{state.npm_prefix}/bin:$PATH"' in rc_file.read_text()


def completion_configured() -> bool:
    rc_file = shell_rc()
    shell = active_shell()
    if rc_file is None or shell is None or not rc_file.exists():
        return False
    return f'eval "$(42space --completion {shell})"' in rc_file.read_text()


def ensure_state_directories(state: State) -> None:
    for path in (state.npm_cache, state.npm_prefix, state.pnpm_store):
        if path:
            Path(path).mkdir(parents=True, exist_ok=True)


def ensure_pnpm_state(state: State) -> None:
    if command_exists("pnpm") and state.pnpm_store is None:
        state.pnpm_store = str(Path(state.machine_root) / "pnpm" / "store")


def capture_originals(state: State) -> None:
    if state.original_npm_cache is None and command_exists("npm"):
        current_cache = npm_value("cache")
        if current_cache != state.npm_cache:
            state.original_npm_cache = current_cache

    if state.original_npm_prefix is None and command_exists("npm"):
        current_prefix = npm_value("prefix")
        if current_prefix != state.npm_prefix:
            state.original_npm_prefix = current_prefix

    if state.pnpm_store and not state.original_pnpm_configured and command_exists("pnpm"):
        current_store = pnpm_store()
        state.original_pnpm_configured = current_store is not None
        if current_store != state.pnpm_store:
            state.original_pnpm_store = current_store


def enable() -> State:
    state = current_state() or init_state()
    ensure_pnpm_state(state)
    ensure_state_directories(state)

    if not state.enabled:
        capture_originals(state)

    if command_exists("npm"):
        code, _, error = run(["npm", "config", "set", "cache", state.npm_cache])
        if code != 0:
            raise RuntimeError(f"failed to configure npm cache: {error}")
        code, _, error = run(["npm", "config", "set", "prefix", state.npm_prefix])
        if code != 0:
            raise RuntimeError(f"failed to configure npm prefix: {error}")

    if state.pnpm_store and command_exists("pnpm"):
        code, _, error = run(["pnpm", "config", "set", "store-dir", state.pnpm_store])
        if code != 0:
            raise RuntimeError(f"failed to configure pnpm store: {error}")

    configure_path(state)
    configure_completion()
    state.enabled = True
    save_state(state)
    return state


def disable() -> State:
    state = current_state()
    if state is None:
        raise RuntimeError("42space is not initialized")
    if not state.enabled:
        remove_path_config(state)
        remove_completion_config()
        return state

    if command_exists("npm"):
        if state.original_npm_cache:
            code, _, error = run(["npm", "config", "set", "cache", state.original_npm_cache])
            if code != 0:
                raise RuntimeError(f"failed to restore npm cache: {error}")
        if state.original_npm_prefix:
            code, _, error = run(["npm", "config", "set", "prefix", state.original_npm_prefix])
            if code != 0:
                raise RuntimeError(f"failed to restore npm prefix: {error}")

    if command_exists("pnpm") and state.pnpm_store:
        if state.original_pnpm_configured and state.original_pnpm_store:
            code, _, error = run(["pnpm", "config", "set", "store-dir", state.original_pnpm_store])
        else:
            code, _, error = run(["pnpm", "config", "delete", "store-dir"])
        if code != 0:
            raise RuntimeError(f"failed to restore pnpm store: {error}")

    remove_path_config(state)
    remove_completion_config()
    state.enabled = False
    save_state(state)
    return state


def status() -> dict[str, str | None]:
    state = current_state()
    return {
        "enabled": "yes" if state and state.enabled else "no",
        "machine_root": state.machine_root if state else None,
        "npm_cache": npm_value("cache"),
        "npm_prefix": npm_value("prefix"),
        "pnpm_store": pnpm_store(),
    }


def doctor() -> list[tuple[str, bool, str]]:
    state = current_state()
    checks: list[tuple[str, bool, str]] = []

    goinfre = find_goinfre()
    checks.append(("/goinfre", goinfre is not None, str(goinfre or "unavailable")))

    if state:
        checks.append(("state", True, str(STATE_FILE)))
        checks.append(("machine root", Path(state.machine_root).is_dir(), state.machine_root))
        if state.enabled:
            checks.append(("npm cache", npm_value("cache") == state.npm_cache, state.npm_cache))
            checks.append(("npm prefix", npm_value("prefix") == state.npm_prefix, state.npm_prefix))
            checks.append(("shell path", path_configured(state), str(shell_rc() or "unsupported shell")))
            checks.append(("completion", completion_configured(), str(shell_rc() or "unsupported shell")))
            if state.pnpm_store and command_exists("pnpm"):
                checks.append(("pnpm store", pnpm_store() == state.pnpm_store, state.pnpm_store))
        else:
            checks.append(("enabled", True, "disabled"))
    else:
        checks.append(("state", False, "not initialized"))

    return checks
