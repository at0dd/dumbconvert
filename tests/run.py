"""Run the tests in several processes at once, which is much faster than one after another.

    .venv/bin/python tests/run.py                 every test, 3 at a time
    .venv/bin/python tests/run.py --jobs 2        2 at a time
    .venv/bin/python tests/run.py --part 1/4      only the first quarter (CI spreads them over machines)

Test classes are kept whole, and each process has its own temporary settings and scans (tests/support.py).
Fails when a test fails, or when fewer tests ran than there are.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def classes() -> dict[str, int]:
    """Every test class and how many tests it has, the largest first."""
    found: dict[str, int] = {}
    todo = [unittest.defaultTestLoader.discover(str(TESTS))]
    while todo:
        item = todo.pop()
        if isinstance(item, unittest.TestSuite):
            todo.extend(item)
        elif type(item).__module__.startswith("unittest."):          # a test file that could not be loaded
            raise SystemExit(f"{item.id()}\n{getattr(item, '_exception', '')}")
        else:
            name = f"{type(item).__module__}.{type(item).__qualname__}"
            found[name] = found.get(name, 0) + 1
    return dict(sorted(found.items(), key=lambda kv: (-kv[1], kv[0])))


def run(names: list[str]) -> tuple[int, int, str, float]:
    """Run some test classes in a process of their own: exit code, tests run, output, seconds."""
    start = time.monotonic()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(TESTS), os.environ.get("PYTHONPATH")]))}
    p = subprocess.run([sys.executable, "-m", "unittest", "-v", *names], cwd=ROOT, env=env, text=True,
                       encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ran = re.findall(r"^Ran (\d+) tests? in", p.stdout, re.M)
    return p.returncode, int(ran[-1]) if ran else 0, p.stdout, time.monotonic() - start


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=3, help="processes at once (default 3)")
    ap.add_argument("--part", default="1/1", metavar="I/N", help="run only part I of N")
    args = ap.parse_args()
    part, parts = (int(n) for n in args.part.split("/"))
    if not 1 <= part <= parts or args.jobs < 1:
        ap.error("--part goes from 1/N to N/N, and --jobs is at least 1")

    counts = classes()
    mine = list(counts)[part - 1::parts]
    expected = sum(counts[c] for c in mine)
    # More groups than processes, so a slow group does not leave the other processes idle
    n = min(len(mine), args.jobs * 4 if args.jobs > 1 else 1)
    groups = [mine[i::n] for i in range(n)]
    print(f"{expected} tests in {len(mine)} classes, {args.jobs} at a time", flush=True)

    start, total, failed = time.monotonic(), 0, []
    with ThreadPoolExecutor(args.jobs) as pool:
        for job in as_completed([pool.submit(run, g) for g in groups]):
            code, ran, output, seconds = job.result()
            total += ran
            print(f"{output}[{seconds:.0f} s, exit code {code}]\n", flush=True)
            if code:
                failed.append(output)
    print(f"Ran {total} of {expected} tests in {time.monotonic() - start:.0f} s")
    for output in failed:                          # again at the end, where they are easy to find
        print("\n".join(re.findall(r"^(?:ERROR|FAIL|UNEXPECTED SUCCESS): .*", output, re.M)) or output[-2000:])
    return 1 if failed or total != expected else 0


if __name__ == "__main__":
    sys.exit(main())
