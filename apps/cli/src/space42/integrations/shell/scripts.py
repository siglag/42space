"""Generated shell files: init, the stale-machine check, the journal hook and env.sh.

The per-shell fast path is pure shell: two ``read`` builtins and sourcing a
generated file. Python never runs at shell start unless the machine is out of
date, and then only in the background."""

from __future__ import annotations

from space42.core.paths import Paths
from space42.integrations.shell import journal
from space42.integrations.shell.completion import completion_bash, completion_zsh
from space42.integrations.shell.rc import quote
from space42.lib.fs import atomic_write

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
        lines.append(f"_s42_prepend {quote(entry)}")
    lines.append("export PATH")
    lines.append("unset -f _s42_prepend")
    for key, value in variables.items():
        lines.append(f"export {key}={quote(value)}")
    for name, script in (lazy or {}).items():
        # Loaded on first use so slow shell libraries (nvm, ...) cost nothing at startup.
        lines.append(f'{name}() {{ unset -f {name}; [ -r {quote(script)} ] && . {quote(script)}; {name} "$@"; }}')
    return "\n".join(lines) + "\n"
