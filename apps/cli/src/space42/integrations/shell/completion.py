"""Tab completion for bash and zsh, generated from the command list."""

from __future__ import annotations

from space42.core.commands import COMMANDS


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
