#!/usr/bin/env python3
"""
perceive.py — deterministic glue for the multimodal <-> coder orchestration.

The perceiver (vision model) is good at *interpreting* images, but three
things are better done in code, deterministically:

  1. capture  — grab a screenshot of the running app (the "run + verify" step).
  2. diff     — locate changed regions between an expected and an actual image,
                so the perceiver re-reads only what changed instead of the whole
                image every iteration.
  3. validate — check that a JSON file conforms to the perception/feedback
                schema (the contract that makes the two agents compatible).

Usage:
  python3 perceive.py capture  --out shot.png
  python3 perceive.py diff     --expected a.png --actual b.png --out diff.json
  python3 perceive.py validate --schema schemas/feedback.schema.json --data feedback.json

Dependencies (optional, per subcommand):
  capture  : none (uses platform screenshot tools)
  diff     : pillow, numpy
  validate : jsonschema
"""

import argparse
import json
import shutil
import subprocess
import sys


def capture(out: str) -> int:
    """Cross-platform screenshot. Returns process exit code."""
    cmd = None
    if sys.platform == "darwin":
        cmd = ["screencapture", "-x", out]
    elif sys.platform.startswith("linux"):
        for candidate in (
            ["import", "-window", "root", out],       # ImageMagick
            ["gnome-screenshot", "-f", out],
            ["scrot", out],
        ):
            if shutil.which(candidate[0]):
                cmd = candidate
                break
        if cmd is None:
            print(
                "[error] no screenshot tool found on Linux; "
                "install scrot / gnome-screenshot / imagemagick",
                file=sys.stderr,
            )
            return 1
    elif sys.platform == "win32":
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen;"
            "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height);"
            "$g = [System.Drawing.Graphics]::FromImage($bmp);"
            "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size);"
            f'$bmp.Save("{out}");'
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
        print(f"captured -> {out}")
        return 0
    else:
        print(f"[error] unsupported platform: {sys.platform}", file=sys.stderr)
        return 1

    subprocess.run(cmd, check=True)
    print(f"captured -> {out}")
    return 0


def _connected_components(mask, score):
    """Label connected changed regions (4-connectivity BFS) -> list of boxes."""
    h, w = mask.shape
    seen = [[False] * w for _ in range(h)]
    regions = []
    dirs = ((-1, 0), (1, 0), (0, -1), (0, 1))
    for y in range(h):
        for x in range(w):
            if mask[y][x] and not seen[y][x]:
                stack = [(y, x)]
                seen[y][x] = True
                minx = maxx = x
                miny = maxy = y
                s = 0.0
                n = 0
                while stack:
                    cy, cx = stack.pop()
                    s += float(score[cy][cx])
                    n += 1
                    minx, maxx = min(minx, cx), max(maxx, cx)
                    miny, maxy = min(miny, cy), max(maxy, cy)
                    for dy, dx in dirs:
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and mask[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            stack.append((ny, nx))
                regions.append(
                    {
                        "bbox": {"x": int(minx), "y": int(miny),
                                 "w": int(maxx - minx + 1), "h": int(maxy - miny + 1)},
                        "mean_change": round(s / n, 1),
                        "area_px": n,
                    }
                )
    regions.sort(key=lambda r: -r["area_px"])
    return regions


def diff(expected_path: str, actual_path: str, out: str, threshold: float) -> int:
    """Compute changed regions between two images; write structured JSON."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError as e:
        print(f"[error] `diff` needs Pillow + numpy: pip install pillow numpy ({e})",
              file=sys.stderr)
        return 1

    a = Image.open(expected_path).convert("RGB")
    b = Image.open(actual_path).convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
        print(f"[warn] resized actual '{actual_path}' to {a.size}", file=sys.stderr)

    A = np.asarray(a, dtype=np.int16)
    B = np.asarray(b, dtype=np.int16)
    score = np.abs(A - B).mean(axis=2)
    mask = score > threshold

    regions = _connected_components(mask, score) if mask.any() else []
    result = {
        "expected": expected_path,
        "actual": actual_path,
        "size": {"w": a.size[0], "h": a.size[1]},
        "threshold": threshold,
        "total_change_pct": round(float(mask.mean()) * 100, 2),
        "regions": regions,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(f"diff -> {out} ({len(regions)} changed region(s), "
          f"{result['total_change_pct']}% of pixels)")
    return 0


def validate(schema_path: str, data_path: str) -> int:
    """Validate a JSON file against a schema (the contract)."""
    try:
        import jsonschema
    except ImportError as e:
        print(f"[error] `validate` needs jsonschema: pip install jsonschema ({e})",
              file=sys.stderr)
        return 1

    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    with open(data_path, encoding="utf-8") as f:
        data = json.load(f)

    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as e:
        loc = "/".join(str(p) for p in e.absolute_path) or "(root)"
        print(f"[invalid] {e.message} at {loc}", file=sys.stderr)
        return 1

    print(f"ok: '{data_path}' is valid against '{schema_path}'")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    cap = sub.add_parser("capture", help="screenshot the running app")
    cap.add_argument("--out", required=True)

    d = sub.add_parser("diff", help="find changed regions between two images")
    d.add_argument("--expected", required=True)
    d.add_argument("--actual", required=True)
    d.add_argument("--out", required=True)
    d.add_argument("--threshold", type=float, default=24.0,
                   help="per-pixel mean channel diff above which a pixel counts as changed")

    v = sub.add_parser("validate", help="validate JSON against a schema")
    v.add_argument("--schema", required=True)
    v.add_argument("--data", required=True)

    args = p.parse_args()
    if args.cmd == "capture":
        return capture(args.out)
    if args.cmd == "diff":
        return diff(args.expected, args.actual, args.out, args.threshold)
    if args.cmd == "validate":
        return validate(args.schema, args.data)
    return 1


if __name__ == "__main__":
    sys.exit(main())
