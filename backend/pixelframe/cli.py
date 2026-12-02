"""Command-line tools.

Convert media on a capable computer and push it to a Raspberry Pi::

    python -m pixelframe.cli process clip.mp4 --fps 12 --fit fill --push http://pixelframe.local:8000
    python -m pixelframe.cli process cover.jpg --out cover.pixelframe.zip
    python -m pixelframe.cli info bundle.pixelframe.zip
"""

from __future__ import annotations

import argparse
import getpass
import io
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import httpx

from .config import ProcessingRole, Settings
from .media.formats import MANIFEST_NAME, ProcessingSettings
from .media.processor import process_original
from .media.storage import check_extension, detect_format, sanitize_filename, title_from_filename


def _bundle_zip(out_dir: Path, title: str, media_type: str, filename: str, fmt: str, ps: ProcessingSettings) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in out_dir.iterdir():
            zf.write(p, p.name)
        zf.writestr("media.json", json.dumps({
            "title": title, "media_type": media_type, "original_filename": filename, "source_format": fmt,
            "metadata": {"processing": ps.model_dump()},
        }))
    return buf.getvalue()


def cmd_process(args: argparse.Namespace) -> int:
    src = Path(args.file)
    if not src.is_file():
        print(f"error: {src} not found", file=sys.stderr)
        return 2
    name = sanitize_filename(src.name)
    check_extension(name)
    with open(src, "rb") as fh:
        fmt = detect_format(fh.read(32))
    if fmt is None:
        print("error: unsupported file content", file=sys.stderr)
        return 2
    ps = ProcessingSettings(
        fit=args.fit, crop_x=args.crop_x, crop_y=args.crop_y, zoom=args.zoom, fps=args.fps,
        brightness=args.brightness, contrast=args.contrast, saturation=args.saturation,
        dither=args.dither, color_depth=args.color_depth, start_time=args.start, end_time=args.end, loop=not args.no_loop,
    )
    kind = "video" if fmt in ("mp4", "webm") else "animation" if fmt == "gif" else "image"
    media_type = args.type or kind
    title = args.title or title_from_filename(name)
    tmp = Path(tempfile.mkdtemp(prefix="pixelframe-"))
    try:
        cfg = Settings(data_dir=tmp, processing_role=ProcessingRole.FULL, generate_samples=False,
                       max_video_seconds=args.max_seconds)
        out = tmp / "bundle"
        manifest = process_original(
            media_id="cli", original=src, original_filename=name, source_format=fmt, media_type=media_type,
            ps=ps, out_dir=out, cfg=cfg, progress=lambda p: print(f"\r  processing {p * 100:5.1f}%", end="", flush=True),
        )
        print(f"\r  {manifest.frame_count} frame(s), {manifest.fps:g} fps, {manifest.duration:g}s")
        data = _bundle_zip(out, title, media_type, name, fmt, ps)
        if args.out:
            Path(args.out).write_bytes(data)
            print(f"  wrote {args.out} ({len(data) / 1024:.0f} KiB)")
        if args.push:
            return _push(args.push.rstrip("/"), data, title, args.password)
        if not args.out:
            default = Path(f"{Path(name).stem}.pixelframe.zip")
            default.write_bytes(data)
            print(f"  wrote {default}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _push(base: str, data: bytes, title: str, password: str | None) -> int:
    headers = {"X-PixelFrame-Client": "cli"}
    with httpx.Client(timeout=60.0) as client:
        auth = client.get(f"{base}/api/auth/status").json()
        if auth.get("auth_enabled"):
            pw = password or getpass.getpass("PIXELFRAME password: ")
            r = client.post(f"{base}/api/auth/login", json={"password": pw}, headers=headers)
            if r.status_code != 200:
                print("error: login failed", file=sys.stderr)
                return 1
            headers["Authorization"] = f"Bearer {r.json()['token']}"
        r = client.post(f"{base}/api/media/import", headers=headers,
                        files={"file": ("bundle.zip", data, "application/zip")}, data={"title": title})
    if r.status_code != 201:
        print(f"error: import failed ({r.status_code}): {r.text[:300]}", file=sys.stderr)
        return 1
    print(f"  pushed to {base} as {r.json()['id']}")
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    with zipfile.ZipFile(args.bundle) as zf:
        print(json.dumps(json.loads(zf.read(MANIFEST_NAME)), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pixelframe", description="PIXELFRAME media tools")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("process", help="convert a file into a 64×64 PIXELFRAME bundle")
    pr.add_argument("file")
    pr.add_argument("--out", help="write bundle .zip here")
    pr.add_argument("--push", help="upload to a PIXELFRAME, e.g. http://pixelframe.local:8000")
    pr.add_argument("--password", help="access password (prompted if needed)")
    pr.add_argument("--title")
    pr.add_argument("--type", choices=["album_art", "image", "animation", "video"])
    pr.add_argument("--fit", choices=["fill", "fit"], default="fill")
    pr.add_argument("--crop-x", type=float, default=0.5)
    pr.add_argument("--crop-y", type=float, default=0.5)
    pr.add_argument("--zoom", type=float, default=1.0)
    pr.add_argument("--fps", type=float)
    pr.add_argument("--brightness", type=float, default=1.0)
    pr.add_argument("--contrast", type=float, default=1.0)
    pr.add_argument("--saturation", type=float, default=1.0)
    pr.add_argument("--dither", choices=["none", "floyd_steinberg", "ordered"], default="none")
    pr.add_argument("--color-depth", type=int, default=8)
    pr.add_argument("--start", type=float, default=0.0)
    pr.add_argument("--end", type=float)
    pr.add_argument("--max-seconds", type=float, default=30.0)
    pr.add_argument("--no-loop", action="store_true")
    pr.set_defaults(func=cmd_process)
    inf = sub.add_parser("info", help="show a bundle's manifest")
    inf.add_argument("bundle")
    inf.set_defaults(func=cmd_info)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
