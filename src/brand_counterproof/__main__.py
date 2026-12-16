"""Load one task on demand; each module owns its own arguments and exit codes."""
from importlib import import_module
import sys

COMMANDS = {
    "competition": "Compare blind brand concepts across creators, judges and seeds",
    "tokens": "Compile a brand palette and constraints to JSON, CSS and contrast checks",
    "visual": "Capture or compare local pages in Chromium (visual extra)",
    "higgsfield": "Plan offline, estimate, or run an explicitly approved generation",
    "evidence": "Track asset versions and verify files, hashes and dependencies",
}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("usage: brand-counterproof COMMAND [ARGS]\n")
        for name, description in COMMANDS.items():
            print(f"  {name:<13}{description}")
        print("\nUse COMMAND --help for task options.")
        return 0
    command, *rest = args
    if command not in COMMANDS:
        print(f"Unknown command: {command}. See brand-counterproof --help.", file=sys.stderr)
        return 2
    task = import_module(f".{command}", __package__)
    # argparse derives the displayed usage from argv[0] when prog is omitted.
    original = sys.argv[0]
    try:
        sys.argv[0] = f"brand-counterproof {command}"
        return task.main(rest)
    finally:
        sys.argv[0] = original


if __name__ == "__main__":
    raise SystemExit(main())
