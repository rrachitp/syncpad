"""syncpad: no arguments opens the desktop app; subcommands run headless tools."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from .ui.app import main as gui

        return gui()
    p = argparse.ArgumentParser(prog="syncpad")
    sub = p.add_subparsers(dest="cmd", required=True)
    lab = sub.add_parser("lab", help="run the convergence simulation")
    lab.add_argument("--replicas", type=int, default=5)
    lab.add_argument("--ops", type=int, default=2000)
    lab.add_argument("--partition", type=float, default=0.3)
    lab.add_argument("--duplicate", type=float, default=0.15)
    lab.add_argument("--trials", type=int, default=1)
    lab.add_argument("--seed", type=int, default=1)
    sub.add_parser("bench", help="typing and merge speed")
    code = sub.add_parser("code", help="print a new workspace code")
    code.add_argument("--count", type=int, default=1)
    args = p.parse_args(argv)
    if args.cmd == "lab":
        from .core.lab import simulate

        ok = 0
        for t in range(args.trials):
            r = simulate(args.replicas, args.ops, args.partition, args.duplicate, seed=args.seed + t)
            ok += r.converged
            if args.trials == 1:
                print(json.dumps({k: v for k, v in r.__dict__.items() if k not in ("final_text", "divergence")}, indent=2))
        print(f"{ok}/{args.trials} trials converged")
        return 0 if ok == args.trials else 1
    if args.cmd == "bench":
        from .core.lab import benchmark

        print(json.dumps(benchmark(), indent=2))
        return 0
    if args.cmd == "code":
        from .core.crypto import new_workspace_code

        for _ in range(args.count):
            print(new_workspace_code())
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
