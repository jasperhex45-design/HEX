"""Release-only smoke checks using synthetic inputs and isolated state.

Run with --source DIR --python PYTHON or with --exe COMPILED_EXE.
All environment changes apply only to child processes. No media is generated.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    parser = argparse.ArgumentParser()
    entry = parser.add_mutually_exclusive_group(required=True)
    entry.add_argument("--source", type=Path)
    entry.add_argument("--exe", type=Path)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report = args.report.resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    command = [str(args.exe.resolve())] if args.exe else [args.python, "-m", "hexagent"]
    run_dir = Path(tempfile.mkdtemp(prefix="release-smoke-", dir=args.report.parent))
    env = os.environ.copy()
    for key in ("HEX_HARNESS", "HEX_AESTHETIC", "HEX_VISIBLE_GATE", "HEX_LOOP", "HEX_STRICT", "HEX_ALLOW_GEN", "HEX_TRANSCRIPT", "HEX_MCP_ADMIN"):
        env.pop(key, None)
    env.update(HEX_HOME=str(run_dir / "cli-home"), HEX_NO_GEN="1", HEX_BACKENDS_SCAN="0", PYTHONUTF8="1", PYTHONPATH=str(args.source.resolve()) if args.source else "")
    report = {
        "at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
        "command": command,
        "cwd": str(run_dir),
        "synthetic_inputs": True,
        "media_generated": False,
        "environment": {key: env[key] for key in ("HEX_HOME", "HEX_NO_GEN", "HEX_BACKENDS_SCAN", "PYTHONPATH")},
        "checks": [],
        "transcript": [],
        "ok": False,
    }

    def check(name: str, condition: bool, detail=None):
        report["checks"].append({"name": name, "ok": bool(condition), "detail": detail})
        assert condition, f"{name}: {detail}"

    def cli(arguments: list[str], payload=None, expect_success=True):
        process = subprocess.run(command + arguments, input=None if payload is None else json.dumps(payload, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8", env=env, cwd=run_dir, timeout=60)
        try:
            output = json.loads(process.stdout)
        except json.JSONDecodeError:
            output = process.stdout.strip()
        report["transcript"].append({"arguments": arguments, "payload": payload, "returncode": process.returncode, "stdout": output, "stderr": process.stderr})
        if expect_success:
            check("cli " + " ".join(arguments), process.returncode == 0, output if process.returncode else None)
            if isinstance(output, dict):
                check("cli response ok", output.get("ok") is True, output.get("errors"))
                check("cli response version", output.get("version") == args.expected_version, output.get("version"))
        return output

    try:
        check("isolated fresh home", not Path(env["HEX_HOME"]).exists())
        check("version string", cli(["--version"]) == f"hexagent {args.expected_version}")
        guide = cli(["guide"])
        check("default guide runtime data", len(guide["guide"]) > 500)
        full_guide = cli(["guide", "--full"])
        check("full guide and aesthetics runtime data", len(full_guide["guide"]) > len(guide["guide"]))
        start = cli(["start", "--brief", "【发布冒烟模拟输入】我用 Midjourney，只要提示词，做一张 1:1 的橘猫头像"])
        check("start default harness order", start.get("order", {}).get("step") == "understand", start.get("order"))
        check("start selected model", start["understood"]["模型"]["value"] == "midjourney")
        check("prompt only route", start.get("route", {}).get("id") == "prompt_only")
        asked = cli(["turn"], {"ask": [
            {"aspect": "风格", "q": "头像想用哪种表现？", "options": ["写实摄影", "平面插画"], "why": "决定材质和光影"},
            {"aspect": "构图", "q": "猫在头像中怎么放？", "options": ["头肩居中", "侧身靠右"], "why": "决定圆形裁切的位置"},
        ]})
        check("ask waits for synthetic user", asked.get("order", {}).get("wait") is True)
        vision = {
            "feeling": "让人觉得亲切又有一点好奇",
            "line": "橘猫头肩居中看向窗外，奶油色背景衬着眼睛",
            "concept": "温暖安静的背景里，橘猫的眼睛向窗外追着一点光",
            "twist": {"from": "none", "take": "用耳朵的一点倾斜让静止头像像在倾听"},
        }
        understood = cli(["turn"], {"user": "写实摄影，头肩居中，奶油色背景", "brief": {"set": [
            {"aspect": "主体", "value": "橘猫", "source": "user", "quote": "橘猫头像"},
            {"aspect": "用途", "value": "头像", "source": "user", "quote": "头像"},
            {"aspect": "风格", "value": "写实摄影", "source": "user", "quote": "写实摄影"},
            {"aspect": "构图", "value": "头肩居中", "source": "user", "quote": "头肩居中"},
        ], "unclear": []}, "vision": vision})
        status = cli(["status"])
        prompt = "An orange cat head and shoulders centered, ears tilted toward an unseen sound, eyes looking toward a window on the left, one soft window light from the left, warm cream background with a tiny blue reflection in the eyes, rounded silhouette fully inside a circular crop, shallow depth of field photographed on a 50mm lens, no text"
        draft = {
            "model": "midjourney", "aspect_ratio": "1:1",
            "prompt": prompt.replace(", no text", ""),
            "decisions": [
                {"aspect": "主体", "what": "橘猫头肩", "source": "user", "quote": "橘猫头像", "at": "orange cat head and shoulders"},
                {"aspect": "光", "what": "左侧单一窗光", "source": "hex", "why": "让猫眼睛的反光清晰", "at": "one soft window light from the left"},
                {"aspect": "色调", "what": "奶油色底和一点蓝色眼部反光", "source": "hex", "why": "暖背景衬托猫眼里的冷色反光", "at": "warm cream background with a tiny blue reflection in the eyes"},
                {"aspect": "构图", "what": "头肩居中并留在圆形裁切内", "source": "hex", "why": "头像圆形裁切后保留猫耳", "at": "rounded silhouette fully inside a circular crop"},
            ],
            "selfcheck": [
                {"id": "u1", "at": "rounded silhouette fully inside a circular crop", "why": "圆形头像中保留猫耳和下巴"},
                {"id": "u2", "at": "orange cat head and shoulders centered", "why": "缩小后仍靠橘色和头肩形状识别"},
                {"id": "u3", "at": "warm cream background", "why": "简单背景减少主体周围的干扰"},
                {"id": "u4", "at": "orange cat head and shoulders", "why": "按猫的头肩而非人像描写"},
                {"id": "v", "at": "eyes looking toward a window on the left", "why": "朝窗外的眼神落实好奇的视觉定位"},
            ],
        }
        drafted = cli(["turn"], {"draft": draft})
        check("draft waiting for user", drafted.get("order", {}).get("wait") is True, drafted.get("order"))
        ambiguous = cli(["turn"], {"user": "嗯"})
        check("ambiguous reply does not confirm", ambiguous.get("user_reply_is") == "ambiguous", ambiguous.get("user_reply_is"))
        check("ambiguous reply state remains pending", cli(["status"]).get("confirmed") is False)
        confirmed = cli(["turn"], {"user": "确认"})
        check("explicit reply confirms", confirmed.get("user_reply_is") == "confirm", confirmed.get("user_reply_is"))
        check("prompt delivered", bool(confirmed.get("delivery")), confirmed.get("delivery"))
        check("confirmation persisted", bool(cli(["status"]).get("confirmed")))
        check("generation not issued", not confirmed.get("generation", {}).get("issued"))

        env["HEX_HOME"] = str(run_dir / "mcp-home")
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "release-smoke-synthetic", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "hex_guide", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "hex_guide", "arguments": {"full": True}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "hex_start", "arguments": {"brief": "【发布冒烟模拟输入】只要提示词，做一张植物海报", "caps": [], "host": "generic"}}},
        ]
        process = subprocess.run(command + ["mcp"], input="\n".join(json.dumps(item, ensure_ascii=False) for item in messages) + "\n", capture_output=True, text=True, encoding="utf-8", env=env, cwd=run_dir, timeout=60)
        responses = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
        report["transcript"].append({"arguments": ["mcp"], "input": messages, "returncode": process.returncode, "stdout": responses, "stderr": process.stderr})
        check("MCP exit", process.returncode == 0, process.stderr)
        check("MCP response count", len(responses) == 5, len(responses))
        by_id = {item["id"]: item for item in responses}
        check("MCP initialize version", by_id[1]["result"]["serverInfo"]["version"] == args.expected_version)
        names = {item["name"] for item in by_id[2]["result"]["tools"]}
        check("MCP tools", names == {"hex_start", "hex_turn", "hex_status", "hex_taste", "hex_style", "hex_guide"}, sorted(names))
        for message_id, name in ((3, "guide"), (4, "full guide"), (5, "start")):
            result = by_id[message_id]["result"]
            check("MCP " + name, result.get("structuredContent", {}).get("ok") is True and not result.get("isError"), result.get("structuredContent", {}).get("errors"))
        report["ok"] = True
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "checks": len(report["checks"]), "report": str(args.report), "error": report.get("error")}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
