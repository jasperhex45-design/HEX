"""命令行：start / turn / status / taste / migrate / guide。输出一律是一行 JSON（UTF-8）。"""
from __future__ import annotations

import argparse
import json
import re
import os
import sys
from pathlib import Path

from . import __version__, discovery, dissect, engine, export_prompt, harness, installer, lessons, store, styles, taste

GUIDE = Path(__file__).resolve().parent / 'SKILL.md'
AESTHETICS = Path(__file__).resolve().parent / 'knowledge' / 'aesthetics.md'


SHORT = Path(__file__).resolve().parent / 'GUIDE.md'


def guide_text(full: bool = False) -> str:
    """a9-dev6：宿主通过 MCP 读不到包里的文件路径，所以说明后面直接附上审美与设计方法（含看图清单）。"""
    if harness.on() and not full:   # a9-dev9：工单模式下宿主只需要一份短说明；完整版要了再给
        return SHORT.read_text(encoding='utf-8')
    return GUIDE.read_text(encoding='utf-8') + '\n\n---\n\n' + AESTHETICS.read_text(encoding='utf-8')


def _emit(obj: dict) -> None:
    _emit_text(json.dumps(obj, ensure_ascii=False, indent=1))


def _emit_text(text: str) -> None:
    buf = getattr(sys.stdout, 'buffer', None)
    (buf.write((text + '\n').encode('utf-8')) if buf else sys.stdout.write(text + '\n'))
    sys.stdout.flush()


def _record(argv, payload, out) -> None:
    """HEX_TRANSCRIPT=文件 时，把每次调用的输入和输出原样追加进去（用于留存真实使用记录）。"""
    p = os.environ.get('HEX_TRANSCRIPT')
    if p:
        with open(p, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'at': store.now(), 'argv': argv, 'input': payload, 'output': out}, ensure_ascii=False) + '\n')


def _payload(args) -> dict:
    if args.json is not None:
        raw = args.json
    elif args.file:
        raw = Path(args.file).read_text(encoding='utf-8-sig')
    else:  # 不依赖控制台编码（Windows 的 GBK 控制台也按 UTF-8 读）
        buf = getattr(sys.stdin, 'buffer', None)
        raw = buf.read().decode('utf-8-sig') if buf else sys.stdin.read()
    return json.loads(raw)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog='hexagent', description='HEX：模糊需求 → 用户确认的提示词')
    sub = ap.add_subparsers(dest='cmd', required=True)
    cp = sub.add_parser('compile', help='按模型卡编译提示词')
    cp.add_argument('--model', required=True)
    cp.add_argument('--subject', default='')
    cp.add_argument('--decisions', default='[]')
    cp.add_argument('--text', action='extend', nargs='+', default=[])
    cp.add_argument('--ratio', default='')
    cp.add_argument('--avoid', action='extend', nargs='+', default=[])
    ix = sub.add_parser('index-library', help='建立本地图库视觉索引')
    ix.add_argument('--library-dir', default='')
    a = sub.add_parser('start', help='用用户的第一句原话开一个会话')
    a.add_argument('--brief', required=True)
    a.add_argument('--caps', default='', help='宿主真实具备的能力：search,open,see,generate（逗号分隔，没有就留空）')
    a.add_argument('--host', default='')
    a.add_argument('--ask-tool', default=None, help='宿主提问工具名或 JSON（如 AskUserQuestion 或 {"name":"AskUserQuestion","max_questions":4}）')
    a.add_argument('--handoff-from', default=None, help='原会话编号[:draft_id 或草稿 hash]（只记出处，不继承确认；draft_id 形如 d2-xxxxxxxxxxxx）')
    t = sub.add_parser('turn', help='一轮：用户原话 + 宿主的判断（JSON）')
    t.add_argument('--json')
    t.add_argument('--file')
    t.add_argument('--session')
    st = sub.add_parser('status', help='当前会话状态与下一步建议')
    st.add_argument('--session')
    hf = sub.add_parser('handoff', help='只读：把会话整理成新会话的出处包（不带确认/工单）')
    hf.add_argument('--session')
    bk = sub.add_parser('backup', help='把整个数据目录复制到一个新的、之前不存在的目录（不覆盖、不删除）')
    bk.add_argument('dest', help='新目录路径（必须不存在）')
    tk = sub.add_parser('taste', help='查看/撤回/删除/修改口味库')
    tk.add_argument('action', choices=('list', 'forget', 'purge', 'edit', 'restore'))
    tk.add_argument('id', nargs='?')
    tk.add_argument('--text', default=None)
    tk.add_argument('--tags', default=None, help='逗号分隔；空字符串 = 通用')
    tk.add_argument('--all', action='store_true')
    sy = sub.add_parser('style', help='查看/撤回/删除风格库里的风格卡')
    sy.add_argument('action', choices=('list', 'show', 'forget', 'purge'))
    sy.add_argument('id', nargs='?')
    sy.add_argument('--all', action='store_true')
    mg = sub.add_parser('migrate', help='检查旧版本（a3 及更早）留下的“选方向自动写入”的口味；默认只读')
    mg.add_argument('--apply', action='store_true', help='把这些条目在文件里标成 inferred（先备份 taste.json）')
    mg.add_argument('--session', default=None, help='只读：列出这个会话里旧版本留下、没有类别记录的硬要求（不改任何文件）')
    gd = sub.add_parser('guide', help='给宿主看的使用说明')
    gd.add_argument('--full', action='store_true', help='完整版（SKILL.md + 审美方法）')
    ls = sub.add_parser('lessons', help='查看/删除经验库（HEX 自己攒的做法经验）')
    ls.add_argument('action', choices=('list', 'forget', 'clear'))
    ls.add_argument('id', nargs='?')
    ae = sub.add_parser('aesthetic', help='查看/替换可自定义审美包或扫描本地参考库')
    ae.add_argument('action', choices=('show', 'set', 'reset', 'scan', 'audit-library', 'board'))
    ae.add_argument('--json', default=None, help='审美包 JSON（用于 set）')
    ae.add_argument('--file', default=None, help='审美包 JSON 文件路径（用于 set）')
    ae.add_argument('--replace', action='store_true', help='整包替换而非合并')
    ae.add_argument('--category', default='', help='scan 时限定品类（poster/film/graphic_art/product）')
    ae.add_argument('--query', default='', help='scan 关键词')
    ep = sub.add_parser('export-prompt', help='导出适用于豆包等聊天端的极简 HEX 系统提示词')
    ep.add_argument('--host', default='doubao', help='目标端标识（默认 doubao）')
    ep.add_argument('--category', default='', help='可选限定品类（poster/film/graphic_art/product）')
    ep.add_argument('--out', default='', help='可选输出文件路径')
    ds = sub.add_parser('discover', help='主动发现灵感池、盲区自检与隐式假设提炼')
    ds.add_argument('action', choices=('inbox', 'blindspots', 'suggest', 'add', 'promote', 'dismiss', 'synthesize'))
    ds.add_argument('id', nargs='?')
    ds.add_argument('--json', default=None, help='灵感卡 JSON（用于 add）')
    ds.add_argument('--file', default=None, help='灵感卡 JSON 文件路径（用于 add）')
    ds.add_argument('--category', default='', help='限定品类（poster/film/graphic_art/product/automotive）')
    ds.add_argument('--query', default='', help='任务描述或检索词（用于 suggest）')
    ds.add_argument('--note', default='', help='备注或理由（用于 promote/dismiss）')
    ds.add_argument('--all', action='store_true', help='包含已归档/丢弃条目')
    ins = sub.add_parser('install', help='安装或卸载各端的 HEX 接入配置')
    ins.add_argument('target', nargs='?', default='all', help='all 或逗号分隔的目标端名称')
    ins.add_argument('--dry-run', action='store_true', help='只显示计划，不写文件')
    ins.add_argument('--uninstall', action='store_true', help='仅卸载 HEX 接入配置，保留数据')
    ins.add_argument('--hex-home', default='', help='HEX 数据目录')
    ins.add_argument('--command', default='', help='MCP 启动命令')
    doc = sub.add_parser('doctor', help='只读检查 HEX 环境、记忆与各端安装状态')
    doc.add_argument('--hex-home', default='', help='HEX 数据目录')
    ev = sub.add_parser('evolve', help='只读诊断会话轨迹、拒收热点和记忆库')
    ev.add_argument('--hex-home', default='', help='HEX 数据目录')
    ev.add_argument('--recent', type=int, default=50, help='最近会话文件数（默认 50）')
    ev.add_argument('--markdown', action='store_true', help='输出中文 Markdown 简报')
    sub.add_parser('mcp', help='以 MCP stdio 服务运行（给支持 MCP 的宿主接入）')
    ap.add_argument('--version', action='version', version=f'hexagent {__version__}')
    args = ap.parse_args(argv)
    if args.cmd == 'mcp':
        from . import mcp_server
        return mcp_server.main()
    payload, out = None, None
    try:
        if args.cmd == 'compile':
            from .compiler import compile_prompt
            try:
                out = compile_prompt(args.model, subject=args.subject, decisions=json.loads(args.decisions),
                                     text_overlay=args.text, ratio=args.ratio, avoid=args.avoid)
            except ValueError as exc:
                raise engine.Reject([str(exc)]) from exc
        elif args.cmd == 'index-library':
            from .library_index import build_index
            out = build_index(args.library_dir)
        elif args.cmd == 'evolve':
            from . import evolve
            out = evolve.analyze(hex_home=args.hex_home, recent=args.recent)
            if args.markdown:
                _emit_text(evolve.render_markdown(out))
                return 0
        elif args.cmd == 'install':
            out = installer.install(args.target, hex_home=args.hex_home, command=args.command,
                                    dry_run=args.dry_run, uninstall=args.uninstall)
        elif args.cmd == 'doctor':
            out = installer.doctor(hex_home=args.hex_home)
        elif args.cmd == 'start':
            payload = {'brief': args.brief, 'caps': args.caps}
            hfrom = None
            if args.handoff_from:
                sid_, _, h_ = args.handoff_from.partition(':')
                key = 'draft_id' if re.fullmatch(r'd\d+-[0-9a-f]{12}', h_ or '') else 'draft_hash'   # a8：draft_id 和 16 位 hash 格式不会混淆
                hfrom = {'session': sid_, **({key: h_} if h_ else {})}
            ask_tool = None
            if args.ask_tool:
                raw_at = args.ask_tool.strip()
                if raw_at.startswith('{'):
                    try:
                        ask_tool = json.loads(raw_at)
                    except ValueError as e:
                        raise engine.Reject([f'--ask-tool 不是合法 JSON：{e}'])
                else:
                    ask_tool = raw_at
            out = engine.start(args.brief, [c for c in args.caps.split(',') if c], args.host, hfrom, ask_tool)
        elif args.cmd == 'turn':
            try:
                payload = _payload(args)
            except (ValueError, OSError) as e:
                raise engine.Reject([f'输入不是合法 JSON：{e}'])
            out = engine.turn(payload, args.session)
        elif args.cmd == 'status':
            out = engine.status(args.session)
        elif args.cmd == 'handoff':
            out = engine.handoff(args.session)
        elif args.cmd == 'backup':
            try:
                out = {'ok': True, **store.backup(args.dest)}
            except store.BadState as e:
                raise engine.Reject([str(e)])
        elif args.cmd == 'taste':
            if args.action == 'list':
                out = {'ok': True, 'entries': taste.listing(args.all)}
            elif not args.id:
                raise engine.Reject([f'taste {args.action} 需要条目 id'])
            elif args.action == 'forget':
                out = taste.forget(args.id, args.text or '')
            elif args.action == 'purge':
                out = taste.purge(args.id)
            elif args.action == 'restore':
                out = taste.restore(args.id)
            else:
                out = taste.edit(args.id, args.text, None if args.tags is None else [t for t in args.tags.split(',')])
        elif args.cmd == 'style':
            if args.action == 'list':
                out = {'ok': True, 'cards': styles.listing(args.all)}
            elif not args.id:
                raise engine.Reject([f'style {args.action} 需要风格卡 id'])
            elif args.action == 'show':
                c = styles.find(styles.load(), args.id)
                out = {'ok': True, 'card': c} if c else {'ok': False, 'errors': [f'没有风格卡 {args.id}']}
            else:
                out = styles.forget(args.id, '用户在本机撤回') if args.action == 'forget' else styles.purge(args.id)
        elif args.cmd == 'migrate' and args.session is not None:
            if args.apply:
                raise engine.Reject(['migrate --session 只读；会话里的更正要经用户确认、通过 hex_turn 的 brief.classify 完成'])
            out = {'version': __version__, **engine.legacy_session_report(args.session)}
        elif args.cmd == 'migrate':
            out = {'ok': True, 'version': __version__, **taste.migration_report()}
            if args.apply:
                out['applied'] = taste.migrate_apply()
        elif args.cmd == 'guide':
            out = {'ok': True, 'guide': guide_text(args.full)}
        elif args.cmd == 'lessons':
            if args.action == 'list':
                out = lessons.listing()
            elif args.action == 'clear':
                out = lessons.clear()
            elif not args.id:
                raise engine.Reject(['lessons forget 需要经验 id'])
            else:
                out = lessons.forget(args.id)
        elif args.cmd == 'aesthetic':
            if args.action == 'show':
                out = {'ok': True, **dissect.load_aesthetic()}
            elif args.action == 'reset':
                out = dissect.reset_user_aesthetic()
            elif args.action == 'scan':
                out = {'ok': True, 'items': dissect.scan_library(args.category, args.query)}
            elif args.action == 'audit-library':
                out = dissect.audit_library()
            elif args.action == 'board':
                if args.category in ('', 'all') and not args.query:
                    cats = list((dissect.load_aesthetic().get('categories') or {}).keys())
                    out = {'ok': True, 'boards': {c: dissect.library_board(c) for c in cats}}
                else:
                    out = dissect.library_board(args.category, args.query)
            else:
                try:
                    patch = _payload(args)
                except (ValueError, OSError) as e:
                    raise engine.Reject([f'审美包 JSON 不合法：{e}'])
                out = dissect.save_user_aesthetic(patch, args.replace)
        elif args.cmd == 'export-prompt':
            if args.out:
                out = export_prompt.export_to_file(args.out, host=args.host, category=args.category)
            else:
                txt = export_prompt.render_chat_prompt(host=args.host, category=args.category)
                out = {'ok': True, 'host': args.host, 'category': args.category or 'all', 'chars': len(txt), 'prompt': txt}
        elif args.cmd == 'discover':
            if args.action == 'inbox':
                out = discovery.inbox(args.all)
            elif args.action == 'blindspots':
                out = discovery.audit_blindspots()
            elif args.action == 'suggest':
                out = {'ok': True, **discovery.exploration_brief(args.query, args.category, args.query)}
            elif args.action == 'synthesize':
                out = discovery.synthesize_hypotheses()
            elif args.action == 'add':
                try:
                    item = _payload(args)
                except (ValueError, OSError) as e:
                    raise engine.Reject([f'灵感卡 JSON 不合法：{e}'])
                out = discovery.add_card(item)
            elif not args.id:
                raise engine.Reject([f'discover {args.action} 需要条目 id'])
            elif args.action == 'promote':
                out = discovery.promote(args.id, args.note)
            else:
                out = discovery.dismiss(args.id, args.note)
    except engine.Reject as e:
        out = engine.reject_body(e)
    except (taste.Corrupt, styles.Corrupt, store.BadState) as e:
        out = {'ok': False, 'errors': [str(e)]}
    except Exception as e:  # noqa: BLE001 —— 兜底：结构化报错，不丢栈信息给用户
        out = {'ok': False, 'errors': [f'HEX 内部错误（{type(e).__name__}）：{e}'], 'internal': True}
    if out.get('ok') is False and 'error' in out and 'errors' not in out:
        out['errors'] = [out.pop('error')]
    out.setdefault('version', __version__)   # a8：每个输出（包括被拒的）都带版本，重放时用来判断记录是哪个版本产生的
    if args.cmd != 'evolve':  # transcript 也可能位于被诊断的数据目录
        _record(argv, payload, out)
    _emit(out)
    return 0 if out.get('ok') else 1
