# trail-life-makeup-day

One command that turns the Trail Life Connect advancement grid (saved from a browser) into a Woodland Trail makeup-day plan: which lessons to teach, which boys go to which group in which rotation, and which pins that unlocks.

- **Runs on:** Any Linux/macOS/Windows machine with Python 3.8+ (standard library only).
- **Offline:** Python 3 standard library only. No network calls, no AI. It never opens or logs into Connect.
- **Children's data** (saved grid pages, roster, output) stays on the laptop in `~/TrailLife/makeup/` and is never committed. The self-test uses made-up names.

## Contents

| Path | What it is |
|---|---|
| `makeup-day` | Launcher script |
| `makeup_day.py` | Main program: finds saved pages, runs the parser and planner, writes the report |
| `gridparse.py` | Reads the saved Connect grid page |
| `makeup_planner.py` | Planning logic (reference script from the makeup-day audit) |
| `logic-spec.md` | Written spec of the planning logic |
| `install.sh` | Per-user installer (no sudo, no network); `--uninstall` removes the program |
| `config/` | `settings.ini`, `steps.json` (Woodland Trail step list), `meeting-plan.csv` (troop meeting plan, no names) |
| `tests/` | Offline self-test with synthetic pages |

## Setup

Requires Python 3.8+. From this folder:

    ./install.sh

This copies the program to `~/.local/share/makeup-day`, adds `~/.local/bin/makeup-day`, creates `~/TrailLife/makeup/`, and runs the self-test.

## Usage

1. In a browser, open the Connect advancement grid (Woodlands Trail, grid view) and save it as "Web page, complete" into `~/TrailLife/makeup/inbox/`.
2. Run `makeup-day`. The report opens in the browser.

Options: `makeup-day --check`, `--date YYYY-MM-DD`, `--groups N --rotations N`, `--no-open`, or pass specific saved pages. See the usage notes below.

## Test

    bash tests/run_tests.sh

## Environment variables

- `MAKEUP_HOME` (optional): data folder, default `~/TrailLife/makeup`.

Full instructions (options, troubleshooting, hand-filled fallback) are in [USAGE.md](USAGE.md).

## Security

Never commit credentials, tokens, keys, `.env` files, or personal data. Secrets are read from environment variables or the platform's secret store (names only are listed here). Run a secret scan (for example `gitleaks dir .`) before every push.

## License

Licensed under the [MIT License](LICENSE).
