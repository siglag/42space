"""Shell integration: rc blocks, generated init and env files, completion and the command journal."""

from space42.integrations.shell.completion import completion_bash, completion_zsh
from space42.integrations.shell.rc import (
    BLOCK_END,
    BLOCK_START,
    EXEC_ZSH,
    MAX_BACKUPS,
    backup,
    blocks_installed,
    diff,
    install_blocks,
    remove_blocks,
    render_block,
    update_rc,
    with_block,
    without_block,
)
from space42.integrations.shell.scripts import (
    HOOK_SH,
    INIT_SH,
    STALE_SH,
    render_env_sh,
    write_shell_files,
    write_targets,
)

__all__ = [
    "BLOCK_END",
    "BLOCK_START",
    "EXEC_ZSH",
    "HOOK_SH",
    "INIT_SH",
    "MAX_BACKUPS",
    "STALE_SH",
    "backup",
    "blocks_installed",
    "completion_bash",
    "completion_zsh",
    "diff",
    "install_blocks",
    "remove_blocks",
    "render_block",
    "render_env_sh",
    "update_rc",
    "with_block",
    "without_block",
    "write_shell_files",
    "write_targets",
]
