#!/bin/sh
# Install or upgrade 42space into the persistent HOME. Safe to re-run.
# Does NOT touch your shell rc files: run `42space migrate` (or `42space shell install`) afterwards.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
py="${SPACE42_PYTHON:-python3}"
if ! "$py" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    echo "install: need Python >= 3.11 (set SPACE42_PYTHON)" >&2
    exit 1
fi

"$py" "$here/scripts/build.py"

app_dir="$HOME/.local/share/42space/app"
launcher="$HOME/.local/bin/42space"
mkdir -p "$app_dir" "$HOME/.local/bin" "$HOME/.local/state/42space/backups"

# Replace the old v1 editable pip install (it owned ~/.local/bin/42space).
if [ -e "$launcher" ] && ! grep -q "42space launcher" "$launcher" 2>/dev/null; then
    cp "$launcher" "$HOME/.local/state/42space/backups/42space-launcher.v1"
    if "$py" -m pip show 42space >/dev/null 2>&1; then
        "$py" -m pip uninstall -y -q 42space || true
    fi
fi

cp "$here/dist/42space.pyz" "$app_dir/42space.pyz.new"
mv -f "$app_dir/42space.pyz.new" "$app_dir/42space.pyz"

cat > "$launcher.new" <<'EOF'
#!/bin/sh
# 42space launcher (installed by install.sh). Runs the zipapp with any Python >= 3.11.
app="${SPACE42_APP:-$HOME/.local/share/42space/app/42space.pyz}"
py="${SPACE42_PYTHON:-}"
if [ -z "$py" ]; then
    for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
        if command -v "$candidate" >/dev/null 2>&1; then py=$candidate; break; fi
    done
fi
[ -n "$py" ] || { echo "42space: python3 (>= 3.11) not found" >&2; exit 127; }
exec "$py" -I "$app" "$@"
EOF
chmod 755 "$launcher.new"
mv -f "$launcher.new" "$launcher"

"$launcher" init
echo
echo "42space $("$launcher" --version) installed."
echo "Next:  42space migrate    # review + apply shell integration (shows a diff first)"
echo "       42space doctor"
