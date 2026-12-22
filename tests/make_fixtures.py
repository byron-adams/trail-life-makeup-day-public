#!/usr/bin/env python3
"""Make test pages that LOOK like a Connect grid in several plausible layouts, from a progress.csv/pins.csv pair.

These layouts are guesses (no real saved Connect page was available), so they test the parser's logic,
not Connect's real markup. With --synthetic the data is made-up names; nothing real is needed.

    python3 make_fixtures.py OUTDIR --synthetic
    python3 make_fixtures.py OUTDIR --progress progress.csv --pins pins.csv
"""
import argparse
import csv
import html
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS = json.load(open(os.path.join(HERE, "..", "config", "steps.json")))
RULES = {"Heritage": (4, 2, 1), "Hobbies": (2, 1, 2), "Life Skills": (6, 3, 1), "Outdoor Skills": (6, 3, 1),
         "Science & Technology": (4, 2, 1), "Sports & Fitness": (4, 2, 1), "Values": (6, 3, 1)}
LV = ["Fox", "Hawk", "Mountain Lion"]


def synthetic(seed=7, n=9):
    rnd = random.Random(seed)
    first = "Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliet".split()
    boys = [("Tester%s, %s" % (chr(65 + i), first[i % len(first)]), LV[i % 3]) for i in range(n)]
    prog, pins = [], []
    for b, lv in boys:
        for br, names in STEPS.items():
            done = {}
            for k, nm in enumerate(names, 1):
                if rnd.random() < 0.35:
                    done[k] = "%02d/%02d/%02d" % (rnd.randint(1, 12), rnd.randint(1, 28), rnd.choice([25, 26])) if rnd.random() < 0.85 else "1"
            htt = {y: ("%02d/%02d/26" % (rnd.randint(1, 12), rnd.randint(1, 28)) if rnd.random() < 0.3 else "") for y in (1, 2)}
            for k, nm in enumerate(names, 1):
                v = done.get(k)
                prog.append([b, lv, br, str(k), nm, "yes" if v else "no", v if v and v != "1" else ""])
            for y in (1, 2):
                prog.append([b, lv, br, "HTT%d" % y, "Hit the Trail! Activity - Year %d" % y, "yes" if htt[y] else "no", htt[y]])
            nc, cr, er = RULES[br]
            cd = sum(1 for k in done if k <= nc)
            ed = sum(1 for k in done if k > nc)
            met = cd >= cr and ed >= er and any(htt.values())
            pins.append([b, lv, br, "yes" if met else "no", "06/10/26" if met else "", "yes" if met else "no", "no", "", "no", "no"])
    # same canonical order the tool writes (branch, then level and name), so hand-filled and page-read runs tie-break identically
    bi = {b: i for i, b in enumerate(STEPS)}
    key = lambda r: (bi[r[2]], LV.index(r[1]), r[0].lower())
    prog = sorted(prog, key=key)      # stable: step order within a boy is kept
    pins = sorted(pins, key=key)
    return prog, pins


def load(pp, pn):
    prog = [[r["trailman"], r["level"], r["branch"], r["step_number"], r["step_name"], r["completed"], r["completed_date"]] for r in csv.DictReader(open(pp, encoding="utf-8"))]
    pins = [[r["trailman"], r["level"], r["branch"], r["branch_pin_earned"], r["branch_pin_earned_date"], r["branch_pin_purchased"],
             r["branch_pin_awarded"], r["branch_pin_awarded_date"], r["sylvan_star_earned"], r["sylvan_star_awarded"]] for r in csv.DictReader(open(pn, encoding="utf-8"))]
    return prog, pins


def grid_for(prog, pins, br):
    """-> boys[(name, level)], rows[(label, {boy: cellvalue})] ; cellvalue: date | 'CHECK' | ''"""
    boys, seen = [], set()
    for r in prog:
        if r[2] == br and r[0] not in seen:
            seen.add(r[0])
            boys.append((r[0], r[1]))
    val = {}
    for r in prog:
        if r[2] == br:
            val[(r[0], r[3])] = (r[6] or "CHECK") if r[5] == "yes" else ""
    rows = []
    for k, nm in enumerate(STEPS[br], 1):
        rows.append((nm, {b: val.get((b, str(k)), "") for b, _ in boys}))
    for y in (1, 2):
        rows.append(("Hit the Trail! Activity - Year %d" % y, {b: val.get((b, "HTT%d" % y), "") for b, _ in boys}))
    pv = {(r[0]): r for r in pins if r[2] == br}
    def pc(b, i, di=None, flag=None):
        r = pv.get(b)
        if not r or r[i] != "yes":
            return ""
        return (r[di] if di is not None and r[di] else "CHECK")
    rows.append(("Branch Pin Earned", {b: pc(b, 3, 4) for b, _ in boys}))
    rows.append(("Branch Pin Purchased", {b: pc(b, 5) for b, _ in boys}))
    rows.append(("Branch Pin Awarded", {b: pc(b, 6, 7) for b, _ in boys}))
    rows.append(("Sylvan Star Earned", {b: pc(b, 8) for b, _ in boys}))
    rows.append(("Sylvan Star Awarded", {b: pc(b, 9) for b, _ in boys}))
    return boys, rows


def cell(v, style):
    if v == "":
        return "<td></td>"
    if v == "CHECK":
        return '<td class="text-center"><i class="fa fa-check text-success" title="Completed"></i></td>' if style == 0 else '<td><span class="complete">&#10003;</span></td>'
    return "<td>%s</td>" % html.escape(v)


def page(body, title="Track Advancement"):
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>%s</title><script>var x='<td>junk, Name</td>';</script></head>"
            "<body><nav><a href='#'>Home</a> <a href='#'>Advancement</a></nav>%s<footer>Trail Life USA</footer></body></html>" % (title, body))


def layout_cols(boys, rows, br, show_level):
    head = "".join("<th>%s</th>" % html.escape(b + (" (%s)" % lv if show_level else "")) for b, lv in boys)
    body = "".join("<tr><th scope=row>%s</th>%s</tr>" % (html.escape(lab), "".join(cell(vals[b], 0) for b, _ in boys)) for lab, vals in rows)
    return page("<h2>%s</h2><table class='table'><thead><tr><th>Step</th>%s</tr></thead><tbody>%s</tbody></table>" % (html.escape(br), head, body))


def layout_rows(boys, rows, br, show_level):
    head = "".join("<th>%s</th>" % html.escape(lab) for lab, _ in rows)
    body = "".join("<tr><td>%s</td>%s</tr>" % (html.escape(b), "".join(cell(vals[b], 1) for _, vals in rows)) for b, _ in boys)
    return page("<h2>Branch: %s</h2><table><thead><tr><th>Trailman</th>%s</tr></thead><tbody>%s</tbody></table>" % (html.escape(br), head, body))


def layout_div(boys, rows, br, show_level):
    def c(v):
        return "<div role=gridcell>%s</div>" % ("" if v == "" else ('<span class="fa-check" aria-label="complete"></span>' if v == "CHECK" else html.escape(v)))
    head = "<div role=row><div role=columnheader>Step</div>%s</div>" % "".join("<div role=columnheader>%s</div>" % html.escape(b) for b, _ in boys)
    body = "".join("<div role=row><div role=rowheader>%s</div>%s</div>" % (html.escape(lab), "".join(c(vals[b]) for b, _ in boys)) for lab, vals in rows)
    return page("<div role=grid>%s%s</div>" % (head, body))


def layout_split(boys, rows, br, show_level):
    head = "<table class=head><thead><tr><th></th>%s</tr></thead></table>" % "".join("<th>%s</th>" % html.escape(b) for b, _ in boys)
    body = "<table class=body><tbody>%s</tbody></table>" % "".join(
        "<tr><td>%s</td>%s</tr>" % (html.escape(lab), "".join(cell(vals[b], 0) for b, _ in boys)) for lab, vals in rows)
    return page("<h3>%s</h3>%s%s" % (html.escape(br), head, body))


def layout_one_big(allgrids):
    boys = allgrids[0][1]
    head = "<tr><th></th>%s</tr>" % "".join("<th>%s</th>" % html.escape(b) for b, _ in boys)
    body = ""
    for br, _, rows in allgrids:
        body += "<tr><th colspan=%d>%s</th></tr>" % (len(boys) + 1, html.escape(br))
        body += "".join("<tr><td>%s</td>%s</tr>" % (html.escape(lab), "".join(cell(vals[b], 0) for b, _ in boys)) for lab, vals in rows)
    return page("<table>%s%s</table>" % (head, body))


def mhtml(html_text):
    import quopri
    enc = quopri.encodestring(html_text.encode("utf-8")).decode("ascii")
    return ("From: <Saved by Browser>\nSubject: Track Advancement\nMIME-Version: 1.0\n"
            "Content-Type: multipart/related; type=\"text/html\"; boundary=\"----=_B\"\n\n------=_B\n"
            "Content-Type: text/html; charset=\"utf-8\"\nContent-Transfer-Encoding: quoted-printable\n\n%s\n------=_B--\n" % enc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--progress")
    ap.add_argument("--pins")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    prog, pins = synthetic(a.seed) if a.synthetic else load(a.progress, a.pins)
    os.makedirs(a.outdir, exist_ok=True)
    grids = []
    for br in STEPS:
        boys, rows = grid_for(prog, pins, br)
        grids.append((br, boys, rows))
    layouts = {"cols": layout_cols, "rows": layout_rows, "div": layout_div, "split": layout_split}
    for name, fn in layouts.items():
        d = os.path.join(a.outdir, name)
        os.makedirs(d, exist_ok=True)
        for br, boys, rows in grids:
            open(os.path.join(d, br.replace(" ", "_").replace("&", "and") + ".html"), "w", encoding="utf-8").write(fn(boys, rows, br, name == "cols"))
    d = os.path.join(a.outdir, "colslevel")
    os.makedirs(d, exist_ok=True)
    for br, boys, rows in grids:
        open(os.path.join(d, br.replace(" ", "_").replace("&", "and") + ".html"), "w", encoding="utf-8").write(layout_cols(boys, rows, br, True))
    d = os.path.join(a.outdir, "mhtml")
    os.makedirs(d, exist_ok=True)
    for br, boys, rows in grids:
        open(os.path.join(d, br.replace(" ", "_").replace("&", "and") + ".mhtml"), "w", encoding="utf-8").write(mhtml(layout_cols(boys, rows, br, False)))
    d = os.path.join(a.outdir, "onebig")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "all.html"), "w", encoding="utf-8").write(layout_one_big(grids))
    # the data the pages were made from, for comparison
    w = csv.writer(open(os.path.join(a.outdir, "expected_progress.csv"), "w", newline="", encoding="utf-8"))
    w.writerow(["trailman", "level", "branch", "step_number", "step_name", "completed", "completed_date"])
    w.writerows(prog)
    w = csv.writer(open(os.path.join(a.outdir, "expected_pins.csv"), "w", newline="", encoding="utf-8"))
    w.writerow(["trailman", "level", "branch", "branch_pin_earned", "branch_pin_earned_date", "branch_pin_purchased", "branch_pin_awarded",
                "branch_pin_awarded_date", "sylvan_star_earned", "sylvan_star_awarded"])
    w.writerows(pins)
    w = csv.writer(open(os.path.join(a.outdir, "roster.csv"), "w", newline="", encoding="utf-8"))
    w.writerow(["trailman", "level"])
    seen = {}
    for r in prog:
        seen.setdefault(r[0], r[1])
    w.writerows(seen.items())
    print("wrote fixtures to", a.outdir)


if __name__ == "__main__":
    main()
