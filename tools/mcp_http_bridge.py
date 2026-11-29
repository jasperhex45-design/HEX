"""Streamable HTTP MCP 桥接服务（dev21）：供支持远程/本地 HTTP MCP 的客户端（如 Coze / 桌面客户端）连接 hexagent。

位于 tools/ 目录以严格维持 hexagent/ 核心包零网络导入红线；只依赖 Python 标准库。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hexagent import __version__, mcp_server  # noqa: E402


def create_server(host: str = '127.0.0.1', port: int = 8765, token: str = '', cors: str = '') -> ThreadingHTTPServer:
    """创建可监听指定端口（port=0 为自动分配空闲端口）的 Streamable HTTP MCP 服务端。"""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, format, *args):  # noqa: A002
            pass

        def _send_headers(self, code: int, content_type: str, length: int) -> None:
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(length))
            if cors:
                self.send_header('Access-Control-Allow-Origin', cors)
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.end_headers()

        def _write_json(self, code: int, obj) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self._send_headers(code, 'application/json; charset=utf-8', len(raw))
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            if not token:
                return True
            auth = self.headers.get('Authorization', '')
            return auth == f'Bearer {token}'

        def do_OPTIONS(self):  # noqa: N802
            self._send_headers(204, 'text/plain; charset=utf-8', 0)

        def do_GET(self):  # noqa: N802
            path = self.path.split('?', 1)[0]
            if path == '/health':
                self._write_json(200, {'ok': True, 'server': 'hexagent', 'version': __version__, 'transport': 'streamable-http'})
                return
            self._write_json(404, {'ok': False, 'error': 'Not Found'})

        def do_POST(self):  # noqa: N802
            path = self.path.split('?', 1)[0]
            if path != '/mcp':
                self._write_json(404, {'ok': False, 'error': 'Not Found'})
                return
            if not self._authorized():
                self._write_json(401, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32001, 'message': 'Unauthorized'}})
                return
            try:
                clen = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                self._write_json(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid Content-Length'}})
                return
            raw = self.rfile.read(clen) if clen > 0 else b''
            try:
                body = json.loads(raw.decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                self._write_json(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})
                return
            if isinstance(body, list):
                if not body:
                    self._write_json(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid Request'}})
                    return
                replies = []
                with lock:
                    for item in body:
                        rep = mcp_server.handle(item)
                        if rep is not None:
                            replies.append(rep)
                if not replies:
                    self._send_headers(202, 'application/json; charset=utf-8', 0)
                    return
                self._write_json(200, replies)
                return
            with lock:
                rep = mcp_server.handle(body)
            if rep is None:
                self._send_headers(202, 'application/json; charset=utf-8', 0)
                return
            self._write_json(200, rep)

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='HEX Streamable HTTP MCP 桥接服务')
    ap.add_argument('--host', default='127.0.0.1', help='监听地址（默认 127.0.0.1，仅本机回环）')
    ap.add_argument('--port', type=int, default=8765, help='监听端口（默认 8765）')
    ap.add_argument('--token', default='', help='可选 Bearer 鉴权令牌')
    ap.add_argument('--cors', default='', help='可选 Access-Control-Allow-Origin')
    args = ap.parse_args(argv)
    srv = create_server(args.host, args.port, token=args.token, cors=args.cors)
    addr = srv.server_address
    print(f'hexagent streamable-http mcp listening on http://{addr[0]}:{addr[1]}/mcp', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
