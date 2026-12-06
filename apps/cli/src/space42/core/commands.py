"""Every command with its one-line description: shared by the parser, the help and shell completion."""

from __future__ import annotations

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
    "tui": "interactive console: run any command, see its output and the inbox",
    "clean": "clear caches programs rebuild (browsers)",
}
