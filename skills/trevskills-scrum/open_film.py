#!/usr/bin/env python3
"""Open an existing film file in VectorCraft on this Mac, from a direct task or the CLI.

  python3 open_film.py --name WORDS

Looks at the top level of the film folder for `.vectorcraft` files. A file whose name without its `-Reg-<w>x<h>`
ending equals the words (case, spaces and punctuation ignored) wins; otherwise every file holding all the words
matches. One match is opened; several are listed and nothing opens. It never prints, builds, resizes or writes.

Stdlib only. Env: SCRUM_FILM_DIR (the film folder; default ~/Desktop/ArtFiles/Screen Printing).
"""
import argparse, os, re, subprocess, sys  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from open_order import words  # noqa: E402  the one word splitter

DEFAULT_DIR = "~/Desktop/ArtFiles/Screen Printing"
SUFFIX = ".vectorcraft"
REG_ENDING = re.compile(r"-Reg-\d+(?:\.\d+)?x\d+(?:\.\d+)?\Z", re.I)
OPEN_TIMEOUT = 10
LIST_MAX = 10
NOTHING = "Nothing was opened."


class FilmError(Exception):
    """A reason nothing was opened; main prints it and exits 1."""


def film_dir() -> Path:
    return Path(os.environ.get("SCRUM_FILM_DIR") or DEFAULT_DIR).expanduser()


def open_film(name: str) -> str:
    """Open the one film file `name` picks and say so; the choices when several match. Raises FilmError otherwise."""
    wanted = words(name)
    if not wanted:
        raise FilmError(f"The film name has no letters or digits. {NOTHING}")
    folder = film_dir()
    try:
        files = sorted((p for p in folder.iterdir() if p.suffix.lower() == SUFFIX and p.is_file()),
                       key=lambda p: p.name.casefold())
    except OSError as e:
        raise FilmError(f"The film folder {folder} cannot be read ({e.strerror or e}). {NOTHING}") from None
    squashed = "".join(wanted)
    found = [p for p in files if "".join(words(REG_ENDING.sub("", p.stem))) == squashed]
    if not found:
        found = [p for p in files if set(wanted) <= set(words(p.stem))]
    if not found:
        raise FilmError(f"No film file matches '{name.strip()}'. {NOTHING}")
    if len(found) > 1:
        shown = ", ".join(p.name for p in found[:LIST_MAX])
        more = f", and {len(found) - LIST_MAX} more" if len(found) > LIST_MAX else ""
        return f"{len(found)} film files match '{name.strip()}': {shown}{more}. {NOTHING}"
    path = found[0]
    try:
        done = subprocess.run(["open", "-a", "VectorCraft", str(path)], capture_output=True, text=True,
                              timeout=OPEN_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise FilmError(f"VectorCraft could not open {path.name} ({e}). {NOTHING}") from None
    if done.returncode != 0:
        why = " ".join((done.stderr or "").split()) or f"exit {done.returncode}"
        raise FilmError(f"VectorCraft could not open {path.name} ({why}). {NOTHING}")
    return f"Opened {path.name} in VectorCraft."


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Open an existing film file in VectorCraft.")
    parser.add_argument("--name", required=True)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        print(open_film(args.name))
    except FilmError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
