"""Shell integration: rc marker blocks, generated init/env/completion files.

The per-shell fast path is pure shell: two ``read`` builtins and sourcing a
generated file. Python never runs at shell start unless the machine is out of
date, and then only in the background."""

from __future__ import annotations

import difflib
import re
import shutil
import time
from pathlib import Path

from . import journal
from .fsutil import atomic_write
from .paths import Paths

BLOCK_START = "# >>> 42space >>>"
BLOCK_END = "# <<< 42space <<<"
MAX_BACKUPS = 5

COMMANDS: dict[str, str] = {
    "sync": "install/restore everything on this machine",
    "status": "show machine and tool state",
    "doctor": "diagnose problems and conflicts",
    "add": "manage a new tool (node@22.11.0, npm:pkg, uv:pkg, vscode:ext, python@3.11, repo:path)",
    "remove": "stop managing a tool",
    "upgrade": "move tools to newer versions",
    "rollback": "return a tool to its previous version",
    "scan": "look for untracked changes",
    "review": "decide what to do with detected changes",
    "journal": "show or clear recorded install commands",
    "recipe": "write and approve script recipes",
    "quota": "show what fills the HOME quota",
    "relocate": "move a cache directory to goinfre",
    "gc": "delete unused versions and downloads",
    "vscode": "list VS Code extensions, channels and profiles",
    "repos": "list synced git repos and their secret files",
    "env": "manage environment variables",
    "path": "manage PATH entries",
    "shell": "install/uninstall shell integration",
    "migrate": "migrate from 42space v1 and report legacy setup",
    "remote": "git remote for the environment repo",
    "log": "history of the environment repo",
    "init": "create the environment repo and goinfre layout",
    "enable": "init + install shell integration",
    "disable": "remove shell integration (data is kept)",
}


def _quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


# ------------------------------------------------------------ rc blocks ----
def render_block(paths: Paths) -> str:
    return (
        f"{BLOCK_START}  (managed by `42space shell`; do not edit)\n"
        '[ -r "$HOME/.local/share/42space/shell/init.sh" ] && . "$HOME/.local/share/42space/shell/init.sh"\n'
        f"{BLOCK_END}\n"
    )


def _split_block(text: str) -> tuple[str, str | None, str]:
    """Return (before, block, after); block is None if absent."""
    start = text.find(BLOCK_START)
    if start == -1:
        return text, None, ""
    end = text.find(BLOCK_END, start)
    if end == -1:
        raise ValueError("found a 42space start marker without an end marker")
    end = text.find("\n", end)
    end = len(text) if end == -1 else end + 1
    return text[:start], text[start:end], text[end:]


def _insert_point(text: str, before: re.Pattern[str] | None) -> int:
    if before is not None:
        match = before.search(text)
        if match:
            return match.start()
    return len(text)


def with_block(text: str, block: str, before: re.Pattern[str] | None = None) -> str:
    head, existing, tail = _split_block(text)
    if existing is not None:
        return head + block + tail
    position = _insert_point(text, before)
    head, tail = text[:position], text[position:]
    if head and not head.endswith("\n"):
        head += "\n"
    if head and not tail and not head.endswith("\n\n"):
        head += "\n"  # appended at the end: separate with a blank line
    return head + block + tail


def without_block(text: str) -> str:
    head, existing, tail = _split_block(text)
    if existing is None:
        return text
    if not tail and head.endswith("\n\n"):
        head = head[:-1]
    return head + tail


EXEC_ZSH = re.compile(r"^[^#\n]*\bexec\s+zsh\b.*$", re.MULTILINE)


def backup(paths: Paths, file: Path) -> Path | None:
    if not file.exists():
        return None
    paths.backups.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = paths.backups / f"{file.name}.{stamp}"
    shutil.copy2(file.resolve(), target)
    olds = sorted(paths.backups.glob(f"{file.name}.*"))
    for old in olds[:-MAX_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def diff(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), name, name + " (new)"))


def update_rc(paths: Paths, file: Path, new_text: str) -> bool:
    old = file.read_text() if file.exists() else ""
    if old == new_text:
        return False
    backup(paths, file)
    atomic_write(file, new_text)
    return True


def install_blocks(paths: Paths, dry_run: bool = False) -> list[tuple[Path, str]]:
    changes = []
    block = render_block(paths)
    for file in paths.rc_files:
        if not file.exists() and file.name != ".zshrc":
            continue
        old = file.read_text() if file.exists() else ""
        before = EXEC_ZSH if file.name == ".bashrc" else None
        new = with_block(old, block, before)
        if new != old:
            changes.append((file, diff(old, new, str(file))))
            if not dry_run:
                update_rc(paths, file, new)
    return changes


def remove_blocks(paths: Paths) -> list[Path]:
    changed = []
    for file in paths.rc_files:
        if file.exists():
            old = file.read_text()
            new = without_block(old)
            if new != old and update_rc(paths, file, new):
                changed.append(file)
    return changed


def blocks_installed(paths: Paths) -> dict[Path, bool]:
    return {f: f.exists() and BLOCK_START in f.read_text() for f in paths.rc_files if f.exists()}


# ------------------------------------------------------- generated files ----
INIT_SH = r"""# 42space shell integration (generated; do not edit). bash + zsh.
if [ -z "${_S42_LOADED:-}" ]; then
_S42_LOADED=1
_s42_h="${SPACE42_HOME:-$HOME}"
_s42_r="${SPACE42_GOINFRE:-/goinfre/${USER}}/42space"
_s42_s="$_s42_h/.local/share/42space/shell"
_s42_notice() {
  if [ -f "$_s42_r/.notice" ]; then
    while IFS= read -r _s42_line; do printf '%s\n' "$_s42_line" >&2; done < "$_s42_r/.notice"
    command rm -f "$_s42_r/.notice"
  fi
}
_s42_gh=""; _s42_gm=""
[ -r "$_s42_h/.config/42space/.generation" ] && read -r _s42_gh < "$_s42_h/.config/42space/.generation"
[ -r "$_s42_r/.applied" ] && read -r _s42_gm < "$_s42_r/.applied"
[ -r "$_s42_r/env.sh" ] && . "$_s42_r/env.sh"
[ -r "$_s42_s/hook.sh" ] && . "$_s42_s/hook.sh"
_s42_notice
if [ -n "$_s42_gh" ] && [ "$_s42_gh" != "$_s42_gm" ] && [ -r "$_s42_s/stale.sh" ]; then
  . "$_s42_s/stale.sh"
elif [ -r "$_s42_s/next_scan" ] && [ -x "$_s42_h/.local/bin/42space" ]; then
  [ -n "${ZSH_VERSION:-}" ] && zmodload -F zsh/datetime p:EPOCHSECONDS 2>/dev/null
  read -r _s42_ns < "$_s42_s/next_scan"
  if [ -n "${EPOCHSECONDS:-}" ] && [ "$EPOCHSECONDS" -ge "${_s42_ns:-0}" ] 2>/dev/null; then
    ( "$_s42_h/.local/bin/42space" scan --background </dev/null >/dev/null 2>&1 & )
  fi
fi
if [ -n "${ZSH_VERSION:-}" ]; then
  [ -r "$_s42_s/completion.zsh" ] && . "$_s42_s/completion.zsh"
elif [ -n "${BASH_VERSION:-}" ]; then
  [ -r "$_s42_s/completion.bash" ] && . "$_s42_s/completion.bash"
fi
fi
"""

STALE_SH = r"""# 42space: this machine is behind the persistent manifest (generated).
# Relocated caches are symlinks into goinfre: create their targets first.
if [ -r "$_s42_s/targets" ] && [ -d "${_s42_r%/*}" ]; then
  while IFS= read -r _s42_t; do [ -d "$_s42_t" ] || mkdir -p "$_s42_t" 2>/dev/null; done < "$_s42_s/targets"
fi
_s42_mode=background
[ -r "$_s42_s/login_mode" ] && read -r _s42_mode < "$_s42_s/login_mode"
case "$_s42_mode" in
  off) ;;
  notify)
    printf '42space: this machine is not up to date; run "42space sync"\n' >&2 ;;
  *)
    if [ -x "$_s42_h/.local/bin/42space" ]; then
      printf '42space: machine out of date; syncing in the background ("42space status" to follow)\n' >&2
      ( "$_s42_h/.local/bin/42space" sync --auto --quiet </dev/null >/dev/null 2>&1 & )
      if [ -n "${ZSH_VERSION:-}" ]; then
        precmd_functions+=(_s42_notice)
      elif [ -n "${BASH_VERSION:-}" ]; then
        PROMPT_COMMAND="_s42_notice${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
      fi
    fi ;;
esac
"""


HOOK_SH = r"""# 42space command journal (generated). Disable with [observe] shell_hook = false.
# Records install-like commands only; commands typed with a leading space are skipped.
_s42_journal="$_s42_h/.local/state/42space/journal.raw"
_s42_pat='(curl|wget) |tar [^ ]*x|unzip |git clone |make (.* )?install|cmake --install|meson install|\./configure|(npm|pnpm|yarn)( .*)? (-g|--global|global)|pip3? install|pipx install|uv (tool|python|pip) install|cargo install|go install|ln -s|chmod \+x|\.AppImage|export [A-Za-z_][A-Za-z0-9_]*=|(mv|cp) .*(goinfre|\.local)'
_s42_record() {
  case "$2" in ' '*|'') return 0 ;; esac
  if [[ "$2" =~ $_s42_pat ]]; then
    local _c="${2//$'\n'/ ; }"
    _c="${_c//$'\t'/ }"
    printf '%s\t%s\t%s\t%s\n' "${EPOCHSECONDS:-0}" "$1" "$PWD" "$_c" >> "$_s42_journal" 2>/dev/null
  fi
  return 0
}
if [ -n "${ZSH_VERSION:-}" ]; then
  zmodload -F zsh/datetime p:EPOCHSECONDS 2>/dev/null
  _s42_preexec() { _s42_cmd="$1"; }
  _s42_precmd() {
    local _s=$?
    if [ -n "${_s42_cmd:-}" ]; then _s42_record "$_s" "$_s42_cmd"; _s42_cmd=""; fi
    return $_s
  }
  preexec_functions+=(_s42_preexec)
  precmd_functions=(_s42_precmd $precmd_functions)
elif [ -n "${BASH_VERSION:-}" ]; then
  _s42_last=""; _s42_seen=""
  _s42_prompt() {
    local _s=$? _h
    _h="$(HISTTIMEFORMAT= builtin history 1)"
    if [ "$_h" != "$_s42_last" ]; then
      _s42_last="$_h"
      _h="${_h#"${_h%%[![:space:]]*}"}"
      [ -n "$_s42_seen" ] && _s42_record "$_s" "${_h#*[0-9]  }"
    fi
    _s42_seen=1
    return $_s
  }
  PROMPT_COMMAND="_s42_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
fi
"""


def completion_bash() -> str:
    words = " ".join(COMMANDS)
    return (
        "# 42space completion (generated)\n"
        "_42space_complete() {\n"
        '  local cur="${COMP_WORDS[COMP_CWORD]}"\n'
        '  if [ "$COMP_CWORD" -eq 1 ]; then\n'
        f'    COMPREPLY=( $(compgen -W "{words}" -- "$cur") )\n'
        '  elif [ "${COMP_WORDS[1]}" = shell ]; then\n'
        '    COMPREPLY=( $(compgen -W "install uninstall status" -- "$cur") )\n'
        '  elif [ "${COMP_WORDS[1]}" = recipe ]; then\n'
        '    COMPREPLY=( $(compgen -W "new show approve list" -- "$cur") )\n'
        '  elif [ "${COMP_WORDS[1]}" = remote ]; then\n'
        '    COMPREPLY=( $(compgen -W "set show status push pull auto-commit auto-push" -- "$cur") )\n'
        '  elif [ "${COMP_WORDS[1]}" = vscode ]; then\n'
        '    COMPREPLY=( $(compgen -W "list profiles" -- "$cur") )\n'
        '  elif [ "${COMP_WORDS[1]}" = env ] || [ "${COMP_WORDS[1]}" = path ]; then\n'
        '    COMPREPLY=( $(compgen -W "set unset list add remove" -- "$cur") )\n'
        "  else\n"
        '    COMPREPLY=( $(compgen -f -- "$cur") )\n'
        "  fi\n"
        "}\n"
        "complete -F _42space_complete 42space\n"
    )


def completion_zsh() -> str:
    entries = "\n".join(f"    '{name}:{help}'" for name, help in COMMANDS.items())
    return (
        "# 42space completion (generated)\n"
        "_42space() {\n"
        "  local -a commands\n"
        f"  commands=(\n{entries}\n  )\n"
        "  if (( CURRENT == 2 )); then\n"
        "    _describe 'command' commands\n"
        "  else\n"
        "    case $words[2] in\n"
        "      shell) _values 'action' install uninstall status ;;\n"
        "      recipe) _values 'action' new show approve list ;;\n"
        "      remote) _values 'action' set show status push pull auto-commit auto-push ;;\n"
        "      vscode) _values 'action' list profiles ;;\n"
        "      env) _values 'action' set unset list ;;\n"
        "      path) _values 'action' add remove list ;;\n"
        "      *) _files ;;\n"
        "    esac\n"
        "  fi\n"
        "}\n"
        "(( $+functions[compdef] )) && compdef _42space 42space\n"
    )


def write_shell_files(paths: Paths, cfg: dict) -> None:
    login_mode = cfg["restore"].get("on_login", "background")
    next_scan = paths.shell_dir / "next_scan"
    if not cfg["observe"].get("background_scan", True):
        next_scan.unlink(missing_ok=True)
    elif not next_scan.exists():
        atomic_write(next_scan, "0\n")  # first shell starts a scan
    hook = paths.shell_dir / "hook.sh"
    if cfg["observe"].get("shell_hook", True):
        journal.ensure_raw(paths)
        if not hook.exists() or hook.read_text() != HOOK_SH:
            atomic_write(hook, HOOK_SH)
    else:
        hook.unlink(missing_ok=True)
    files = {
        "init.sh": INIT_SH,
        "stale.sh": STALE_SH,
        "completion.bash": completion_bash(),
        "completion.zsh": completion_zsh(),
        "login_mode": login_mode + "\n",
    }
    for name, content in files.items():
        target = paths.shell_dir / name
        if not target.exists() or target.read_text() != content:
            atomic_write(target, content)


def write_targets(paths: Paths, directories: list[str]) -> None:
    """Directories the shell must create on a fresh machine before anything
    writes through relocation symlinks (read by stale.sh)."""
    target = paths.shell_dir / "targets"
    content = "".join(f"{directory}\n" for directory in directories)
    if not target.exists() or target.read_text() != content:
        atomic_write(target, content)


def render_env_sh(path_entries: list[str], variables: dict[str, str], lazy: dict[str, str] | None = None) -> str:
    lines = [
        "# 42space environment for this machine (generated by `42space sync`; do not edit)",
        "_s42_prepend() {",
        '  while [[ ":$PATH:" == *:"$1":* ]]; do PATH=":$PATH:"; PATH="${PATH//:"$1":/:}"; PATH="${PATH#:}"; PATH="${PATH%:}"; done',
        '  PATH="$1${PATH:+:$PATH}"',
        "}",
    ]
    for entry in reversed(path_entries):
        lines.append(f"_s42_prepend {_quote(entry)}")
    lines.append("export PATH")
    lines.append("unset -f _s42_prepend")
    for key, value in variables.items():
        lines.append(f"export {key}={_quote(value)}")
    for name, script in (lazy or {}).items():
        # Loaded on first use so slow shell libraries (nvm, ...) cost nothing at startup.
        lines.append(f'{name}() {{ unset -f {name}; [ -r {_quote(script)} ] && . {_quote(script)}; {name} "$@"; }}')
    return "\n".join(lines) + "\n"
