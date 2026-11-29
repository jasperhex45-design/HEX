"""数据目录：会话、口味库、交付文件。全部是本地 JSON，原子写入；HEX 不联网。"""
from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

CLOCK = lambda: datetime.now(timezone.utc)  # 测试里可替换


def now() -> str:
    return CLOCK().astimezone(timezone.utc).isoformat(timespec='seconds')


def _safe_home() -> Path:
    """在 MCP 沙箱裁剪掉 USERPROFILE/HOME 时也不因 Path.home() 抛 RuntimeError。"""
    for k in ('USERPROFILE', 'HOME'):
        v = (os.environ.get(k) or '').strip()
        if v:
            return Path(v)
    hd, hp = (os.environ.get('HOMEDRIVE') or '').strip(), (os.environ.get('HOMEPATH') or '').strip()
    if hd and hp:
        return Path(hd + hp)
    try:
        return Path.home()
    except RuntimeError:
        for k in ('LOCALAPPDATA', 'APPDATA'):
            v = (os.environ.get(k) or '').strip()
            if v:
                return Path(v).parent
        return Path(tempfile.gettempdir())


def home() -> Path:
    env = (os.environ.get('HEX_HOME') or '').strip()
    return Path(env) if env else (_safe_home() / '.hexagent')


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, p)


SESSION_ID = re.compile(r'hx-\d{8}-\d{6}-[0-9a-f]{4}')
SESSION_KEYS = {'id': str, 'brief': str, 'messages': list, 'aspects': dict, 'drafts': list, 'refs': list, 'caps': list,
                'topic': list, 'direction_batches': list, 'learned': list}


class BadState(Exception):
    """状态文件或会话编号不可信：报错，绝不覆盖、绝不越出数据目录。"""


def valid_session_id(sid) -> bool:
    return isinstance(sid, str) and SESSION_ID.fullmatch(sid) is not None


def session_path(sid: str) -> Path:
    """会话编号只能是 hx-日期-时间-4位十六进制；路径一定在 sessions/ 目录里（防止 ../ 之类的越界）。"""
    if not valid_session_id(sid):
        raise BadState(f'会话编号格式不对：{str(sid)[:40]!r}（应为 hx-YYYYMMDD-HHMMSS-xxxx）')
    base = (home() / 'sessions').resolve()
    p = (base / f'{sid}.json').resolve()
    if p.parent != base:
        raise BadState('会话路径越出了数据目录')
    return p


def current_id() -> str | None:
    p = home() / 'current'
    if not p.exists():
        return None
    sid = p.read_text(encoding='utf-8').strip()
    if not valid_session_id(sid):
        raise BadState('current 指针内容不是合法的会话编号；HEX 不会使用它（可以 start 新会话覆盖指针）')
    return sid


def set_current(sid: str) -> None:
    session_path(sid)  # 校验
    p = home() / 'current'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(sid, encoding='utf-8')


def load_session(sid: str | None = None) -> dict | None:
    """None = 没有会话；文件存在但读不懂/结构不对 → BadState（不覆盖原文件）。"""
    sid = sid or current_id()
    if not sid:
        return None
    p = session_path(sid)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise BadState(f'会话文件 {sid} 损坏、读不出来；HEX 不会覆盖它。可以 start 一个新会话')
    bad = [k for k, t in SESSION_KEYS.items() if not isinstance(data, dict) or not isinstance(data.get(k), t)] if isinstance(data, dict) else ['整体']
    if bad or data.get('id') != sid:
        raise BadState(f"会话文件 {sid} 结构不对（{'、'.join(bad) or 'id 不符'}）；HEX 不会覆盖它。可以 start 一个新会话")
    return data


def save_session(s: dict) -> None:
    write_json(session_path(s['id']), s)


@contextlib.contextmanager
def lock(timeout: float = 10.0):
    """同一数据目录的写操作串行化（多个宿主进程共用一个 HEX_HOME 时防止互相覆盖）。
    锁文件里记 pid 和时间；超过 60 秒的旧锁视为进程已崩溃留下的，自动清掉。"""
    p = home() / '.lock'
    p.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f'{os.getpid()} {time.time():.0f}'.encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - p.stat().st_mtime > 60:
                    p.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() - t0 > timeout:
                raise BadState('数据目录正被另一个 HEX 进程占用，稍后重试')
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            p.unlink()


def config() -> dict:
    data = read_json(home() / 'config.json', {})
    return data if isinstance(data, dict) else {}


def limit(key: str, default: int) -> int:
    v = (config().get('limits') or {}).get(key)
    return v if isinstance(v, int) and v > 0 else default


# ---------------------------------------------------------------- 被拒请求的旁路记录（只用于“重发同一轮”时核对）
# 会话状态在被拒时一个字都不写；这里另记一份，最多保留最近 20 条，重发成功后标记为已处理。
def _rejection_path(sid: str) -> Path:
    session_path(sid)  # 校验编号
    return home() / 'rejected' / f'{sid}.json'


def log_rejection(sid: str, entry: dict) -> None:
    p = _rejection_path(sid)
    rows = read_json(p, [])
    rows = rows if isinstance(rows, list) else []
    import uuid
    rows.append({**entry, 'id': uuid.uuid4().hex[:8], 'resolved': None})
    write_json(p, rows[-20:])


def pending_rejection(sid: str, user_sha: str, seq: int) -> dict | None:
    rows = read_json(_rejection_path(sid), [])
    for r in reversed(rows if isinstance(rows, list) else []):
        if isinstance(r, dict) and r.get('user_sha') == user_sha and r.get('seq') == seq and not r.get('resolved'):
            if not isinstance(r.get('brief_ok'), list) or not isinstance(r.get('had'), list) or not isinstance(r.get('id'), str):
                return None
            return r
    return None


def resolve_rejection(sid: str, rid: str) -> None:
    p = _rejection_path(sid)
    rows = read_json(p, [])
    if not isinstance(rows, list):
        return
    for r in rows:
        if isinstance(r, dict) and r.get('id') == rid and not r.get('resolved'):
            r['resolved'] = now()
    write_json(p, rows)


def backup(dest: str) -> dict:
    """把整个 HEX 数据目录复制到一个新目录。a8（复测发现）：对源目录**只读**——不取锁、不建目录、不写任何文件（a7 会在源目录里临时写 .lock）。
    为了在不加锁的情况下保证拷贝一致：先给源目录做一份 sha256 清单，复制，再重算一次；两次不一样（复制时有别的进程在写）就报错，
    让调用方稍后重试（已复制的新目录保留，不删除）。目标必须不存在：不覆盖、不合并。"""
    import hashlib
    import shutil
    src = home()
    if not src.is_dir():
        raise BadState(f'数据目录不存在：{src}')
    d = Path(dest).expanduser().resolve()
    if d.exists():
        raise BadState(f'备份目标已存在：{d}（为了不覆盖任何东西，请给一个新路径）')
    if d == src.resolve() or src.resolve() in d.parents:
        raise BadState('备份目标不能在数据目录里面')

    def manifest(root: Path) -> dict:
        return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob('*')) if p.is_file() and p.name != '.lock'}
    before = manifest(src)
    shutil.copytree(src, d, ignore=shutil.ignore_patterns('.lock'))
    after = manifest(src)
    copied = manifest(d)
    if before != after or copied != before:
        raise BadState(f'复制期间源目录有变化（可能有别的进程在写），这份备份不一致：{d}（已保留，未删除）。请稍后换个新路径重试')
    return {'source': str(src), 'backup': str(d), 'files': len(copied), 'sha256': copied, 'source_written': False}
