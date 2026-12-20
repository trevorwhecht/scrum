#!/usr/bin/env python3
"""Design gate (job 2626): spec.md `## Design rows` (D-01, ...) must each render at 1920 Chrome and 430 WebKit.

  design-gate.py paths <spec.md>                          JSON {"rows": [{id, route, design}], "paths": [...]}
  design-gate.py check <spec.md> <render_dir> <out.md>    reads <render_dir>/manifest.json; out.md line 1 is
                                                          `DESIGN GATE: PASS|FAIL|n/a`, then `- D-NN <route> PASS|FAIL <why>` per row.
A row with no route, an unrendered route or a missing shot is FAIL, never skipped. Exit 1 on FAIL. Stdlib only."""
import json, os, re, shutil, sys, tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # works through the skill symlink
import render as render_py  # noqa: E402
from render import slug  # noqa: E402  (one slug, so the shot names match render.py's)

IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")
HTML = (".html", ".htm")  # an HTML mockup is rendered, not copied
ROW = re.compile(r"^\s*\|?\s*(?:[-*]\s*)?\**(D-\d+)\b")  # a list item or a `| D-01 | ... |` table row
FILE = re.compile(r"[~\w./\-]+\.[A-Za-z0-9]{2,5}(?::\d+)?")


def parse(spec_path) -> dict:
    """Rows of the `## Design rows` section: id, route (first `route: /x`, else the first /x token that is no file), design file."""
    rows, inside = [], False
    for line in Path(spec_path).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            inside = line.strip().lower() == "## design rows"
            continue
        m = ROW.match(line) if inside else None
        if not m:
            continue
        rest = line[m.end():]
        files = [f for f in FILE.findall(rest) if not f.startswith("/") or "/" in f[1:] or f.lower().split(":")[0].endswith(IMAGES)]
        design = files[0] if files else None
        r = re.search(r"route:\s*(/[^\s,;)|`\"']*)", rest)
        route = r.group(1) if r else None
        if route is None:
            for tok in re.findall(r"(?<![\w./])(/[^\s,;)|`\"']*)", rest):
                if design is None or not design.startswith(tok):
                    route = tok
                    break
        rows.append({"id": m.group(1), "route": route, "design": design})
    return {"rows": rows, "paths": list(dict.fromkeys(r["route"] for r in rows if r["route"]))}


def find_design(spec_path: Path, design: str) -> Path | None:
    name = re.sub(r":\d+$", "", design)
    for base in (Path(name).expanduser(), spec_path.parent / name, Path.cwd() / name):
        if base.is_file() and base.suffix.lower() in IMAGES + HTML:
            return base
    return None


def render_html(src: Path, dest_stem: Path) -> str | None:
    """Render an HTML mockup at 1920 and 430 to <dest_stem>-1920.png and -430.png; None on success, else why not."""
    tmp = tempfile.mkdtemp(prefix="design-gate-")
    try:
        name = src.resolve().name
        manifest = render_py.render("file://" + str(src.resolve().parent), Path(tmp) / "r", ["/" + name])
        page = (manifest.get("pages") or [{}])[0]
        if manifest.get("error") or page.get("status") not in ("ok", "redirected", "http_error"):
            return f"design render failed ({manifest.get('error') or page.get('status') or 'no page'})"
        for w in (1920, 430):
            shot = Path(tmp) / "r" / f"{slug('/' + name)}-{w}.png"
            if not shot.is_file():
                return f"design render failed (no {w} shot)"
            shutil.copyfile(shot, f"{dest_stem}-{w}.png")
        return None
    except Exception as e:  # never let a render crash end the gate without a verdict
        return f"design render failed ({e})"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_row(row, manifest: dict, render_dir: Path) -> tuple[bool, str]:
    route = row["route"]
    if not route:
        return False, "row names no route"
    page = next((p for p in manifest.get("pages") or [] if p.get("path") == route), None)
    if page is None or page.get("status") != "ok":
        return False, f"route not rendered ({page.get('status') if page else 'no page in manifest'})"
    s = slug(route)
    desk = f"{s}-1920.png"
    if desk not in (page.get("shots") or []) or not (render_dir / desk).is_file():
        return False, f"missing {desk}"
    wk = manifest.get("webkit") or {}
    if wk.get("skipped"):
        return False, f"webkit skipped: {wk['skipped']}"
    phone = f"{s}-430-webkit.png"
    wp = next((p for p in wk.get("pages") or [] if p.get("path") == route), None)
    if wp is None or wp.get("status") != "ok" or not (render_dir / phone).is_file():
        return False, f"missing {phone}"
    note = ""
    if row["design"]:
        src = find_design(Path(row["_spec"]), row["design"])
        if src and src.suffix.lower() in HTML:
            why = render_html(src, render_dir / f"{s}-{row['id']}-design")
            if why:
                return False, why
            stem = render_dir / f"{s}-{row['id']}-design"
            note = f" design={stem}-1920.png {stem}-430.png"
        elif src:
            dest = render_dir / f"{s}-{row['id']}-design{src.suffix.lower()}"
            shutil.copyfile(src, dest)
            note = f" design={dest}"
        elif Path(re.sub(r":\d+$", "", row["design"])).suffix.lower() in HTML:
            return False, f"design file {row['design']} not found"
        elif Path(re.sub(r":\d+$", "", row["design"])).suffix.lower() in IMAGES:
            note = f" (design image {row['design']} not found)"
    return True, f"{render_dir / desk} {render_dir / phone}{note}"


def check(spec_path, render_dir, out_md) -> int:
    spec_path, render_dir = Path(spec_path), Path(render_dir)
    rows = parse(spec_path)["rows"]
    if not rows:
        Path(out_md).write_text("DESIGN GATE: n/a\n")
        return 0
    try:
        manifest = json.loads((render_dir / "manifest.json").read_text())
        if not isinstance(manifest, dict):
            manifest = {}
    except (OSError, ValueError):
        manifest = {}
    lines, ok = [], True
    for row in rows:
        row["_spec"] = str(spec_path)
        good, why = check_row(row, manifest, render_dir)
        ok = ok and good
        lines.append(f"- {row['id']} {row['route'] or 'none'} {'PASS' if good else 'FAIL'} {why}")
    Path(out_md).write_text(f"DESIGN GATE: {'PASS' if ok else 'FAIL'}\n" + "\n".join(lines) + "\n")
    return 0 if ok else 1


def main(argv) -> int:
    if len(argv) == 3 and argv[1] == "paths":
        print(json.dumps(parse(argv[2])))
        return 0
    if len(argv) == 5 and argv[1] == "check":
        return check(argv[2], argv[3], argv[4])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
