#!/bin/sh
# Install or upgrade 42space. The app lives in apps/cli; this keeps `./install.sh` working from the repo root.
exec sh "$(cd "$(dirname "$0")" && pwd)/apps/cli/install.sh" "$@"
