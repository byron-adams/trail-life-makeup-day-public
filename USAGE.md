# makeup-day

One command that turns the Trail Life Connect advancement grid (saved from your browser) into a Woodland Trail makeup-day plan: which lessons to teach, which boys go to which group in which rotation, and which pins that unlocks.

- Offline. Python 3 standard library only. No network calls, no AI.
- Connect is only ever *read*, by you, in your own browser. This tool never opens Connect and never logs in.
- Children's data stays on this computer, in ~/TrailLife/makeup. Nothing is uploaded.
- The planning logic is the reference script from the makeup audit (logic spec: logic-spec.md in that folder), unchanged.

## One-time setup (about a minute)

1. In a terminal, from this folder: ./install.sh
   It copies the program to ~/.local/share/makeup-day, adds the launcher ~/.local/bin/makeup-day, creates ~/TrailLife/makeup/, and runs a short offline self-test (made-up names). No sudo.
2. Open ~/TrailLife/makeup/config/settings.ini once and check makeup_date (and groups / rotations if they changed). The meeting plan is already in config/meeting-plan.csv; to refresh it, copy the newest troop plan import.csv over that file.

## Each time (3 steps)

1. In your browser, open the Connect grid (Advancement, Track Advancement, grid view, Woodlands Trail): https://www.traillifeconnect.com/advancement/index?level=wt&style=grid
   Make sure every Fox, Hawk and Mountain Lion shows. If Connect shows one branch at a time, pick a branch and save, then the next branch (seven saves). Just read the page; don't click any notify, email or bell icon.
2. Press Ctrl+S, choose "Web page, complete" (not "HTML only"), and save into ~/TrailLife/makeup/inbox/ . Any file name works.
3. In a terminal, run:

       makeup-day

The report opens in your browser when it finishes. Done.

Make the Thursday plan again after Connect changes? Save the page(s) again and re-run; the newest saved pages win.

## Where the output lands

~/TrailLife/makeup/output/<date-time>/ (and output/latest is always the newest run):

- report.html (open this) and report.md: lessons to teach, who goes to each group and rotation, pin status, the full planner text
- makeup_plan.csv: one row per boy per assigned lesson
- makeup_close_to_pin.csv: every unearned pin and what it still needs
- progress.csv, pins.csv: the data read from the saved page(s) (open these if something looks off)
- planner-output.txt, parse-debug.txt: the raw planner text and a structure summary of the saved page(s)

## Useful options

    makeup-day --check                 read the page(s) only; show what was found, make no plan
    makeup-day PAGE.html [MORE.html]   use specific files (or a folder) instead of the inbox
    makeup-day --date 2027-01-07       another makeup day
    makeup-day --groups 3 --rotations 2
    makeup-day --prefer "Values:Our Faith"     favour a lesson on ties
    makeup-day --planned "Science & Technology:Astronomy"    credit a lesson already scheduled
    makeup-day --no-open               do not open the report

## If the saved page can't be read (hand-filled fallback)

Fill progress.csv and pins.csv by hand (same columns as the files in ~/TrailLife/makeup/output/latest/), put both in the inbox, and run makeup-day. Or pass them directly:

    makeup-day --progress progress.csv --pins pins.csv

If pins.csv is left out, "pin earned" is worked out from the steps.

## Troubleshooting

- "Nothing to read": no saved page in ~/TrailLife/makeup/inbox/. Save the grid page there (step 2).
- "Could not read the saved page(s)": the page was probably saved before the grid finished loading, or with "HTML only". Wait for the grid to show, save again as "Web page, complete". If it still fails, use the hand-filled fallback and keep the saved page and output/<run>/parse-debug.txt so the parser can be fixed.
- "Branch(es) missing": save the grid for each missing branch into the inbox and run again; earlier pages are kept (pages saved within 72 hours of the newest are read together).
- "I could not tell which level ... boys are in": add the new boys to ~/TrailLife/makeup/config/roster.csv (columns trailman,level; names as "Last, First"; levels Fox, Hawk or Mountain Lion).
- A warning about "data checks": the planner found something odd in the data (for example an award date before an earned date). Look at the DATA CHECKS section of the report; it is usually a real Connect data issue, but a misread page shows up here too.
- "The newest saved page is N days old": save a fresh copy.
- "makeup-day: command not found": open a new terminal, or run ~/.local/bin/makeup-day. Fedora adds ~/.local/bin to PATH at login.
- Different folder for the data: set the MAKEUP_HOME environment variable.
- Self-test any time: bash ~/.local/share/makeup-day/tests/run_tests.sh
- Uninstall: ./install.sh --uninstall (your ~/TrailLife/makeup folder is kept).

## What is checked and what is assumed

The page reader looks for the grid (an HTML table or a role="grid" block), works out whether boys are in columns or rows, matches the row labels to the known Woodland Trail step list (config/steps.json), and reads each cell as a date, a check mark, or empty. If Connect adds or renames a step, edit config/steps.json (copy it to ~/TrailLife/makeup/config/ to override the built-in list). Every run prints notes for anything it had to guess.
