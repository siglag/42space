# Security policy

42space downloads and runs software, edits shell startup files and handles
your projects' secret files, so security reports are taken seriously.

## Supported versions

Only the latest release receives fixes. Upgrade with `git pull && ./install.sh`
in your clone.

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately through
[GitHub's private vulnerability reporting](https://github.com/siglag/42space/security/advisories/new)
with:

- what an attacker can do, and what they need first (another user on the same
  machine, control of a download, a malicious commit to an environment repo, …)
- steps to reproduce, and the version (`42space --version`)

You should get a reply within a week. Once a fix is released, the advisory is
published with credit to you, unless you'd rather stay anonymous.

## In scope

- Secret files of synced repos leaking into git, logs or world-readable files
- Anything run without approval: a script recipe whose content changed, or a
  pulled commit that approves itself
- Downloads installed without matching their pinned checksum, or over plain HTTP
- Path traversal from manifests, archives or secret paths
- The command journal recording credentials it should redact
- Shell init that can be made to run commands from untrusted input

Problems in the tools 42space installs (node, VS Code extensions, …) belong to
those projects.
