#!./.venv/bin/python
import datetime
import json
import os
import re
import sys
import time
from argparse import ArgumentParser
from collections import Counter
from importlib.metadata import entry_points, EntryPoint
from pathlib import Path
from zoneinfo import ZoneInfo

from aocd.models import _load_users, NON_ANSWER, Puzzle
from aocd.post import PuzzlePart, submit
from aocd.runner import _timeout_wrapper, colored

YD = tuple[int, int]
NS_PER_S = 1_000_000_000
DEFAULT_TIMEOUT = 30
AOC_NOW = datetime.datetime.now(tz=ZoneInfo("America/New_York"))
MARK_CORRECT = "✔"
MARK_INCORRECT = "✖"
MARK_UNKNOWN = "?"
MARK_SKIP = "-"
MARK_TIMEOUT = "⧖"
MARK_LAST_HALF = "*"
MARK_CORRECT_EMOJI = "✅"
MARK_INCORRECT_EMOJI = "❌"
MARK_UNKNOWN_EMOJI = "❓"
MARK_SKIP_EMOJI = "🔲"
MARK_TIMEOUT_EMOJI = "⌛"
MARK_LAST_HALF_EMOJI = "⭐"
MARK_CORRECT_COLORED = colored(MARK_CORRECT, "green")
MARK_INCORRECT_COLORED = colored(MARK_INCORRECT, "red")
MARK_UNKNOWN_COLORED = colored(MARK_UNKNOWN, "magenta")
MARK_SKIP_COLORED = colored(MARK_SKIP, "yellow")
MARK_LAST_HALF_COLORED = colored(MARK_LAST_HALF, "green")


def colorize(s):
    return (
        s.replace(f" {MARK_CORRECT}", MARK_CORRECT_EMOJI)
        .replace(f"{MARK_CORRECT} ", MARK_CORRECT_EMOJI)
        .replace(MARK_CORRECT, MARK_CORRECT_EMOJI)
        .replace(f" {MARK_INCORRECT}", MARK_INCORRECT_EMOJI)
        .replace(f"{MARK_INCORRECT} ", MARK_INCORRECT_EMOJI)
        .replace(MARK_INCORRECT, MARK_INCORRECT_EMOJI)
        .replace(f" {MARK_UNKNOWN}", MARK_UNKNOWN_EMOJI)
        .replace(f"{MARK_UNKNOWN} ", MARK_UNKNOWN_EMOJI)
        .replace(MARK_UNKNOWN, MARK_UNKNOWN_EMOJI)
        .replace(f" {MARK_SKIP}", MARK_SKIP_EMOJI)
        .replace(f"{MARK_SKIP} ", MARK_SKIP_EMOJI)
        .replace(MARK_SKIP, MARK_SKIP_EMOJI)
        .replace(f" {MARK_TIMEOUT}", MARK_TIMEOUT_EMOJI)
        .replace(f"{MARK_TIMEOUT} ", MARK_TIMEOUT_EMOJI)
        .replace(MARK_TIMEOUT, MARK_TIMEOUT_EMOJI)
        .replace(f" {MARK_LAST_HALF}", MARK_LAST_HALF_EMOJI)
        .replace(f"{MARK_LAST_HALF} ", MARK_LAST_HALF_EMOJI)
        .replace(MARK_LAST_HALF, MARK_LAST_HALF_EMOJI)
    )
    # return (
    #     s.replace(MARK_CORRECT, MARK_CORRECT_COLORED)
    #     .replace(MARK_INCORRECT, MARK_INCORRECT_COLORED)
    #     .replace(MARK_UNKNOWN, MARK_UNKNOWN_COLORED)
    #     .replace(MARK_SKIP, MARK_SKIP_COLORED)
    #     .replace(MARK_LAST_HALF, MARK_LAST_HALF_COLORED)
    # )


mark_stats = Counter()


class Day:
    def __init__(self, year: int, day: int):
        self.year = year
        self.day = day

    def get_puzzle(self, token: str) -> Puzzle:
        os.environ["AOC_SESSION"] = token
        return Puzzle(self.year, self.day)

    def __getattr__(self, item):
        if item == "yd":
            return self.year, self.day
        if item == "title":
            self.title = Puzzle(self.year, self.day).title
            return self.title
        last_day = 25 if self.year < 2025 else 12
        if item == "is_last_day":
            return self.day == last_day
        if item == "is_official":
            return 1 <= self.day <= last_day
        raise AttributeError

    def __str__(self):
        return f"({self.year},{self.day})"


class Plugin:
    def __init__(self, name: str, support: EntryPoint, solve: EntryPoint):
        self.name = name
        self.support = support
        self.solve = solve

    def __getattr__(self, item):
        if item == "days":
            self.days = self.support.load()()
            return self.days
        raise AttributeError

    def __str__(self) -> str:
        return f"Plugin[{self.name}, {len(self.days)} days, {self.solve}]"


def _load_args(plugins, accounts):
    days = range(1, 26)
    years = range(2015, AOC_NOW.year + int(AOC_NOW.month == 12))
    parser = ArgumentParser(
        description="AoC all - run many solvers against many inputs"
    )
    parser.add_argument(
        "-p",
        "--plugins",
        nargs=None if len(plugins) == 1 else "+",
        choices=plugins,
        # default=plugins,
        help="List of plugins (solvers) to evaluate, all by default.",
    )
    parser.add_argument(
        "--no-cache",
        nargs="*",
        choices=plugins,
        help="Do not read plugins' supported days from cache, either specific ones or all configured.",
    )
    parser.add_argument(
        "-y",
        "--years",
        metavar=f"({years[0]}-{years[-1]})",
        type=int,
        nargs=None if len(years) == 1 else "+",
        choices=years,
        # default=years,
        help="AoC years to run, all by default.",
    )
    parser.add_argument(
        "-d",
        "--days",
        metavar=f"({days[0]}-{days[-1]})",
        type=int,
        nargs=None if len(days) == 1 else "+",
        choices=days,
        # default=days,
        help="AoC days to run, all by default.",
    )
    parser.add_argument(
        "-a",
        "--accounts",
        nargs=None if len(accounts) == 1 else "+",
        choices=accounts,
        # default=accounts,
        help="accounts to run each plugin with, all by default.",
    )
    parser.add_argument(
        "-s",
        "--no-submit",
        action="store_false",
        dest="autosubmit",
        help="disable autosubmit.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all",
        help="Run everything - ignore all other options (except --no-submit)",
    )
    args = []
    rc_file = Path(".runrc")
    if rc_file.is_file():
        with open(rc_file, "r") as rc:
            for line in rc:
                if line.lstrip()[0] == '#':
                    continue
                args.extend(line.split())
    args.extend(sys.argv[1:])
    return parser.parse_args(args)


def year_from_name(name:str):
    """
    I return the first number in the given name, or zero if no digits were
    found. E.g., 'bob123' gives 123 and '12and34' gives 12 (not 1234).
    """
    name = re.sub(r"^[a-zA-Z_]*", r"", name)
    name = re.sub(r"^(\d+).*", r"\1", name)
    return 0 if name == '' else int(name)


def _load_plugins() -> list[Plugin]:
    plugins_by_name = dict()
    for ep in entry_points(group="barneyb_aoc_all.support"):
        support = ep
        name = ep.name
        if name in plugins_by_name:
            raise RuntimeError(f"Multiple entry points named '{name}' found")
        ep = entry_points(group="barneyb_aoc_all.solve", name=name)
        if len(ep) == 0:
            raise RuntimeError(f"No solve entry point found for '{name}'")
        if len(ep) > 1:
            raise RuntimeError(f"Found {len(ep)} solve entry points for '{name}'")
        (ep,) = ep
        plugins_by_name[name] = Plugin(name, support, ep)
    return sorted(plugins_by_name.values(),
                  key=lambda p: (-year_from_name(p.name), p.name))


def _load_days(plugins: list[Plugin], no_cache: list[str]) -> list[Day]:
    to_run = set()
    W_PLUGIN = max([len(p.name) for p in plugins])
    plugin_cache = dict()
    save_cache = False
    cache_file = Path(".plugin_cache.json")
    if cache_file.is_file():
        with open(cache_file, "r") as cache:
            try:
                plugin_cache = json.load(cache)
            except Exception as err:
                print(f"Failed to load plugin cache: {err}")
    for p in plugins:
        read_cache = no_cache is None or (no_cache and p.name not in no_cache)
        if p.name in plugin_cache and read_cache:
            print(f"{p.name:>{W_PLUGIN}}: from cache   ", end="")
            days = {(y, d) for [y, d] in plugin_cache[p.name]}
        else:
            print(f"{p.name:>{W_PLUGIN}}: requesting...", end="", flush=True)
            days = p.days
            plugin_cache[p.name] = list(days)
            save_cache = True
        to_run.update(days)
        n = len(days)
        print(f"{n:>3} {"day" if n == 1 else "days"}")
    if save_cache:
        with open(cache_file, "w") as cache:
            json.dump(plugin_cache, cache)
    to_run = [Day(y, d) for (y, d) in to_run]
    to_run.sort(key=lambda d: d.year * 100 + d.day, reverse=True)
    return [d for d in to_run if d.is_official]


def get_mark(puzzle: Puzzle, part: PuzzlePart, val, autosubmit: bool):
    if val in NON_ANSWER:
        return MARK_SKIP
    if getattr(puzzle, f"answered_{part}"):
        result = val == getattr(puzzle, f"answer_{part}")
    elif autosubmit:
        submit(
            val, part=part, day=puzzle.day, year=puzzle.year, reopen=False, quiet=True
        )
        result = getattr(puzzle, f"answered_{part}")
    else:
        return MARK_UNKNOWN
    return MARK_CORRECT if result else MARK_INCORRECT


def run_with_timeout(
        entry_point: EntryPoint,
        timeout: float,
        dt: float = 0.1,
        capture: bool = True,
        **kwargs,
) -> tuple[str, str, float, int, str]:
    t0 = time.time()
    func = entry_point.load()
    future = _timeout_wrapper(func, capture=capture, timeout=timeout, **kwargs)
    while not future.done():
        time.sleep(dt)
    walltime = time.time() - t0
    reportnanos = None
    try:
        result = future.result()
        if len(result) == 2:
            a, b = result
        elif len(result) == 3:
            a, b, reportnanos = result
        else:
            raise TypeError("Solve must return a 2- or 3-tuple")
    except Exception as err:
        a = b = ""
        error = repr(err)[:100]
    else:
        error = ""
        # longest correct answer seen so far has been 57 chars
        # that was the first example data from 2019/12/9 (i.e. the quine)
        a = str(a)[:60]
        b = str(b)[:60]
    return a, b, walltime, reportnanos, error


def format_time(t: float, conv: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    if t < timeout / 4:
        color = "green"
    elif t < timeout / 2:
        color = "yellow"
    else:
        color = "red"
    return colored(f"{t:{conv}}", color)

line_text = ""
def echo(txt):
    global line_text
    line_text += txt
    print(f"\r{line_text}", end="")
def echoln(txt = None):
    global line_text
    if txt:
        line_text += txt
    print(f"\r{line_text}")
    line_text=""

def main():
    t0 = time.time()
    solve_time = 0
    plugins = _load_plugins()
    TOKENS = _load_users()

    args = _load_args([p.name for p in plugins], [a for a in TOKENS])
    if not args.all:
        if args.plugins:
            keep = set(args.plugins)
            plugins = [p for p in plugins if p.name in keep]
    to_run = _load_days(plugins, args.no_cache)
    if not args.all:
        if args.accounts:
            keep = set(args.accounts)
            TOKENS = {a: t for a, t in TOKENS.items() if a in keep}
        if args.years:
            keep = set(args.years)
            to_run = [d for d in to_run if d.year in keep]
        if args.days:
            keep = set(args.days)
            to_run = [d for d in to_run if d.day in keep]

    if len(to_run) == 0:
        print(
            f"The registered {"plugin" if len(plugins) == 1 else "plugins"} ({", ".join(p.name for p in plugins)}) cannot solve any of the requested puzzle(s).")
        exit(1)

    N_ACCOUNTS = len(TOKENS)
    W_ACCOUNT = max([len(p) for p in TOKENS])
    W_PLUGIN = max([len(p.name) for p in plugins])
    W_TITLE = max([len(d.title) for d in to_run]) + 1

    DIVIDER = colored(" | ", "white")
    W_DIVIDER = 3
    W_LEFT = W_TITLE + W_DIVIDER + W_PLUGIN
    RULE = colored(
        "=" * (W_LEFT + W_DIVIDER + N_ACCOUNTS * (W_ACCOUNT + W_DIVIDER) + 10), "white"
    )

    echo(f"     {'':>{W_LEFT}}{DIVIDER}")
    for a in TOKENS:
        echo(f"{a:^{W_ACCOUNT}}{DIVIDER}")
    echoln()
    last_year = None
    last_day = None
    for d in to_run:
        if d.year != last_year:
            ys = colored(str(d.year), "red")
            echoln(f"{ys} {RULE}")
            last_year = d.year
            last_day = None
        for p in plugins:
            if d.yd not in p.days:
                continue
            if d.day != last_day:
                ds = colored(f"{d.day:>4}", "green")
                echo(f"{ds} {d.title:<{W_TITLE}}{DIVIDER}")
                last_day = d.day
            else:
                echo(f"{'':4} {'':{W_TITLE + W_DIVIDER}}")
            echo(f"{p.name:>{W_PLUGIN}}{DIVIDER}")
            total_wall = 0
            total_report = 0
            for token in TOKENS.values():
                puzzle = d.get_puzzle(token)
                a, b, walltime, reportnanos, error = run_with_timeout(
                    entry_point=p.solve,
                    timeout=DEFAULT_TIMEOUT,
                    year=d.year,
                    day=d.day,
                    data=puzzle.input_data,
                )
                total_wall += walltime
                if reportnanos is not None:
                    reporttime = reportnanos / NS_PER_S
                    total_report += reporttime
                    solve_time += reporttime
                else:
                    solve_time += walltime
                if error:
                    if error.startswith("TimeoutError("):
                        mark = MARK_TIMEOUT
                    else:
                        echoln()
                        print(f"Error retrieving answers: {error}")
                        exit(1)
                else:
                    mark = get_mark(puzzle, "a", a, args.autosubmit)
                    if  d.is_last_day:
                        mark += MARK_LAST_HALF
                    else:
                        if mark == MARK_SKIP:
                            mark += MARK_SKIP if b in NON_ANSWER else MARK_UNKNOWN
                        elif mark != MARK_CORRECT:
                            mark += MARK_UNKNOWN
                        else:
                            mark += get_mark(puzzle, "b", b, args.autosubmit)
                mark_stats.update(mark)
                echo(colorize(f"{mark:^{W_ACCOUNT}}{DIVIDER}"))
            if total_report == 0:
                echoln(
                    colored("[", "white")
                    + format_time(total_wall / N_ACCOUNTS, "6.2f")
                    + colored(" s]", "white")
                )
            else:
                echoln(
                    format_time(total_report / N_ACCOUNTS, "8.3f")
                    + colored("s", "white")
                )

    def time_total(label: str, sec: float):
        s = f"{label}: {sec:7.2f} "
        echo(
            f"{s:>{5 + W_TITLE + W_DIVIDER + W_PLUGIN + W_DIVIDER + N_ACCOUNTS * (W_ACCOUNT + W_DIVIDER) + 8}}",
        )
        echoln(colored("s", "white"))

    echoln(f"{'':5}{RULE}")
    time_total("solve", solve_time)
    time_total("wall", time.time() - t0)

    if MARK_INCORRECT in mark_stats:
        echoln(colorize(f"¡¡ {mark_stats[MARK_INCORRECT]} incorrect ({MARK_INCORRECT_EMOJI}) !!"))
    if MARK_TIMEOUT in mark_stats:
        echoln(colorize(f"¡ {mark_stats[MARK_TIMEOUT]} timed out ({MARK_TIMEOUT_EMOJI}) !"))
    if MARK_SKIP in mark_stats:
        echoln(colorize(f"{mark_stats[MARK_SKIP]} skipped ({MARK_SKIP})"))
    if MARK_UNKNOWN in mark_stats:
        echoln(colorize(f"{mark_stats[MARK_UNKNOWN]} unknown ({MARK_UNKNOWN_EMOJI}) (not submitted)"))


if __name__ == "__main__":
    main()
