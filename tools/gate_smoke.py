"""Exercise dev17 comparison composition via CLI using a synthetic session fixture.

Fixture images are solid-color test PNGs, not generated artwork. This checks
Pillow imports, JPEG codecs, fonts, pair files and current-image binding.
It makes no assertion about image quality or a real generation service.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib


def png(color: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    pixels = (b"\x00" + bytes(color) * 64) * 96
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 96, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def main() -> int:
    parser = argparse.ArgumentParser()
    entry = parser.add_mutually_exclusive_group(required=True)
    entry.add_argument("--exe", type=Path)
    entry.add_argument("--source", type=Path)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report = args.report.resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="gate-smoke-", dir=args.report.parent))
    state_dir = run_dir / "synthetic-home"
    command = [str(args.exe.resolve())] if args.exe else [args.python, "-m", "hexagent"]
    env = os.environ.copy()
    for key in ("HEX_HARNESS", "HEX_AESTHETIC", "HEX_VISIBLE_GATE", "HEX_LOOP", "HEX_STRICT", "HEX_ALLOW_GEN", "HEX_TRANSCRIPT", "HEX_MCP_ADMIN"):
        env.pop(key, None)
    env.update(HEX_HOME=str(state_dir), HEX_NO_GEN="1", HEX_BACKENDS_SCAN="0", PYTHONUTF8="1", PYTHONPATH=str(args.source.resolve()) if args.source else "")
    report = {"at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(), "command": command, "cwd": str(run_dir), "synthetic_session_fixture": True, "synthetic_solid_color_images": True, "generation_service_called": False, "checks": [], "transcript": [], "ok": False}

    def check(name: str, condition: bool, detail=None):
        report["checks"].append({"name": name, "ok": bool(condition), "detail": detail})
        assert condition, f"{name}: {detail}"

    def cli(arguments: list[str]):
        process = subprocess.run(command + arguments, capture_output=True, text=True, encoding="utf-8", env=env, cwd=run_dir, timeout=90)
        output = json.loads(process.stdout)
        report["transcript"].append({"arguments": arguments, "returncode": process.returncode, "stdout": output, "stderr": process.stderr})
        check("cli " + " ".join(arguments[:1]), process.returncode == 0 and output.get("ok") is True, output.get("errors"))
        check("version", output.get("version") == args.expected_version, output.get("version"))
        return output

    try:
        start = cli(["start", "--brief", "【发布关卡合成夹具】做一张橘猫头像"])
        session_path = state_dir / "sessions" / f"{start['session']}.json"
        state = json.loads(session_path.read_text(encoding="utf-8"))
        candidate = state_dir / "synthetic-candidate.png"
        candidate.write_bytes(png((220, 120, 20)))
        benchmark = state_dir / "approved" / "头像" / "synthetic-benchmark.png"
        benchmark.parent.mkdir(parents=True)
        benchmark.write_bytes(png((20, 100, 180)))
        image_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
        binding = hashlib.sha256(image_hash.encode() + benchmark.read_bytes()).hexdigest()
        # Only fixture state is seeded. CLI status exercises the shipped gate path.
        state.update(caps=["see"], confirmed=None, loop=True, harness=True, host_read=True)
        state["drafts"] = [{"hash": "synthetic-ticket-hash", "draft_id": "d0-synthetic-fixture", "model": "gpt-image", "prompt": "Synthetic fixture."}]
        state["generation"] = {"hash": "synthetic-ticket-hash", "preview": True, "draft_id": "d0-synthetic-fixture", "draft_index": 0}
        state["receipts"] = [{"id": "synthetic-receipt", "ticket_hash": "synthetic-ticket-hash", "status": "completed", "seq": 999, "artifacts": [{"label": "synthetic-candidate.png", "path": str(candidate)}]}]
        session_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        output = cli(["status"])
        check("inspect order", output.get("order", {}).get("step") == "inspect", output.get("order"))
        gate = output["order"].get("gate", {})
        check("gate ready including Pillow/font/JPEG", gate.get("status") == "ready", gate)
        check("three votes required", gate.get("votes") == 3, gate.get("votes"))
        pairs = gate.get("pairs", [])
        check("two candidate-side pairings", len(pairs) == 2, pairs)
        for pair, side in zip(pairs, ("L", "R")):
            path = Path(pair["image"])
            check("pair " + side + " exists", path.is_file() and path.stat().st_size > 1024, str(path))
            check("pair " + side + " JPEG signature", path.read_bytes().startswith(b"\xff\xd8\xff"))
            check("pair " + side + " candidate and benchmark binding", pair["id"] == binding[:6] + "-b1" + side, pair["id"])
        report["ok"] = True
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "checks": len(report["checks"]), "report": str(args.report), "error": report.get("error")}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
