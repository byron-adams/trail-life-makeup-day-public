#!/usr/bin/env python3
"""Woodland Trail makeup-day planner.

Reference implementation of logic-spec.md. Pure Python 3, standard library only.

Usage (minimum):
    python3 makeup_planner.py progress.csv pins.csv
Typical:
    python3 makeup_planner.py progress.csv pins.csv --plan import.csv \
        --makeup-date 2026-12-17 --groups 4 --rotations 2 --out output/makeup

Reads the two Trail Life Connect grid exports (see logic-spec.md for columns),
checks them, works out what each boy is missing for each unearned branch pin,
and picks the set of makeup lessons (groups) that unlocks the most pins.
Writes <out>_plan.csv (who goes where) and <out>_close_to_pin.csv (every
unearned pin and what it still needs). No network, no AI.
"""
import argparse
import csv
import datetime
import itertools
import os
import re
import sys
from collections import Counter, defaultdict

# branch -> (number of core steps listed, core steps required, elective steps required)
# Core steps are step_number 1..N; every higher numeric step is an elective.
# Every branch also needs 1 Hit the Trail (step_number HTT1 or HTT2). Sylvan Star uses the same counts.
RULES = {
    "Heritage": (4, 2, 1),
    "Hobbies": (2, 1, 2),
    "Life Skills": (6, 3, 1),
    "Outdoor Skills": (6, 3, 1),
    "Science & Technology": (4, 2, 1),
    "Sports & Fitness": (4, 2, 1),
    "Values": (6, 3, 1),
}
EXPECTED_STEPS = {  # numbered steps per branch (core + elective), for the sanity check
    "Heritage": 12, "Hobbies": 6, "Life Skills": 14, "Outdoor Skills": 12,
    "Science & Technology": 10, "Sports & Fitness": 10, "Values": 15,
}
LEVEL_ORDER = {"Fox": 0, "Hawk": 1, "Mountain Lion": 2}
HTT_KEYS = ("HTT1", "HTT2")


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def norm(s):
    s = (s or "").lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", s)


def yn(s):
    return (s or "").strip().lower() in ("yes", "y", "true", "1")


class Pin:
    """One boy + one branch at his current level."""

    def __init__(self, boy, level, branch):
        self.boy, self.level, self.branch = boy, level, branch
        self.steps = {}          # step_number(int) -> dict(name, done, date)
        self.htt = {}            # 'HTT1'/'HTT2' -> done
        self.earned = False
        self.row = None          # pins.csv row
        self.planned = []        # step numbers credited from the meeting plan
        self.n_core, self.core_req, self.elec_req = RULES[branch]

    # ---- raw counts (what Connect shows today)
    def core_done(self):
        return sum(1 for n, s in self.steps.items() if n <= self.n_core and s["done"])

    def elec_done(self):
        return sum(1 for n, s in self.steps.items() if n > self.n_core and s["done"])

    def htt_done(self):
        return any(self.htt.values())

    def rule_met(self):
        return (self.core_done() >= self.core_req and self.elec_done() >= self.elec_req
                and self.htt_done())

    # ---- needs after planned (already scheduled) lessons are credited
    def credited(self, n):
        return self.steps[n]["done"] or n in self.planned

    def need_core(self):
        c = sum(1 for n in self.steps if n <= self.n_core and self.credited(n))
        return max(0, self.core_req - c)

    def need_elec(self):
        e = sum(1 for n in self.steps if n > self.n_core and self.credited(n))
        return max(0, self.elec_req - e)

    def need(self):
        return self.need_core() + self.need_elec()

    def raw_need(self):
        return max(0, self.core_req - self.core_done()) + max(0, self.elec_req - self.elec_done())

    def open_steps(self, kind):
        """Step numbers a boy could still do, of kind 'core' or 'elec'."""
        out = []
        for n in sorted(self.steps):
            if self.credited(n):
                continue
            if (kind == "core") == (n <= self.n_core):
                out.append(n)
        return out


# ----------------------------------------------------------------------------- loading
def load(progress_path, pins_path):
    warnings = []
    pins = {}
    with open(progress_path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        need_cols = {"trailman", "level", "branch", "step_number", "step_name", "completed", "completed_date"}
        if not need_cols <= set(rd.fieldnames or []):
            sys.exit("progress.csv is missing columns: %s" % sorted(need_cols - set(rd.fieldnames or [])))
        for r in rd:
            b = r["branch"].strip()
            if b not in RULES:
                warnings.append("Unknown branch %r (row skipped)" % b)
                continue
            key = (r["trailman"].strip(), b)
            p = pins.get(key)
            if p is None:
                p = pins[key] = Pin(key[0], r["level"].strip(), b)
            elif p.level != r["level"].strip():
                warnings.append("%s %s: level differs between rows (%s vs %s)" % (key[0], b, p.level, r["level"]))
            sn = r["step_number"].strip()
            done = yn(r["completed"])
            d = r["completed_date"].strip()
            if sn in HTT_KEYS:
                if sn in p.htt:
                    warnings.append("%s %s: duplicate %s row" % (key[0], b, sn))
                p.htt[sn] = done
            else:
                try:
                    n = int(sn)
                except ValueError:
                    warnings.append("Bad step_number %r for %s %s" % (sn, key[0], b))
                    continue
                if n in p.steps:
                    warnings.append("%s %s: duplicate step %d" % (key[0], b, n))
                p.steps[n] = {"name": r["step_name"].strip(), "done": done, "date": parse_date(d), "raw_date": d}
                if done and d and parse_date(d) is None:
                    warnings.append("%s %s step %d: unparseable date %r" % (key[0], b, n, d))
                if (not done) and d:
                    warnings.append("%s %s step %d: date but not completed" % (key[0], b, n))
    with open(pins_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            key = (r["trailman"].strip(), r["branch"].strip())
            p = pins.get(key)
            if p is None:
                warnings.append("pins.csv row has no progress rows: %s / %s" % key)
                continue
            p.row = r
            p.earned = yn(r["branch_pin_earned"])
    for key, p in pins.items():
        if p.row is None:
            warnings.append("No pins.csv row for %s / %s" % key)
    return pins, warnings


def data_checks(pins, today=None):
    """Sanity checks on the hand-captured data. Returns a list of strings (empty = clean)."""
    out = []
    boys = {p.boy for p in pins.values()}
    branches = Counter(p.branch for p in pins.values())
    for b in RULES:
        if branches[b] != len(boys):
            out.append("Branch %s has %d boys, expected %d" % (b, branches[b], len(boys)))
    levels = {}
    for p in pins.values():
        levels.setdefault(p.boy, set()).add(p.level)
        if p.level not in LEVEL_ORDER:
            out.append("%s: level %r is not Fox/Hawk/Mountain Lion" % (p.boy, p.level))
    for boy, ls in levels.items():
        if len(ls) > 1:
            out.append("%s has more than one level: %s" % (boy, sorted(ls)))
    for p in pins.values():
        if len(p.steps) != EXPECTED_STEPS[p.branch]:
            out.append("%s %s: %d numbered steps, expected %d" % (p.boy, p.branch, len(p.steps), EXPECTED_STEPS[p.branch]))
        if set(p.htt) != set(HTT_KEYS):
            out.append("%s %s: Hit the Trail rows %s" % (p.boy, p.branch, sorted(p.htt)))
        if p.row is not None:
            if p.rule_met() != p.earned:
                out.append("%s %s: pin-earned flag is %s but the step counts say %s (core %d/%d, elective %d/%d, HTT %s)" % (
                    p.boy, p.branch, "yes" if p.earned else "no", "earned" if p.rule_met() else "not earned",
                    p.core_done(), p.core_req, p.elec_done(), p.elec_req, "yes" if p.htt_done() else "no"))
            r = p.row
            e, pu, aw = yn(r["branch_pin_earned"]), yn(r["branch_pin_purchased"]), yn(r["branch_pin_awarded"])
            if (pu and not e) or (aw and not pu) or (aw and not e):
                out.append("%s %s: earned/purchased/awarded flags out of order (%s/%s/%s)" % (p.boy, p.branch, e, pu, aw))
            ed, ad = parse_date(r.get("branch_pin_earned_date")), parse_date(r.get("branch_pin_awarded_date"))
            if e and ed is None:
                out.append("%s %s: pin earned but no earned date" % (p.boy, p.branch))
            if ed and ad and ad < ed:
                out.append("%s %s: awarded date %s is before earned date %s" % (p.boy, p.branch, ad, ed))
            if yn(r.get("sylvan_star_earned")) and not e:
                out.append("%s %s: Sylvan Star earned but branch pin not earned" % (p.boy, p.branch))
            if e:  # earned date should not precede the date the rule was first met
                dates = lambda ns: sorted(p.steps[n]["date"] for n in ns if p.steps[n]["done"] and p.steps[n]["date"])
                core = dates([n for n in p.steps if n <= p.n_core])
                el = dates([n for n in p.steps if n > p.n_core])
                if len(core) >= p.core_req and len(el) >= p.elec_req and ed:
                    met = max(core[p.core_req - 1], el[p.elec_req - 1] if p.elec_req else core[0])
                    if ed < met:
                        out.append("%s %s: earned date %s is before the last needed step date %s" % (p.boy, p.branch, ed, met))
    if today:
        fut = [(p.boy, p.branch, n) for p in pins.values() for n, s in p.steps.items() if s["date"] and s["date"] > today]
        if fut:
            out.append("%d step dates are after today (%s): e.g. %s" % (len(fut), today, fut[0]))
    return out


# ----------------------------------------------------------------------------- meeting plan
def read_plan(plan_path, pins, makeup_date, coh_date_arg):
    """Return (planned_steps {(branch, step_no): label}, coh_date or None, notes[])."""
    notes = []
    known = {}
    for p in pins.values():
        for n, s in p.steps.items():
            known[(p.branch, norm(s["name"]))] = n
    coh = coh_date_arg
    rows = []
    with open(plan_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = parse_date(r.get("date"))
            if d:
                rows.append((d, r))
    if coh is None:
        cands = sorted(d for d, r in rows if "court of honor" in (r.get("meeting status") or "").lower() and d > makeup_date)
        coh = cands[0] if cands else None
    planned = {}
    if coh is None:
        notes.append("Court of Honor date not found; no planned lessons were credited.")
        return planned, None, notes
    for d, r in sorted(rows, key=lambda x: x[0]):
        if d == makeup_date and (r.get("program group") or "").strip() == "Woodland Trail" and (r.get("step name") or "").strip() not in ("", "TBD"):
            notes.append("Plan has %s - %s on the makeup day itself; the makeup replaces it (not credited)." % (r.get("branch"), r.get("step name")))
        if not (makeup_date < d < coh):
            continue
        if (r.get("program group") or "").strip() != "Woodland Trail" or (r.get("meeting status") or "").strip() != "Meeting":
            continue
        b, sname = (r.get("branch") or "").strip(), (r.get("step name") or "").strip()
        n = known.get((b, norm(sname)))
        label = "%s %s: %s - %s" % (d.isoformat(), b, sname, "proposed" if "proposed" in (r.get("notes") or "").lower() else "set")
        if n is None:
            notes.append("Plan row not matched to a step (ignored): %s" % label)
            continue
        planned[(b, n)] = label
    return planned, coh, notes


# ----------------------------------------------------------------------------- optimiser
class Lesson:
    def __init__(self, branch, n, name, kind, year_penalty):
        self.branch, self.n, self.name, self.kind, self.year_penalty = branch, n, name, kind, year_penalty
        self.key = (branch, n)

    def __repr__(self):
        return "%s #%d %s" % (self.branch, self.n, self.name)


def year_penalty(name, program_year):
    m = re.search(r"year\s*(\d)", name.lower())
    return 0 if (not m or int(m.group(1)) == program_year) else 1


def build_candidates(targets, program_year):
    """Lessons that would help at least one target pin."""
    cands = {}
    for p in targets:
        for kind, need in (("core", p.need_core()), ("elec", p.need_elec())):
            if need <= 0:
                continue
            for n in p.open_steps(kind):
                k = (p.branch, n)
                if k not in cands:
                    nm = p.steps[n]["name"]
                    cands[k] = Lesson(p.branch, n, nm, kind, year_penalty(nm, program_year))
    return list(cands.values())


class Evaluator:
    """Scores a plan: a list of (lesson, rotations_offered). Each boy attends at most one lesson per
    rotation, never the same lesson twice, and picks the attendance that completes the most pins."""

    def __init__(self, targets, rotations, prefer=()):
        self.R = rotations
        self.prefer = set(prefer)   # (branch, step_no) lessons favoured on exact ties
        self.by_boy = defaultdict(list)
        for p in targets:
            self.by_boy[p.boy].append(p)
        self.cache = {}

    def boy_best(self, boy, offered):
        """offered: tuple of (lesson, frozenset(rotations)) relevant to this boy. Returns (score, choice)."""
        key = (boy, tuple((l.key, tuple(sorted(r))) for l, r in offered))
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        best = ((-1, 0, 0), ())
        per_rot = []
        for r in range(self.R):
            per_rot.append([None] + [(l, r) for l, rs in offered if r in rs])
        for combo in itertools.product(*per_rot):
            chosen = [c for c in combo if c]
            lessons = [c[0] for c in chosen]
            if len({l.key for l in lessons}) != len(lessons):
                continue
            sc = self.score(boy, lessons)
            if sc > best[0]:
                best = (sc, tuple(chosen))
        self.cache[key] = best
        return best

    def score(self, boy, lessons):
        done_pins = ready = progress = 0
        by_branch = defaultdict(list)
        for l in lessons:
            by_branch[l.branch].append(l)
        for p in self.by_boy[boy]:
            ls = by_branch.get(p.branch, [])
            c = sum(1 for l in ls if l.kind == "core" and not p.credited(l.n))
            e = sum(1 for l in ls if l.kind == "elec" and not p.credited(l.n))
            useful = min(c, p.need_core()) + min(e, p.need_elec())
            progress += useful
            if useful == p.need():
                done_pins += 1
                if p.htt_done():
                    ready += 1
        return (done_pins, ready, progress)

    def plan_score(self, plan):
        tot = [0, 0, 0]
        pen = 0
        for l, _ in plan:
            pen += l.year_penalty * 1000 + l.n - (500 if l.key in self.prefer else 0)
        rel = defaultdict(list)
        for l, rs in plan:
            rel[l.branch].append((l, rs))
        for boy, plist in self.by_boy.items():
            branches = {p.branch for p in plist}
            offered = tuple(x for b in sorted(branches) for x in rel.get(b, []))
            if not offered:
                continue
            sc, _ = self.boy_best(boy, offered)
            for i in range(3):
                tot[i] += sc[i]
        return (tot[0], tot[1], tot[2], -pen)

    def assignments(self, plan):
        res = {}
        rel = defaultdict(list)
        for l, rs in plan:
            rel[l.branch].append((l, rs))
        for boy, plist in self.by_boy.items():
            branches = {p.branch for p in plist}
            offered = tuple(x for b in sorted(branches) for x in rel.get(b, []))
            if offered:
                res[boy] = self.boy_best(boy, offered)[1]
        return res


def optimise(cands, ev, groups, rotations, mode, starts=12):
    """Greedy build + swap hill-climb from several starts. mode 'repeat': each group runs one lesson in
    every rotation (G lessons). mode 'distinct': each group runs a different lesson each rotation (G*R)."""
    allrot = frozenset(range(rotations))
    if mode == "repeat":
        slots = [allrot] * groups
    else:
        slots = [frozenset([r]) for r in range(rotations) for _ in range(groups)]
    if not cands:
        return []

    def mk(plan):
        return [(l, slots[i]) for i, l in enumerate(plan) if l is not None]

    def sc(plan):
        return ev.plan_score(mk(plan))

    solo = sorted(cands, key=lambda l: (sc([l] + [None] * (len(slots) - 1)), -l.n), reverse=True)
    best_plan, best_sc = None, None
    for first in solo[:starts]:
        plan = [first] + [None] * (len(slots) - 1)
        for i in range(1, len(slots)):
            pick, psc = None, sc(plan)
            for l in cands:
                if l in plan:
                    continue
                plan[i] = l
                s = sc(plan)
                if s > psc:
                    pick, psc = l, s
            plan[i] = pick
        improved = True
        while improved:
            improved = False
            cur = sc(plan)
            for i in range(len(slots)):
                keep = plan[i]
                for l in [None] + cands:
                    if l is not None and l in plan:
                        continue
                    plan[i] = l
                    s = sc(plan)
                    if s > cur:
                        cur, keep, improved = s, l, True
                plan[i] = keep
        s = sc(plan)
        if best_sc is None or s > best_sc:
            best_plan, best_sc = list(plan), s
    return mk(best_plan)


def balance_rotations(plan, assign, rotations):
    """In 'repeat' mode a boy's lessons can go in any rotation; spread boys so rotations are even."""
    load = Counter()
    out = {}
    for boy in sorted(assign, key=lambda b: -len(assign[b])):
        ch = assign[boy]
        lessons = [l for l, _ in ch]
        best = None
        for perm in itertools.permutations(range(rotations), len(lessons)):
            ok = all(r in dict((id(l), rs) for l, rs in plan if id(l) == id(ll))[id(ll)] for ll, r in zip(lessons, perm))
            if not ok:
                continue
            worst = max(load[(l.key, r)] + 1 for l, r in zip(lessons, perm))
            tot = sum(load[(l.key, r)] for l, r in zip(lessons, perm))
            if best is None or (worst, tot) < best[0]:
                best = ((worst, tot), perm)
        if best:
            for l, r in zip(lessons, best[1]):
                load[(l.key, r)] += 1
            out[boy] = list(zip(lessons, best[1]))
    return out


# ----------------------------------------------------------------------------- reporting
def short(branch):
    return {"Science & Technology": "Sci&Tech", "Sports & Fitness": "Sports&Fit"}.get(branch, branch)


def missing_text(p):
    parts = []
    if p.need_core():
        parts.append("%d core" % p.need_core())
    if p.need_elec():
        parts.append("%d elective" % p.need_elec())
    return " + ".join(parts) if parts else "none"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Woodland Trail makeup-day planner")
    ap.add_argument("progress", help="progress.csv from the Connect grid export")
    ap.add_argument("pins", help="pins.csv from the Connect grid export")
    ap.add_argument("--groups", type=int, default=4, help="concurrent groups (default 4)")
    ap.add_argument("--rotations", type=int, default=2, help="rotations in the session (default 2 = about 40 min each in 90 min)")
    ap.add_argument("--mode", choices=("repeat", "distinct"), default="repeat",
                    help="repeat: each group runs ONE lesson in every rotation (fewer lessons to prepare). "
                         "distinct: each group runs a different lesson each rotation")
    ap.add_argument("--max-missing", type=int, default=None, help="max meeting steps still missing for a pin to count as reachable (default = rotations)")
    ap.add_argument("--plan", help="meeting plan import.csv; lessons dated after --makeup-date and before the Court of Honor are credited")
    ap.add_argument("--planned", action="append", default=[], metavar="BRANCH:STEP",
                    help="credit one already-scheduled lesson, e.g. 'Science & Technology:Astronomy' (repeatable)")
    ap.add_argument("--makeup-date", default="2026-12-17", help="makeup day, YYYY-MM-DD")
    ap.add_argument("--coh-date", default=None, help="Court of Honor date YYYY-MM-DD (default: found in --plan, else unknown)")
    ap.add_argument("--prefer", action="append", default=[], metavar="BRANCH:STEP",
                    help="favour this lesson when options are otherwise tied, e.g. the lesson already planned for makeup night (repeatable)")
    ap.add_argument("--no-sweep", action="store_true", help="skip the 'pins unlocked for 1..groups+1 groups' table (faster)")
    ap.add_argument("--program-year", type=int, default=1, help="program year (1 or 2) used to prefer matching 'Year N' steps on ties")
    ap.add_argument("--today", default=None, help="date used for the future-date check (default: the makeup date)")
    ap.add_argument("--out", default="makeup", help="output prefix for the CSV files (default ./makeup)")
    ap.add_argument("--quiet-checks", action="store_true", help="do not print the data-check section")
    a = ap.parse_args(argv)

    makeup = datetime.date.fromisoformat(a.makeup_date)
    coh_arg = datetime.date.fromisoformat(a.coh_date) if a.coh_date else None
    today = datetime.date.fromisoformat(a.today) if a.today else makeup
    R, G = a.rotations, a.groups
    max_missing = a.max_missing if a.max_missing is not None else R

    pins, warns = load(a.progress, a.pins)
    checks = warns + data_checks(pins, today)
    boys = sorted({p.boy for p in pins.values()}, key=lambda b: (LEVEL_ORDER.get(next(p.level for p in pins.values() if p.boy == b), 9), b.lower()))
    level_of = {p.boy: p.level for p in pins.values()}

    # planned lessons
    planned, coh, notes = {}, coh_arg, []
    if a.plan:
        planned, coh, notes = read_plan(a.plan, pins, makeup, coh_arg)
    for spec in a.planned:
        b, _, sname = spec.partition(":")
        hit = None
        for p in pins.values():
            if p.branch == b.strip():
                for n, s in p.steps.items():
                    if norm(s["name"]) == norm(sname):
                        hit = n
                break
        if hit is None:
            sys.exit("--planned %r does not match a branch:step" % spec)
        planned[(b.strip(), hit)] = "manual: %s: %s" % (b.strip(), sname.strip())
    for p in pins.values():
        p.planned = [n for (b, n) in planned if b == p.branch and n in p.steps and not p.steps[n]["done"]]

    unearned = [p for p in pins.values() if not p.earned]
    done_ready = [p for p in unearned if p.need() == 0]                       # meeting steps all done (after plan)
    targets = [p for p in unearned if 0 < p.need() <= max_missing]
    far = [p for p in unearned if p.need() > max_missing]

    cands = build_candidates(targets, a.program_year)
    prefer = []
    for spec in a.prefer:
        b, _, sname = spec.partition(":")
        for p in pins.values():
            if p.branch == b.strip():
                prefer += [(b.strip(), n) for n, s in p.steps.items() if norm(s["name"]) == norm(sname)]
                break
    ev = Evaluator(targets, R, prefer)
    plan = optimise(cands, ev, G, R, a.mode)
    assign = ev.assignments(plan)

    # who completes what
    completed = {}   # (boy, branch) -> list of lessons that completed it
    for boy, choice in assign.items():
        ls = [l for l, _ in choice]
        for p in ev.by_boy[boy]:
            mine = [l for l in ls if l.branch == p.branch]
            c = sum(1 for l in mine if l.kind == "core" and not p.credited(l.n))
            e = sum(1 for l in mine if l.kind == "elec" and not p.credited(l.n))
            if min(c, p.need_core()) + min(e, p.need_elec()) == p.need():
                completed[(boy, p.branch)] = mine
    rot_assign = balance_rotations(plan, assign, R) if a.mode == "repeat" else {
        boy: [(l, list(rs)[0]) for l, rs in [(ll, dict((id(x), y) for x, y in plan)[id(ll)]) for ll, _ in ch]] for boy, ch in assign.items()}

    lessons = [l for l, _ in plan]
    lesson_ids = {l.key: chr(ord("A") + i) for i, l in enumerate(sorted(lessons, key=lambda l: (-sum(1 for b in assign if any(x.key == l.key for x, _ in assign[b])), l.branch, l.n)))}
    def lesson_boys(l):
        return [b for b in assign if any(x.key == l.key for x, _ in assign[b])]

    # ------------------------------------------------------------------ print
    P = print
    P("WOODLAND TRAIL MAKEUP PLANNER  (makeup day %s, Court of Honor %s)" % (makeup.isoformat(), coh.isoformat() if coh else "UNKNOWN"))
    P("Settings: %d groups, %d rotations, mode=%s, reachable = missing <= %d meeting step(s), program year %d" % (G, R, a.mode, max_missing, a.program_year))
    P("Boys: %d  (%s)" % (len(boys), ", ".join("%s %d" % (k, sum(1 for b in boys if level_of[b] == k)) for k in LEVEL_ORDER)))
    if not a.quiet_checks:
        P("\nDATA CHECKS: %s" % ("clean" if not checks else "%d issue(s)" % len(checks)))
        for c in checks[:25]:
            P("  - " + c)
        if len(checks) > 25:
            P("  ... %d more" % (len(checks) - 25))
    P("\nPLANNED LESSONS COUNTED AS COVERAGE (after the makeup day, before the Court of Honor):")
    if planned:
        for k, v in planned.items():
            P("  - " + v)
        P("  (assumes every boy attends; proposed lessons are not confirmed)")
    else:
        P("  none")
    for n in notes:
        P("  note: " + n)

    P("\nPIN STATUS (branch pins at current level): %d total, %d earned, %d not earned" % (len(pins), len(pins) - len(unearned), len(unearned)))
    P("  not earned: %d need no more meeting steps (HTT only) | %d reachable (1-%d steps) | %d too far" % (len(done_ready), len(targets), max_missing, len(far)))
    ea = [p for p in pins.values() if p.earned and p.row and not yn(p.row["branch_pin_awarded"])]
    if ea:
        P("  earned but not yet awarded: %d (include in the Court of Honor pin order)" % len(ea))

    P("\nRECOMMENDED GROUPS (%s)" % ("each group teaches the same lesson in every rotation" if a.mode == "repeat" else "each group teaches a different lesson each rotation"))
    unlocked_total = 0
    group_rows = []
    for l in sorted(lessons, key=lambda l: lesson_ids[l.key]):
        bl = lesson_boys(l)
        full = [b for b in bl if any((b, l.branch) == k and l in v for k, v in completed.items())]
        solo = [b for b in full if len([x for x in completed[(b, l.branch)]]) == 1]
        lv = Counter(level_of[b] for b in bl)
        pins_here = len(full)
        P("  Group %s: %s - step %d %s (%s)%s" % (lesson_ids[l.key], l.branch, l.n, l.name, "core" if l.kind == "core" else "elective",
                                                 "  [Year %d step]" % (3 - a.program_year) if l.year_penalty else ""))
        P("      %d boys (%s); completes %d pin(s), %d of them on this lesson alone%s" % (
            len(bl), ", ".join("%d %s" % (lv[k], k) for k in LEVEL_ORDER if lv[k]), pins_here, len(solo),
            "" if pins_here else "  [optional: no pin completes here; partial progress only]"))
        alts = []
        for c in cands:
            if c.key != l.key and c.branch == l.branch and c.kind == l.kind:
                trial = [(x if x.key != l.key else c, rs) for x, rs in plan]
                if ev.plan_score(trial)[:2] == ev.plan_score(plan)[:2] and ev.plan_score(trial)[2] >= ev.plan_score(plan)[2]:
                    alts.append("%d %s" % (c.n, c.name))
        if alts:
            P("      equally good swaps: " + "; ".join(alts))
        group_rows.append((l, bl, pins_here))
    n_unlocked = len(completed)
    ready_now = sum(1 for (b, br) in completed if pins[(b, br)].htt_done())
    idle = [b for b in boys if b not in assign]
    P("\nBOYS WITH NOTHING TO FINISH ON THURSDAY (%d): %s" % (len(idle), "; ".join("%s (%s)" % (b, level_of[b]) for b in idle) or "none"))
    P("  (every unearned pin they hold is HTT-only, too far, or already earned; give them the optional group or a regular activity)")
    P("\nRESULT: %d pins would have all meeting steps done after the makeup day (+ planned lessons); %d of them already have Hit the Trail." % (n_unlocked, ready_now))
    P("        Pins with meeting steps already done before the makeup day (after plan): %d." % len(done_ready))
    by_branch_unl = Counter(br for (b, br) in completed)
    if by_branch_unl:
        P("        Unlocked by branch: " + ", ".join("%s %d" % (k, v) for k, v in by_branch_unl.most_common()))

    if not a.no_sweep:
        P("\nMARGINAL VALUE OF EXTRA GROUPS (same settings):")
        for g in range(1, G + 2):
            pl = optimise(cands, ev, g, R, a.mode)
            sc = ev.plan_score(pl)
            P("  %d group(s): %d pins unlocked%s" % (g, sc[0], "  <- recommended size" if g == G else ""))
    P("\nHIT THE TRAIL (a per-branch outing, not a meeting step). Pins whose meeting steps will be done but that still need the branch's Hit the Trail:")
    htt_pending = defaultdict(list)
    for p in done_ready:
        if not p.htt_done():
            htt_pending[p.branch].append(p.boy)
    for (b, br) in completed:
        if not pins[(b, br)].htt_done():
            htt_pending[br].append(b)
    if htt_pending:
        for br, bl in sorted(htt_pending.items(), key=lambda kv: -len(kv[1])):
            P("  - %s: %d boys (%d already done before the makeup day)" % (br, len(bl), sum(1 for p in done_ready if p.branch == br and not p.htt_done())))
    else:
        P("  none")

    P("\nPER LEVEL:")
    for lvl in LEVEL_ORDER:
        ps = [p for p in unearned if p.level == lvl]
        nb = sum(1 for b in boys if level_of[b] == lvl)
        P("  %-13s %2d boys | earned %3d of %3d pins | not earned %3d: HTT-only %2d, reachable %2d, unlocked by plan %2d, too far %2d" % (
            lvl, nb, sum(1 for p in pins.values() if p.level == lvl and p.earned), sum(1 for p in pins.values() if p.level == lvl),
            len(ps), sum(1 for p in ps if p in done_ready), sum(1 for p in ps if p in targets),
            sum(1 for p in ps if (p.boy, p.branch) in completed), sum(1 for p in ps if p in far)))

    P("\nTOO FAR TO REACH BY THE COURT OF HONOR (needs more than %d meeting steps), by branch:" % max_missing)
    fc = Counter(p.branch for p in far)
    for br, n in fc.most_common():
        P("  - %s: %d boys (typical need: %s)" % (br, n, Counter(missing_text(p) for p in far if p.branch == br).most_common(1)[0][0]))
    if not fc:
        P("  none")
    P("\nREACHABLE BUT NOT COVERED BY THE PLAN: %d" % sum(1 for p in targets if (p.boy, p.branch) not in completed))

    # ------------------------------------------------------------------ CSVs
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    plan_csv = a.out + "_plan.csv"
    with open(plan_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group", "rotation", "branch", "step_number", "step_name", "step_type", "trailman", "level",
                    "completes_pin", "pin_also_needs_hit_the_trail"])
        for boy, ch in sorted(rot_assign.items(), key=lambda kv: (LEVEL_ORDER[level_of[kv[0]]], kv[0].lower())):
            for l, r in sorted(ch, key=lambda x: x[1]):
                w.writerow([lesson_ids[l.key], r + 1, l.branch, l.n, l.name, l.kind, boy, level_of[boy],
                            "yes" if (boy, l.branch) in completed else "progress only",
                            "yes" if (boy, l.branch) in completed and not pins[(boy, l.branch)].htt_done() else "no"])
    close_csv = a.out + "_close_to_pin.csv"
    with open(close_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["trailman", "level", "branch", "core_done", "core_needed", "elective_done", "elective_needed",
                    "hit_the_trail_done", "missing_core_after_plan", "missing_elective_after_plan", "status",
                    "planned_lessons_credited", "makeup_group", "open_steps"])
        for p in sorted(unearned, key=lambda p: (p.need(), LEVEL_ORDER.get(p.level, 9), p.branch, p.boy.lower())):
            st = "HTT only" if p.need() == 0 else ("covered by plan" if (p.boy, p.branch) in completed else
                                                   ("reachable, not covered" if p in targets else "too far"))
            grp = ",".join(sorted({lesson_ids[l.key] for l in completed.get((p.boy, p.branch), [])}))
            openn = "; ".join("%d %s" % (n, p.steps[n]["name"]) for n in sorted(p.steps) if not p.credited(n))
            w.writerow([p.boy, p.level, p.branch, p.core_done(), p.core_req, p.elec_done(), p.elec_req,
                        "yes" if p.htt_done() else "no", p.need_core(), p.need_elec(), st,
                        "; ".join(p.steps[n]["name"] for n in p.planned), grp, openn])
    P("\nWrote %s and %s" % (plan_csv, close_csv))
    return {"plan": plan, "completed": completed, "pins": pins, "targets": targets, "done_ready": done_ready, "far": far}


if __name__ == "__main__":
    main()
