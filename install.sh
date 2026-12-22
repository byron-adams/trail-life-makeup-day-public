#!/usr/bin/env bash
# Install makeup-day for the current user. No sudo, no network.
#   ./install.sh              install or update (your settings and saved pages are never overwritten)
#   ./install.sh --uninstall  remove the program and launcher (your ~/TrailLife/makeup folder is kept)
set -eu
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APP="$HOME/.local/share/makeup-day"
BIN="$HOME/.local/bin"
DATA="${MAKEUP_HOME:-$HOME/TrailLife/makeup}"

if [ "${1:-}" = "--uninstall" ]; then
  rm -f "$BIN/makeup-day"; rm -rf "$APP"
  echo "Removed $BIN/makeup-day and $APP. Your data folder $DATA was left alone."
  exit 0
fi

command -v python3 >/dev/null || { echo "python3 is required (on Fedora: it is installed by default)." >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || { echo "Python 3.8 or newer is required." >&2; exit 1; }

mkdir -p "$APP/config" "$BIN" "$DATA/inbox" "$DATA/output" "$DATA/config" "$DATA/state"
install -m 0644 "$SRC/makeup_day.py" "$SRC/gridparse.py" "$SRC/makeup_planner.py" "$APP/"
install -m 0644 "$SRC/config/steps.json" "$SRC/config/settings.ini" "$APP/config/"
[ -f "$SRC/config/meeting-plan.csv" ] && install -m 0644 "$SRC/config/meeting-plan.csv" "$APP/config/"
install -m 0644 "$SRC/README.md" "$APP/README.md"
[ -f "$SRC/VERSION" ] && install -m 0644 "$SRC/VERSION" "$APP/VERSION"
rm -rf "$APP/tests"; cp -r "$SRC/tests" "$APP/tests"

# first-time settings and meeting plan: copy only if missing
[ -f "$DATA/config/settings.ini" ]     || cp "$SRC/config/settings.ini" "$DATA/config/settings.ini"
[ -f "$DATA/config/meeting-plan.csv" ] || { [ -f "$SRC/config/meeting-plan.csv" ] && cp "$SRC/config/meeting-plan.csv" "$DATA/config/meeting-plan.csv"; } || true

cat > "$BIN/makeup-day" <<EOF
#!/usr/bin/env bash
exec python3 "$APP/makeup_day.py" "\$@"
EOF
chmod 0755 "$BIN/makeup-day"

echo "Installed."
echo "  Program : $APP"
echo "  Command : $BIN/makeup-day"
echo "  Folders : $DATA/{inbox,output,config,state}"
case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "  NOTE: $BIN is not on your PATH yet. Open a new terminal (Fedora adds it at login), or run: $BIN/makeup-day" ;;
esac
echo "Self-test (made-up names, offline):"
bash "$APP/tests/run_tests.sh" | tail -3
