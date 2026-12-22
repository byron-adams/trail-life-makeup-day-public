#!/usr/bin/env python3
"""Compare two CSV files as sets of rows (order-independent). Exit 0 if identical."""
import csv
import sys


def rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        r = list(csv.reader(f))
    return r[0], sorted(tuple(x) for x in r[1:])


a, b = rows(sys.argv[1]), rows(sys.argv[2])
if a[0] != b[0]:
    print("DIFF header", a[0], b[0])
    sys.exit(1)
sa, sb = set(a[1]), set(b[1])
if sa != sb or len(a[1]) != len(b[1]):
    print("DIFF: %d rows vs %d rows; only-left %d, only-right %d" % (len(a[1]), len(b[1]), len(sa - sb), len(sb - sa)))
    for x in list(sa - sb)[:5]:
        print("  L", x)
    for x in list(sb - sa)[:5]:
        print("  R", x)
    sys.exit(1)
print("SAME (%d rows): %s == %s" % (len(a[1]), sys.argv[1], sys.argv[2]))
