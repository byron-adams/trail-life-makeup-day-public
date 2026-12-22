#!/usr/bin/env python3
"""makeup-day: one command from a saved Trail Life Connect grid page to a makeup-day plan.

Python 3 standard library only. No network access, no AI. Everything stays on this computer.

    makeup-day                      newest saved grid pages in the inbox -> plan in the output folder
    makeup-day PAGE.html [...]      use these saved pages (or a folder of them)
    makeup-day --progress P.csv --pins Q.csv     hand-filled files instead of saved pages
    makeup-day --check              only read the page(s) and show what was found; no plan

Folders (default ~/TrailLife/makeup, override with the MAKEUP_HOME environment variable):
    inbox/   put the saved Connect grid page(s) here (or a hand-filled progress.csv + pins.csv)
    output/  one dated folder per run; output/latest points at the newest
    config/  settings.ini, optional meeting-plan.csv, roster.csv, steps.json
    state/   the last good progress.csv / pins.csv (used to remember each boy's level)
"""
import argparse
import configparser
import contextlib
import csv
import datetime
import html
import io
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import gridparse as gp          # noqa: E402
import makeup_planner as mp     # noqa: E402

PAGE_EXT = (".html", ".htm", ".xhtml", ".mhtml", ".mht")
PROGRESS_COLS = ["trailman", "level", "branch", "step_number", "step_name", "completed", "completed_date"]
PINS_COLS = ["trailman", "level", "branch", "branch_pin_earned", "branch_pin_earned_date", "branch_pin_purchased",
             "branch_pin_awarded", "branch_pin_awarded_date", "sylvan_star_earned", "sylvan_star_awarded"]
FENCE = "\x60\x60\x60"
DEFAULT_SETTINGS = """[planner]
; Date of the makeup day (YYYY-MM-DD). Change this each time.
makeup_date = 2026-12-17
groups = 4
rotations = 2
mode = repeat
program_year = 1
; Court of Honor date; leave blank to read it from the meeting plan
coh_date =
; leave blank to use the default (= rotations)
max_missing =
; Meeting plan CSV (default: config/meeting-plan.csv if it exists)
plan =
; Lessons to favour on ties or to credit as already scheduled, written Branch:Step and separated by semicolons
prefer =
planned =

[input]
; Saved pages in the inbox within this many hours of the newest one are read together
window_hours = 72
; Warn when the newest saved page is older than this many days
warn_if_older_days = 7

[output]
; Open the report in the browser when the run finishes (only if a desktop is available)
open_report = yes
"""


def home():
    return os.path.abspath(os.path.expanduser(os.environ.get("MAKEUP_HOME") or "~/TrailLife/makeup"))


def say(msg=""):
    print(msg, flush=True)


def die(msg, code=2):
    print("\nERROR: " + msg, file=sys.stderr)
    sys.exit(code)


# ----------------------------------------------------------------------------- setup
def ensure_dirs(h):
    for d in ("inbox", "output", "config", "state"):
        os.makedirs(os.path.join(h, d), exist_ok=True)
    cfg = os.path.join(h, "config", "settings.ini")
    if not os.path.exists(cfg):
        src = os.path.join(HERE, "config", "settings.ini")
        if os.path.exists(src):
            shutil.copy(src, cfg)
        else:
            with open(cfg, "w") as f:
                f.write(DEFAULT_SETTINGS)
    plan_src = os.path.join(HERE, "config", "meeting-plan.csv")
    plan_dst = os.path.join(h, "config", "meeting-plan.csv")
    if os.path.exists(plan_src) and not os.path.exists(plan_dst):
        shutil.copy(plan_src, plan_dst)


def load_settings(h):
    cp = configparser.ConfigParser(inline_comment_prefixes=None)
    cp.read_string(DEFAULT_SETTINGS)
    try:
        cp.read(os.path.join(h, "config", "settings.ini"))
    except configparser.Error as e:
        die("config/settings.ini could not be read: %s" % e)
    return cp


def load_catalog(h):
    import json
    for p in (os.path.join(h, "config", "steps.json"), os.path.join(HERE, "config", "steps.json"), os.path.join(HERE, "steps.json")):
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                steps = json.load(f)
            bad = [b for b in steps if b not in mp.RULES]
            if bad or set(mp.RULES) - set(steps):
                die("%s must list exactly these branches: %s" % (p, ", ".join(mp.RULES)))
            return gp.Catalog(steps), p
    die("steps.json (the Woodland Trail step list) was not found next to makeup_day.py")


def load_roster(h):
    """name-key -> canonical name, and canonical name -> level; from config/roster.csv and state/last_progress.csv."""
    keys, levels = {}, {}
    for p in (os.path.join(h, "state", "last_progress.csv"), os.path.join(h, "config", "roster.csv")):
        if os.path.exists(p):
            with open(p, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    n, lv = (r.get("trailman") or "").strip(), (r.get("level") or "").strip()
                    if n:
                        keys[gp.name_key(n)] = n
                        if lv:
                            levels[n] = lv
    return keys, levels


# ----------------------------------------------------------------------------- input discovery
def list_pages(paths):
    out = []
    for p in paths:
        p = os.path.expanduser(p)
        if os.path.isdir(p):
            for fn in sorted(os.listdir(p)):
                fp = os.path.join(p, fn)
                if os.path.isfile(fp) and fn.lower().endswith(PAGE_EXT):
                    out.append(fp)
        elif os.path.isfile(p):
            out.append(p)
        else:
            die("not found: %s" % p)
    return out


def pick_inbox_pages(inbox, window_h):
    files = [os.path.join(inbox, f) for f in os.listdir(inbox) if f.lower().endswith(PAGE_EXT) and os.path.isfile(os.path.join(inbox, f))]
    if not files:
        return [], []
    files.sort(key=os.path.getmtime)
    newest = os.path.getmtime(files[-1])
    keep = [f for f in files if newest - os.path.getmtime(f) <= window_h * 3600]
    return keep, [f for f in files if f not in keep]


# ----------------------------------------------------------------------------- parsing pages -> csv rows
def parse_pages(files, cat, roster_keys, notes):
    """Later files override earlier ones for the same boy+branch."""
    records = {}           # (boy, branch) -> dict(steps{n:(st,d)}, htt{y:(st,d)}, pins{code:(st,d)})
    levels = {}
    pages_ok, diag_all = [], []
    for fp in sorted(files, key=os.path.getmtime):
        got = False
        for label, text in gp.read_page_texts(fp):
            try:
                res = gp.parse_page(text, cat, roster_keys, label)
            except gp.GridError as e:
                diag_all.append(str(e))
                continue
            got = True
            diag_all += res["diag"]
            notes += ["%s: %s" % (os.path.basename(fp), w) for w in res["warns"]]
            fresh = set()
            for boy, lvl, br, code, val in res["rows"]:
                if lvl:
                    levels[boy] = lvl
                rec = records.setdefault((boy, br), {"steps": {}, "htt": {}, "pins": {}, "file": None})
                if (boy, br) not in fresh and rec["file"] not in (None, fp):
                    rec["steps"], rec["htt"], rec["pins"] = {}, {}, {}      # a newer page replaces older data for this boy+branch
                fresh.add((boy, br))
                rec["file"] = fp
                kind, key = code
                bucket = rec["steps"] if kind == "step" else rec["htt"] if kind == "htt" else rec["pins"]
                bucket[key] = val
        if got:
            pages_ok.append(fp)
        else:
            notes.append("%s: no advancement grid found in this file (skipped)" % os.path.basename(fp))
    if not records:
        raise gp.GridError("\n".join(diag_all[-12:]) or "no pages could be read")
    return records, levels, pages_ok, diag_all


def records_to_rows(records, levels, roster_levels, cat, notes):
    boys = sorted({b for b, _ in records})
    skipped, unknown, keep = [], [], []
    for b in boys:
        lv = levels.get(b) or roster_levels.get(b)
        if lv in ("Navigator", "Adventurer"):
            skipped.append(b)
            continue
        if lv not in mp.LEVEL_ORDER:
            unknown.append(b)
            continue
        levels[b] = lv
        keep.append(b)
    if unknown:
        e = gp.GridError("I could not tell which level (Fox, Hawk or Mountain Lion) %d boy(s) are in." % len(unknown))
        e.unknown = unknown
        raise e
    if skipped:
        notes.append("%d Navigator/Adventurer boy(s) on the page were left out (Woodland Trail only)" % len(skipped))
    branches = sorted({br for _, br in records})
    prog, pins = [], []
    missing_branch, missing_steps, derived = 0, 0, 0
    # fixed order (branch, then level and name) so the same data always gives the same plan, whatever order the page lists boys in
    keep.sort(key=lambda b: (mp.LEVEL_ORDER[levels[b]], b.lower()))
    for br in cat.steps:
        for b in keep:
            rec = records.get((b, br))
            if rec is None:
                if br in branches:
                    missing_branch += 1
                continue
            names = cat.steps[br]
            ncore, creq, ereq = mp.RULES[br]
            cd = ed = 0
            for n, nm in enumerate(names, 1):
                val = rec["steps"].get(n)
                if val is None:
                    missing_steps += 1
                    val = ("no", "")
                done, d = val[0] == "done", val[1]
                prog.append([b, levels[b], br, n, nm, "yes" if done else "no", d if done else ""])
                if done:
                    cd += n <= ncore
                    ed += n > ncore
            hd = False
            for y, nm in ((1, "Hit the Trail! Activity - Year 1"), (2, "Hit the Trail! Activity - Year 2")):
                val = rec["htt"].get(y, ("no", ""))
                done = val[0] == "done"
                hd = hd or done
                prog.append([b, levels[b], br, "HTT%d" % y, nm, "yes" if done else "no", val[1] if done else ""])
            P = rec["pins"]
            if P:
                g = lambda k: P.get(k, ("no", ""))
                pins.append([b, levels[b], br,
                             "yes" if g("PE")[0] == "done" else "no", g("PE")[1] if g("PE")[0] == "done" else "",
                             "yes" if g("PP")[0] == "done" else "no",
                             "yes" if g("PA")[0] == "done" else "no", g("PA")[1] if g("PA")[0] == "done" else "",
                             "yes" if g("SE")[0] == "done" else "no", "yes" if g("SA")[0] == "done" else "no"])
            else:
                derived += 1
                met = cd >= creq and ed >= ereq and hd
                pins.append([b, levels[b], br, "yes" if met else "no", "", "no", "no", "", "no", "no"])
    if missing_branch:
        notes.append("%d boy+branch combination(s) were not on the saved page(s) and are left out" % missing_branch)
    if missing_steps:
        notes.append("%d step(s) in the step list were not on the page and were counted as not done (steps.json out of date, or a column hidden?)" % missing_steps)
    if derived:
        notes.append("Pin earned/purchased/awarded rows were not found for %d boy+branch combination(s); 'earned' was worked out from the steps "
                     "(this matched Connect on the last hand-built data set), but purchased/awarded are unknown." % derived)
    return prog, pins, branches, keep


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def derive_pins(progress_csv, pins_csv):
    by = {}
    with open(progress_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            by.setdefault((r["trailman"], r["level"], r["branch"]), []).append(r)
    out = []
    for (b, lv, br), rs in by.items():
        if br not in mp.RULES:
            continue
        nc, cr, er = mp.RULES[br]
        cd = sum(1 for r in rs if r["step_number"].isdigit() and int(r["step_number"]) <= nc and mp.yn(r["completed"]))
        ed = sum(1 for r in rs if r["step_number"].isdigit() and int(r["step_number"]) > nc and mp.yn(r["completed"]))
        hd = any(r["step_number"] in mp.HTT_KEYS and mp.yn(r["completed"]) for r in rs)
        out.append([b, lv, br, "yes" if (cd >= cr and ed >= er and hd) else "no", "", "no", "no", "", "no", "no"])
    write_csv(pins_csv, PINS_COLS, out)


# ----------------------------------------------------------------------------- report
LEVEL_SHORT = {"Fox": "F", "Hawk": "H", "Mountain Lion": "ML"}


def build_report(run, meta, planner_text, plan_csv, close_csv):
    with open(plan_csv, newline="", encoding="utf-8") as f:
        plan = list(csv.DictReader(f))
    with open(close_csv, newline="", encoding="utf-8") as f:
        close = list(csv.DictReader(f))
    groups = {}
    for r in plan:
        g = groups.setdefault(r["group"], {"branch": r["branch"], "n": r["step_number"], "step": r["step_name"], "kind": r["step_type"], "rot": {}, "boys": set(), "pins": set()})
        g["rot"].setdefault(r["rotation"], []).append("%s (%s)%s" % (r["trailman"], LEVEL_SHORT.get(r["level"], "?"), "" if r["completes_pin"] == "yes" else " *"))
        g["boys"].add(r["trailman"])
        if r["completes_pin"] == "yes":
            g["pins"].add((r["trailman"], r["branch"]))
    status = {}
    for r in close:
        status[r["status"]] = status.get(r["status"], 0) + 1
    head = [l for l in planner_text.splitlines() if l.startswith(("WOODLAND", "Settings:", "Boys:"))]
    files_line = ("Files in this folder: report.md, report.html, makeup_plan.csv (who goes where), makeup_close_to_pin.csv "
                  "(every unearned pin), progress.csv and pins.csv (the data the plan used), planner-output.txt.")

    md = ["# Makeup day plan - %s" % meta["makeup_date"], "", "Made %s from: %s" % (meta["when"], meta["source"]), ""]
    md += ["    " + l for l in head] + [""]
    hh = ["<h1>Makeup day plan - %s</h1>" % html.escape(meta["makeup_date"]),
          "<p class=small>Made %s from: %s</p>" % (html.escape(meta["when"]), html.escape(meta["source"])),
          "<pre>%s</pre>" % html.escape("\n".join(head))]
    if meta["notes"]:
        md += ["## Things to know", ""] + ["- " + n for n in meta["notes"]] + [""]
        hh.append("<h2>Things to know</h2><ul>%s</ul>" % "".join("<li>%s</li>" % html.escape(n) for n in meta["notes"]))
    md += ["## Lessons to teach", ""]
    hh.append("<h2>Lessons to teach</h2>")
    for gid in sorted(groups):
        g = groups[gid]
        title = "Group %s: %s - step %s %s (%s)" % (gid, g["branch"], g["n"], g["step"], g["kind"])
        sub = "%d boys, completes %d pin(s)" % (len(g["boys"]), len(g["pins"]))
        md += ["### " + title, sub + " (* = progress only, no pin completes)", ""]
        hh.append("<h3>%s</h3><p class=small>%s (* = progress only, no pin completes)</p><table><tr>%s</tr><tr>%s</tr></table>" % (
            html.escape(title), sub,
            "".join("<th>Rotation %s</th>" % html.escape(k) for k in sorted(g["rot"])),
            "".join("<td>%s</td>" % "<br>".join(html.escape(x) for x in sorted(g["rot"][k], key=str.lower)) for k in sorted(g["rot"]))))
        for k in sorted(g["rot"]):
            md.append("- Rotation %s: %s" % (k, "; ".join(sorted(g["rot"][k], key=str.lower))))
        md.append("")
    md += ["## Status of every unearned pin", ""] + ["- %s: %d" % (k, v) for k, v in sorted(status.items())] + [""]
    hh.append("<h2>Status of every unearned pin</h2><ul>%s</ul>" % "".join("<li>%s: %d</li>" % (html.escape(k), v) for k, v in sorted(status.items())))
    md += ["## Full planner report", "", FENCE, planner_text.rstrip(), FENCE, "", files_line, ""]
    hh.append("<h2>Full planner report</h2><pre>%s</pre><p class=small>%s</p>" % (html.escape(planner_text.rstrip()), html.escape(files_line)))
    css = ("body{font-family:system-ui,sans-serif;max-width:60rem;margin:1.5rem auto;padding:0 1rem;color:#222}"
           "table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:.3rem .6rem;vertical-align:top;text-align:left}"
           "pre{background:#f5f5f5;padding:.7rem;overflow:auto;font-size:.85rem}.small{color:#555;font-size:.9rem}")
    with open(os.path.join(run, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(os.path.join(run, "report.html"), "w", encoding="utf-8") as f:
        f.write("<!doctype html><meta charset=utf-8><title>Makeup day plan</title><style>%s</style>\n%s" % (css, "\n".join(hh)))


# ----------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="makeup-day", description="Saved Connect grid page(s) -> Woodland Trail makeup-day plan. Offline, no AI.")
    ap.add_argument("pages", nargs="*", help="saved grid page(s) or a folder of them (default: the inbox)")
    ap.add_argument("--progress", help="hand-filled progress.csv (skips the page parser)")
    ap.add_argument("--pins", help="hand-filled pins.csv (with --progress)")
    ap.add_argument("--check", action="store_true", help="only read the page(s), print what was found, write the CSVs; no plan")
    ap.add_argument("--date", help="makeup day YYYY-MM-DD (default: settings.ini)")
    ap.add_argument("--groups", type=int)
    ap.add_argument("--rotations", type=int)
    ap.add_argument("--mode", choices=("repeat", "distinct"))
    ap.add_argument("--program-year", type=int)
    ap.add_argument("--coh-date")
    ap.add_argument("--max-missing", type=int)
    ap.add_argument("--plan", help="meeting plan CSV (default: config/meeting-plan.csv)")
    ap.add_argument("--prefer", action="append", default=[], metavar="BRANCH:STEP")
    ap.add_argument("--planned", action="append", default=[], metavar="BRANCH:STEP")
    ap.add_argument("--no-sweep", action="store_true", help="skip the extra-groups table (faster)")
    ap.add_argument("--out", help="output folder (default: output/<date-time> under the makeup folder)")
    ap.add_argument("--no-open", action="store_true", help="do not open the report when finished")
    a = ap.parse_args(argv)

    h = home()
    ensure_dirs(h)
    st = load_settings(h)
    cat, _cat_path = load_catalog(h)
    notes = []
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run = os.path.abspath(a.out) if a.out else os.path.join(h, "output", stamp)
    os.makedirs(run, exist_ok=True)
    say("makeup-day  (folder: %s)" % h)

    # ---- 1. data
    progress_csv = os.path.join(run, "progress.csv")
    pins_csv = os.path.join(run, "pins.csv")
    src_desc = ""
    hand = a.progress
    inbox = os.path.join(h, "inbox")
    pages = []
    if not hand and not a.pages:
        pages, old = pick_inbox_pages(inbox, float(st["input"]["window_hours"]))
        if not pages and os.path.exists(os.path.join(inbox, "progress.csv")):
            hand = os.path.join(inbox, "progress.csv")
            if not a.pins and os.path.exists(os.path.join(inbox, "pins.csv")):
                a.pins = os.path.join(inbox, "pins.csv")
        elif not pages:
            die("Nothing to read. Save the Connect grid page into\n  %s\n(open it in your browser, then Ctrl+S, 'Web page, complete'), or put a hand-filled "
                "progress.csv and pins.csv there, then run makeup-day again." % inbox)
        if old:
            notes.append("%d older saved page(s) in the inbox were ignored (more than %s hours older than the newest)" % (len(old), st["input"]["window_hours"]))
    elif a.pages:
        pages = list_pages(a.pages)
        if not pages:
            die("no .html/.htm/.mhtml files found in: %s" % " ".join(a.pages))

    if hand:
        if not os.path.exists(hand):
            die("not found: %s" % hand)
        if os.path.abspath(hand) != progress_csv:
            shutil.copy(hand, progress_csv)
        if a.pins:
            if os.path.abspath(a.pins) != pins_csv:
                shutil.copy(a.pins, pins_csv)
        else:
            derive_pins(progress_csv, pins_csv)
            notes.append("No pins.csv was given; 'pin earned' was worked out from the steps.")
        src_desc = "hand-filled files (%s)" % os.path.basename(hand)
    else:
        newest = max(os.path.getmtime(p) for p in pages)
        age = (time.time() - newest) / 86400.0
        if age > float(st["input"]["warn_if_older_days"]):
            notes.append("The newest saved page is %.0f days old. Save a fresh copy of the Connect grid for current data." % age)
        keys, rlevels = load_roster(h)
        try:
            records, levels, ok, diag = parse_pages(pages, cat, keys, notes)
            prog, pins_rows, branches, boys = records_to_rows(records, levels, rlevels, cat, notes)
        except gp.GridError as e:
            if getattr(e, "unknown", None):
                rp = os.path.join(h, "config", "roster.csv")
                have = set()
                if os.path.exists(rp):
                    with open(rp, newline="", encoding="utf-8") as f:
                        have = {r.get("trailman", "").strip() for r in csv.DictReader(f)}
                new_file = not os.path.exists(rp)
                with open(rp, "a", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    if new_file:
                        w.writerow(["trailman", "level"])
                    for n in e.unknown:
                        if n not in have:
                            w.writerow([n, ""])
                die("%s\nThe page does not say. I added them to\n  %s\nOpen that file, type Fox, Hawk or Mountain Lion in the 'level' column for each name "
                    "(this is a one-time step; later runs remember it), then run makeup-day again." % (e, rp))
            dbg = os.path.join(run, "parse-debug.txt")
            with open(dbg, "w", encoding="utf-8") as f:
                f.write(str(e) + "\n")
            die("Could not read the saved page(s).\n%s\n\nWhat to do: (1) make sure you saved the grid page with the branch showing and "
                "all boys listed (Ctrl+S, 'Web page, complete'); (2) or fill progress.csv + pins.csv by hand and run:\n"
                "  makeup-day --progress progress.csv --pins pins.csv\nA structure summary is in %s" % (e, dbg))
        missing = [b for b in mp.RULES if b not in branches]
        if missing:
            notes.append("These branches were NOT on the saved page(s): %s. Save one page per branch (pick the branch in Connect, then save)." % ", ".join(missing))
            if not a.check:
                die("Branch(es) missing from the saved pages: %s.\nSave the grid page once for each missing branch into the inbox "
                    "(%s), then run makeup-day again. Pages already there are kept." % (", ".join(missing), inbox))
        write_csv(progress_csv, PROGRESS_COLS, prog)
        write_csv(pins_csv, PINS_COLS, pins_rows)
        with open(os.path.join(run, "parse-debug.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(diag) + "\n")
        src_desc = "%d saved page(s): %s" % (len(ok), ", ".join(os.path.basename(p) for p in ok))
        say("Read %s" % src_desc)
        say("  %d boys, %d branch(es): %s" % (len(boys), len(branches), ", ".join(branches)))

    if a.check:
        for n in notes:
            say("  note: " + n)
        say("Wrote %s and %s (no plan made: --check)" % (progress_csv, pins_csv))
        return 0

    # ---- 2. settings -> planner args
    pl = st["planner"]
    makeup_date = a.date or pl["makeup_date"]
    try:
        md_ = datetime.date.fromisoformat(makeup_date)
    except ValueError:
        die("makeup date %r is not YYYY-MM-DD (see config/settings.ini)" % makeup_date)
    if md_ < datetime.date.today():
        notes.append("The makeup date %s is in the past. Set makeup_date in config/settings.ini (or use --date) if that is not what you want." % makeup_date)
    plan = a.plan or pl.get("plan") or os.path.join(h, "config", "meeting-plan.csv")
    if not os.path.exists(plan):
        if a.plan or pl.get("plan"):
            die("meeting plan not found: %s" % plan)
        plan = None
        notes.append("No meeting plan (config/meeting-plan.csv): lessons already scheduled for later meetings are NOT credited.")
    args = [progress_csv, pins_csv,
            "--groups", str(a.groups or int(pl["groups"])), "--rotations", str(a.rotations or int(pl["rotations"])),
            "--mode", a.mode or pl["mode"], "--program-year", str(a.program_year or int(pl["program_year"])),
            "--makeup-date", makeup_date, "--out", os.path.join(run, "makeup")]
    if plan:
        args += ["--plan", plan]
    coh = a.coh_date or pl.get("coh_date")
    if coh:
        args += ["--coh-date", coh]
    mm = a.max_missing if a.max_missing is not None else (int(pl["max_missing"]) if pl.get("max_missing") else None)
    if mm is not None:
        args += ["--max-missing", str(mm)]
    for x in a.prefer + [s.strip() for s in pl.get("prefer", "").split(";") if s.strip()]:
        args += ["--prefer", x]
    for x in a.planned + [s.strip() for s in pl.get("planned", "").split(";") if s.strip()]:
        args += ["--planned", x]
    if a.no_sweep:
        args.append("--no-sweep")

    # ---- 3. planner
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            mp.main(args)
    except SystemExit as e:
        if e.code not in (0, None):
            die("The planner stopped: %s\nThe data it was given is in %s" % (e.code, run))
    text = buf.getvalue()
    with open(os.path.join(run, "planner-output.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    if any(l.startswith("DATA CHECKS") and "0 issue" not in l for l in text.splitlines()):
        notes.append("The planner's data checks found issue(s); see the DATA CHECKS section of the report. A page that was read wrongly shows up there.")

    meta = {"makeup_date": makeup_date, "when": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "source": src_desc, "notes": notes}
    # the planner names its files <out>_plan.csv; give them plain names in the run folder
    for suffix in ("plan", "close_to_pin"):
        pass
    build_report(run, meta, text, os.path.join(run, "makeup_plan.csv"), os.path.join(run, "makeup_close_to_pin.csv"))

    # ---- 4. remember
    shutil.copy(progress_csv, os.path.join(h, "state", "last_progress.csv"))
    shutil.copy(pins_csv, os.path.join(h, "state", "last_pins.csv"))
    latest = os.path.join(h, "output", "latest")
    if not a.out:
        try:
            if os.path.islink(latest) or os.path.exists(latest):
                os.remove(latest)
            os.symlink(run, latest)
        except OSError:
            pass
    report = os.path.join(run, "report.html")
    say("")
    for l in text.splitlines():
        if l.startswith(("RESULT:", "Boys:", "DATA CHECKS")):
            say(l)
    for n in notes:
        say("  note: " + n)
    say("\nDone. Report:  %s\nAll files:     %s" % (report, run))
    if st["output"].get("open_report", "yes").lower() in ("yes", "true", "1") and not a.no_open and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and sys.stdout.isatty():
        try:
            subprocess.Popen(["xdg-open", report], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
