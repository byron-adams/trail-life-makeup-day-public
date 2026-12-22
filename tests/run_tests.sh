#!/usr/bin/env bash
# Offline self-test with made-up names: builds test pages in several layouts, parses each, compares with the data they were made from.
set -u
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
TOOL="$HERE/.."
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
python3 "$HERE/make_fixtures.py" "$T/fx" --synthetic >/dev/null || exit 1
fail=0
for layout in cols colslevel rows div split mhtml onebig; do
  export MAKEUP_HOME="$T/home-$layout"; mkdir -p "$MAKEUP_HOME/config"
  [ "$layout" = colslevel ] || cp "$T/fx/roster.csv" "$MAKEUP_HOME/config/roster.csv"
  out="$T/out-$layout"
  if python3 "$TOOL/makeup_day.py" --check "$T/fx/$layout" --out "$out" >"$T/log-$layout" 2>&1; then
    a=$(python3 "$HERE/csvdiff.py" "$out/progress.csv" "$T/fx/expected_progress.csv" 2>&1); ra=$?
    b=$(python3 "$HERE/csvdiff.py" "$out/pins.csv" "$T/fx/expected_pins.csv" 2>&1); rb=$?
    if [ $ra -eq 0 ] && [ $rb -eq 0 ]; then echo "PASS  layout=$layout"; else echo "FAIL  layout=$layout"; echo "$a"; echo "$b"; fail=1; fi
  else
    echo "FAIL  layout=$layout (parser error)"; tail -5 "$T/log-$layout"; fail=1
  fi
done
# full run on one layout, and a hand-filled-CSV run; the two must give the same plan
export MAKEUP_HOME="$T/home-full"; mkdir -p "$MAKEUP_HOME/config"; cp "$T/fx/roster.csv" "$MAKEUP_HOME/config/"
python3 "$TOOL/makeup_day.py" "$T/fx/cols" --out "$T/full-pages" --no-open --date 2030-01-01 >/dev/null 2>&1 || { echo "FAIL full run (pages)"; fail=1; }
python3 "$TOOL/makeup_day.py" --progress "$T/fx/expected_progress.csv" --pins "$T/fx/expected_pins.csv" --out "$T/full-hand" --no-open --date 2030-01-01 >/dev/null 2>&1 || { echo "FAIL full run (hand csv)"; fail=1; }
for f in makeup_plan.csv makeup_close_to_pin.csv; do
  python3 "$HERE/csvdiff.py" "$T/full-pages/$f" "$T/full-hand/$f" >/dev/null && echo "PASS  pages vs hand-filled give the same $f" || { echo "FAIL  $f differs"; fail=1; }
done
[ -s "$T/full-pages/report.html" ] && [ -s "$T/full-pages/report.md" ] && echo "PASS  report.html and report.md written" || { echo "FAIL  report missing"; fail=1; }
# no network code
if grep -nE "^\s*(import|from)\s+(socket|urllib|http|ssl|ftplib|smtplib|requests|xmlrpc|telnetlib)\b" "$TOOL"/*.py; then echo "FAIL  network import found"; fail=1; else echo "PASS  no network imports"; fi
[ $fail -eq 0 ] && echo "ALL PASSED" || echo "SOME FAILED"
exit $fail
