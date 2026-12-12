"""PyInstaller launch target for both the terminal and desktop executables."""

from pathlib import Path
import sys

from tandem.cli import main


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0].startswith("-psn_"):
        args = args[1:]
    if not args and Path(sys.executable).stem.casefold() == "tandem":
        args = ["gui"]
    raise SystemExit(main(args))
