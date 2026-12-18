"""Interactive menu: what a double-click on qrt.bat opens. Stays open until 0."""

from __future__ import annotations

from .cli import main as cli_main
from .config import data_dir, periods

ITEMS = [
    ("1", "Run a period (check, compute, reconcile, dashboard)", lambda p: ["run", p, "--open"]),
    ("2", "Check a period's inputs only", lambda p: ["validate", p]),
    ("3", "Show the results tree", lambda p: ["show", p, "--depth", "3"]),
    ("4", "Second-floor differences", lambda p: ["reconcile", p]),
    ("5", "Open the latest dashboard", lambda p: ["open", p]),
    ("6", "List the runs", lambda p: ["runs", p]),
    ("7", "New period folder", lambda p: ["init", p]),
    ("9", "Demo with made-up data (separate data folder)", None),
]


def run() -> int:
    while True:
        print(f"\nBRE-QRT   data folder: {data_dir()}")
        ps = periods()
        print("periods: " + (", ".join(ps) if ps else "none yet"))
        for k, label, _ in ITEMS:
            print(f"  {k}  {label}")
        print("  0  Exit")
        choice = input("> ").strip()
        if choice == "0":
            return 0
        item = next((i for i in ITEMS if i[0] == choice), None)
        if not item:
            continue
        if item[2] is None:
            folder = input("demo data folder (e.g. C:\\temp\\qrt-demo): ").strip()
            if folder:
                cli_main(["demo", "--data", folder])
            continue
        default = ps[-1] if ps else ""
        p = input(f"period [{default}]: ").strip() or default
        if p:
            cli_main(item[2](p))
