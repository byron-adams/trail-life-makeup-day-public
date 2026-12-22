#!/usr/bin/env python3
"""Parse a saved Trail Life Connect advancement grid page (HTML / MHTML) into rows.

Python 3 standard library only. No network access. Reads local files only.

Nothing in here was verified against a real saved Connect page (none was available when this
was written), so it detects the layout instead of assuming one:
  * finds every <table> (and any role="grid" widget) on the page,
  * decides which axis holds the boys' names ("Last, First") and which holds the step labels,
  * matches labels to the known Woodland Trail step list (steps.json),
  * reads each cell as a date, a check mark, or empty.
When something is not what it expects it says exactly what it saw.
"""
import re
import email
import email.policy
from html.parser import HTMLParser

LEVELS = ("Mountain Lion", "Fox", "Hawk", "Navigator", "Adventurer")
PLANNER_LEVELS = ("Fox", "Hawk", "Mountain Lion")
SKIP_TAGS = {"script", "style", "noscript", "template"}
VOID = {"br", "img", "input", "hr", "meta", "link", "col", "wbr", "source", "area", "base", "embed", "param", "track"}
CLOSERS = {
    "td": {"td", "th"}, "th": {"td", "th"}, "tr": {"td", "th", "tr"},
    "thead": {"td", "th", "tr", "thead", "tbody", "tfoot"}, "tbody": {"td", "th", "tr", "thead", "tbody", "tfoot"},
    "tfoot": {"td", "th", "tr", "thead", "tbody", "tfoot"}, "li": {"li"}, "option": {"option"},
}
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


class GridError(Exception):
    pass


def norm(s):
    s = (s or "").lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", s)


def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def name_key(s):
    return "".join(sorted(re.findall(r"[a-z0-9]+", (s or "").lower())))


# ----------------------------------------------------------------------------- tiny DOM
class Node:
    __slots__ = ("tag", "attrs", "kids", "parent")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, attrs, [], parent


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.cur = self.root
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in CLOSERS:
            while self.cur.tag in CLOSERS[tag] and self.cur.parent is not None:
                self.cur = self.cur.parent
        n = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.kids.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        if tag in SKIP_TAGS or self.skip:
            return
        n = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.kids.append(n)

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in VOID:
            return
        n = self.cur
        while n is not None and n.tag != tag:
            if tag in ("td", "th", "tr") and n.tag == "table":
                return
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        if not self.skip and data:
            self.cur.kids.append(data)


def build_dom(html_text):
    b = _Builder()
    b.feed(html_text)
    b.close()
    return b.root


def walk(node):
    yield node
    for k in node.kids:
        if isinstance(k, Node):
            yield from walk(k)


BLOCK = {"div", "p", "li", "tr", "td", "th", "br", "section", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "label"}


def _hidden(n):
    st = n.attrs.get("style", "").replace(" ", "").lower()
    return "display:none" in st or "visibility:hidden" in st or "hidden" in n.attrs


class Cell:
    __slots__ = ("text", "sig")

    def __init__(self, text, sig):
        self.text, self.sig = text, sig


def make_cell(node):
    texts, sig = [], set()

    def attrs_sig(n):
        for k in ("class", "title", "aria-label", "alt", "data-original-title", "data-status", "data-state", "data-complete",
                  "data-completed", "data-date", "data-value", "aria-checked", "href", "xlink:href"):
            v = n.attrs.get(k)
            if v:
                for tok in re.split(r"\s+", v.lower()):
                    if tok:
                        sig.add(tok if k in ("class", "aria-checked") else k.replace("data-", "") + "=" + tok)
        for k, v in n.attrs.items():
            if k.startswith("data-") and k not in ("data-original-title",) and v and len(v) < 40:
                sig.add(k[5:] + "=" + v.lower())
        if n.tag == "input" and n.attrs.get("type", "").lower() in ("checkbox", "radio"):
            sig.add("input-checked" if "checked" in n.attrs else "input-unchecked")

    def rec(n):
        for k in n.kids:
            if isinstance(k, str):
                texts.append(k)
                continue
            if _hidden(k):
                continue
            attrs_sig(k)
            if k.tag in BLOCK:
                texts.append(" ")
            if k.tag == "img" and k.attrs.get("alt"):
                texts.append(" " + k.attrs["alt"] + " ")
            rec(k)
            if k.tag in BLOCK:
                texts.append(" ")

    attrs_sig(node)
    rec(node)
    return Cell(clean("".join(texts)), sig)


# ----------------------------------------------------------------------------- matrices
def _int(v, d=1):
    try:
        return max(1, min(200, int(v)))
    except (TypeError, ValueError):
        return d


def table_matrix(table):
    rows = []

    def collect(n):
        for k in n.kids:
            if isinstance(k, Node):
                if k.tag == "tr":
                    rows.append(k)
                elif k.tag in ("thead", "tbody", "tfoot"):
                    collect(k)

    collect(table)
    occ = {}
    for ri, tr in enumerate(rows):
        ci = 0
        for td in tr.kids:
            if not isinstance(td, Node) or td.tag not in ("td", "th"):
                continue
            while (ri, ci) in occ:
                ci += 1
            cell = make_cell(td)
            rs, cs = _int(td.attrs.get("rowspan")), _int(td.attrs.get("colspan"))
            for dr in range(rs):
                for dc in range(cs):
                    occ[(ri + dr, ci + dc)] = cell
            ci += cs
    out = []
    nr = max([r for r, _ in occ] + [-1]) + 1
    nc = max([c for _, c in occ] + [-1]) + 1
    for r in range(nr):
        out.append([occ.get((r, c)) for c in range(nc)])
    return out


def role_matrices(root):
    mats = []
    for g in walk(root):
        if g.attrs.get("role") in ("grid", "table", "treegrid"):
            rows = []

            def find_rows(n):
                for k in n.kids:
                    if isinstance(k, Node):
                        if k.attrs.get("role") == "row":
                            rows.append(k)
                        elif k.attrs.get("role") not in ("grid", "table", "treegrid"):
                            find_rows(k)

            find_rows(g)
            M = []
            for r in rows:
                cells = []

                def find_cells(n):
                    for k in n.kids:
                        if isinstance(k, Node):
                            if k.attrs.get("role") in ("cell", "gridcell", "columnheader", "rowheader"):
                                cells.append(make_cell(k))
                            else:
                                find_cells(k)

                find_cells(r)
                M.append(cells)
            if M and max(len(r) for r in M) > 1:
                w = max(len(r) for r in M)
                mats.append([r + [None] * (w - len(r)) for r in M])
    return mats


def transpose(M):
    return [list(r) for r in zip(*M)] if M else []


# ----------------------------------------------------------------------------- catalog / labels
class Catalog:
    def __init__(self, steps):
        self.steps = steps                      # branch -> [names]
        self.index = {}                         # norm(name) -> {branch: n}
        for b, names in steps.items():
            for i, nm in enumerate(names, 1):
                self.index.setdefault(norm(nm), {})[b] = i
        self.long = sorted((k for k in self.index if len(k) >= 8), key=len, reverse=True)

    def classify(self, text):
        """-> None or (kind, payload). kinds: step {branch: n}, htt year|None, pin code, ignore."""
        t = clean(text)
        if not t or len(t) > 90:
            return None
        n = norm(t)
        if "familyhome" in n:
            return ("ignore", None)
        if "hitthetrail" in n or re.fullmatch(r"htt\d?", n):
            if re.search(r"(year|yr)\s*2|\b2\b$|2$", t.lower()) and not re.search(r"(year|yr)\s*1", t.lower()):
                return ("htt", 2)
            if re.search(r"(year|yr)\s*1|1$", t.lower()):
                return ("htt", 1)
            return ("htt", None)
        low = t.lower()
        star = "sylvan" in low or re.search(r"\bstar\b", low)
        act = ("E" if re.search(r"\bearned\b", low) else "P" if re.search(r"\bpurchased\b", low)
               else "A" if re.search(r"\bawarded\b", low) else None)
        if act and (star or "pin" in low or "badge" in low or "branch" in low or len(low.split()) <= 2):
            return ("pin", ("S" if star else "P") + act)
        if n in self.index:
            return ("step", dict(self.index[n]))
        stripped = norm(re.sub(r"^\s*(core|elective)?\s*(step)?\s*#?\d+\s*[\.\):\-]?\s*", "", t, flags=re.I))
        if stripped in self.index:
            return ("step", dict(self.index[stripped]))
        for k in self.long:
            if k in n and len(k) >= 0.6 * len(n):
                return ("step", dict(self.index[k]))
        return None


# ----------------------------------------------------------------------------- names
NAME_RE = re.compile(r"^[^\W\d_]+(?:[ '’.\-][^\W\d_]+)*,\s*[^\W\d_]+(?:[ '’.\-][^\W\d_]+)*\.?$")
LEVEL_TAIL = re.compile(r"^(?P<n>.+?)[\s(\-–|·]*\b(?P<l>Mountain Lions?|Foxes|Fox|Hawks?|Navigators?|Adventurers?)\b\)?$", re.I)


def level_word(w):
    w = w.lower()
    for L in LEVELS:
        if w.startswith(L.lower()[:3]) or (L == "Fox" and w.startswith("fox")):
            return L
    return None


def parse_name(text, roster, cat):
    """-> (canonical name, level or None) or None."""
    t = clean(text)
    if not t or len(t) > 60 or re.search(r"\d", t):
        return None
    lvl = None
    m = LEVEL_TAIL.match(t)
    if m and "," in m.group("n"):
        t, lvl = clean(m.group("n")).rstrip(",-–|·("), level_word(m.group("l"))
    if cat.classify(t):
        return None
    if NAME_RE.match(t):
        return (roster.get(name_key(t), t), lvl)
    k = name_key(t)
    if k in roster and len(t.split()) <= 4:
        return (roster[k], lvl)
    return None


# ----------------------------------------------------------------------------- cell values
DATE_RES = [
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda m: (int(m[2]), int(m[3]), int(m[1]))),
    (re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", re.I),
     lambda m: (MONTHS[m[1].lower()], int(m[2]), int(m[3]))),
]
NEG = re.compile(r"\b(not|in|un)[ \-_]?(complete[d]?|done|checked|earned|awarded|purchased|started)\b|incomplete|\bno\b|\bfalse\b|\bpending\b|\bnone\b|\bempty\b|\bblank\b|fa-times|fa-minus|fa-circle-o|\bmissing\b|input-unchecked", re.I)
POS = re.compile(r"complete|\bdone\b|\bpassed\b|\bsigned\b|\bearned\b|\bawarded\b|\bpurchased\b|\byes\b|\btrue\b|\bchecked\b|check|\btick\b|glyphicon-ok|fa-ok|input-checked|[✓✔☑✅]|\bsuccess\b", re.I)


def find_date(s):
    for rx, f in DATE_RES:
        m = rx.search(s)
        if m:
            mo, d, y = f(m)
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return "%02d/%02d/%02d" % (mo, d, y % 100)
    return None


def read_cell(cell):
    """-> ('done', date_or_'') | ('no', '') | ('unknown', text)"""
    if cell is None:
        return ("no", "")
    blob = cell.text + " " + " ".join(sorted(cell.sig))
    d = find_date(cell.text) or find_date(" ".join(sorted(cell.sig)))
    if d:
        return ("done", d)
    if not cell.text and not cell.sig:
        return ("no", "")
    if NEG.search(blob):
        return ("no", "")
    if POS.search(blob):
        return ("done", "")
    if not cell.text and not any(("check" in s or "ok" in s or "complete" in s) for s in cell.sig):
        return ("no", "")      # cell with only layout classes and no text
    if re.fullmatch(r"[-–—·.\s]*", cell.text):
        return ("no", "")
    return ("unknown", cell.text[:30])


# ----------------------------------------------------------------------------- analysis
def _analyze(M, cat, roster):
    """Boys are columns in M. Return candidate dict or None."""
    R = len(M)
    C = max((len(r) for r in M), default=0)
    names, labels = {}, {}
    for r in range(R):
        for c in range(C):
            cell = M[r][c] if c < len(M[r]) else None
            if cell is None or not cell.text:
                continue
            lab = cat.classify(cell.text)
            if lab:
                labels[(r, c)] = lab
                continue
            nm = parse_name(cell.text, roster, cat)
            if nm:
                names[(r, c)] = nm
    rows_n, cols_l = {}, {}
    for (r, c) in names:
        rows_n.setdefault(r, []).append(c)
    for (r, c), lab in labels.items():
        if lab[0] != "ignore":
            cols_l.setdefault(c, []).append(r)
    if not rows_n and not cols_l:
        return {"kind": "none", "names": 0, "labels": 0}
    nr = max(rows_n, key=lambda r: len(rows_n[r])) if rows_n else None
    lc = max(cols_l, key=lambda c: len(cols_l[c])) if cols_l else None
    cand = {"M": M, "nr": nr, "lc": lc, "names": len(rows_n[nr]) if nr is not None else 0,
            "labels": len(cols_l[lc]) if lc is not None else 0, "name_cells": names, "label_cells": labels}
    cand["kind"] = "full" if (nr is not None and lc is not None and cand["labels"] >= 3) else ("head" if nr is not None else "body")
    return cand


def _best(mat, cat, roster):
    a = _analyze(mat, cat, roster)
    b = _analyze(transpose(mat), cat, roster)
    best = None
    for c, tr in ((a, False), (b, True)):
        if c and c["kind"] != "none":
            c["transposed"] = tr
            sc = (c["kind"] == "full", c["names"] * c["labels"], c["names"] + c["labels"])
            if best is None or sc > best[0]:
                best = (sc, c)
    return best[1] if best else None


def extract_grid(cand, names_override, cat, hint, warns):
    """Boys-as-columns candidate -> list of (boy, level, branch, kind, key, (state,date))"""
    M, lc = cand["M"], cand["lc"]
    if names_override is not None:
        cols = names_override
        nr = None
    else:
        nr = cand["nr"]
        cols = sorted((c, cand["name_cells"][(nr, c)]) for (r, c) in cand["name_cells"] if r == nr)
    entries = []
    for (r, c), lab in sorted(cand["label_cells"].items()):
        if c == lc and r != nr and lab[0] != "ignore":
            entries.append((r, lab))
    # resolve branch by runs
    resolved = []
    for r, (kind, pay) in entries:
        resolved.append(next(iter(pay)) if kind == "step" and len(pay) == 1 else None)
    n = len(entries)
    final = [None] * n
    for i, (r, (kind, pay)) in enumerate(entries):
        if resolved[i]:
            final[i] = resolved[i]
            continue
        cands = set(pay) if kind == "step" else None
        prev = next((resolved[j] for j in range(i - 1, -1, -1) if resolved[j]), None)
        nxt = next((resolved[j] for j in range(i + 1, n) if resolved[j]), None)
        for opt in (prev, nxt, hint):
            if opt and (cands is None or opt in cands):
                final[i] = opt
                break
    htt_seen = {}
    out, bad = [], 0
    unknown = {}
    for i, (r, (kind, pay)) in enumerate(entries):
        br = final[i]
        if br is None:
            bad += 1
            continue
        if kind == "step":
            code = ("step", pay[br]) if br in pay else None
        elif kind == "htt":
            y = pay
            if y is None:
                y = 1 if (br, 1) not in htt_seen else 2
            htt_seen[(br, y)] = True
            code = ("htt", y)
        else:
            code = ("pin", pay)
        if code is None:
            bad += 1
            continue
        for c, (boy, lvl) in cols:
            cell = M[r][c] if c < len(M[r]) else None
            st, d = read_cell(cell)
            if st == "unknown":
                unknown[d] = unknown.get(d, 0) + 1
                st, d = "no", ""
            out.append((boy, lvl, br, code, (st, d)))
    if bad:
        warns.append("%d label row(s) could not be assigned to a branch (ignored)" % bad)
    if unknown:
        warns.append("%d cell(s) had content I could not read as a date or check mark (treated as not complete); examples: %s"
                     % (sum(unknown.values()), "; ".join(repr(k) for k in list(unknown)[:5])))
    return out


def branch_hints(root, steps):
    """Branch names the page itself says are selected/shown (headings, selected options, active tabs, title)."""
    found = []
    nb = {norm(b): b for b in steps}

    def test(text):
        t = norm(re.sub(r"branch|pin|core steps.*", "", clean(text), flags=re.I))
        if t in nb:
            found.append(nb[t])

    for n in walk(root):
        if n.tag == "option" and "selected" in n.attrs:
            test(make_cell(n).text)
        elif n.tag in ("h1", "h2", "h3", "h4", "h5", "h6", "title"):
            test(make_cell(n).text)
        elif n.tag in ("a", "li", "button", "span", "div", "label") and (
                n.attrs.get("aria-selected") == "true" or re.search(r"\b(active|selected|current)\b", n.attrs.get("class", ""))):
            if len(n.kids) <= 3:
                test(make_cell(n).text)
    return found


def parse_page(html_text, cat, roster, label):
    """-> dict(records, levels, hint, diag, warns). Raises GridError."""
    root = build_dom(html_text)
    mats = [table_matrix(t) for t in walk(root) if t.tag == "table"] + role_matrices(root)
    mats = [m for m in mats if m and max(len(r) for r in m) >= 2]
    warns, diag = [], []
    diag.append("%s: %d table/grid block(s): %s" % (label, len(mats), ", ".join("%dx%d" % (len(m), len(m[0])) for m in mats[:12])))
    hints = branch_hints(root, cat.steps)
    hint = hints[0] if hints and len(set(hints)) == 1 else None
    cands = []
    for m in mats:
        c = _best(m, cat, roster)
        if c:
            diag.append("  block %dx%d: kind=%s names=%d labels=%d%s" % (len(m), len(m[0]), c["kind"], c["names"], c["labels"],
                                                                      " (boys are rows)" if c["transposed"] else ""))
            cands.append(c)
    fulls = [c for c in cands if c["kind"] == "full"]
    extracted = []
    for c in fulls:
        extracted += extract_grid(c, None, cat, hint, warns)
    # split tables: body without names + head with names only
    bodies = [c for c in cands if c["kind"] == "body" and c["labels"] >= 3]
    heads = [c for c in cands if c["kind"] == "head"]
    for b in bodies:
        bm, bb = b["M"], b
        ncols_data = [c for c in range(max(len(r) for r in bm)) if c != bb["lc"]]
        for h in heads:
            hh = h
            hn = [hh["name_cells"][(hh["nr"], c)] for (r, c) in sorted(hh["name_cells"], key=lambda x: x[1]) if r == hh["nr"]]
            if len(hn) == len(ncols_data):
                cols = list(zip(ncols_data, hn))
                extracted += extract_grid(bb, cols, cat, hint, warns)
                diag.append("  joined a header-only block with a body-only block (%d boys)" % len(hn))
                break
    if not extracted:
        raise GridError("no grid of 'Last, First' names against known step labels was found in %s. %s" % (label, " | ".join(diag[:6])))
    return {"rows": extracted, "hint": hint, "diag": diag, "warns": warns}


# ----------------------------------------------------------------------------- files
def read_page_texts(path):
    """-> list of (label, html_text) for .html/.htm or .mhtml/.mht"""
    with open(path, "rb") as f:
        raw = f.read()
    ext = path.lower().rsplit(".", 1)[-1]
    out = []
    if ext in ("mhtml", "mht") or raw[:200].lower().lstrip().startswith((b"from:", b"mime-version", b"subject:", b"content-type: multipart")):
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        for i, part in enumerate(msg.walk()):
            if part.get_content_type() == "text/html":
                try:
                    out.append(("%s#%d" % (path, i), part.get_content()))
                except Exception:
                    b = part.get_payload(decode=True) or b""
                    out.append(("%s#%d" % (path, i), b.decode("utf-8", "replace")))
        return out
    for enc in ("utf-8", "cp1252"):
        try:
            return [(path, raw.decode(enc))]
        except UnicodeDecodeError:
            continue
    return [(path, raw.decode("utf-8", "replace"))]
