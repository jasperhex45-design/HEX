"""对照评测：把两个版本出的图做成盲评页，再汇总打分。

用法：
  python tools/eval_sheet.py build <runs 目录> <输出目录>
      runs 目录结构：<runs>/<案例 id>/<版本名>/*.png|jpg|webp（每个版本一张或几张，取第一张）
      输出：<输出目录>/sheet.html（盲评页，图片随机标成 A/B）和 <输出目录>/key.json（A/B 对应哪个版本，评完再看）
  python tools/eval_sheet.py summarize <key.json> <results.json>
      results.json 是盲评页“导出结果”按钮下载的文件；输出每个版本赢了几个案例、硬要求通过几条。

HEX 不看图：这个工具只排版和计数，判断都是评分人做的。
"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = ('.png', '.jpg', '.jpeg', '.webp')


def _cases() -> dict:
    return {c['id']: c for c in json.loads((ROOT / 'eval' / 'cases.json').read_text(encoding='utf-8'))['cases']}


def _data_uri(p: Path) -> str:
    mt = mimetypes.guess_type(p.name)[0] or 'image/png'
    return f"data:{mt};base64,{base64.b64encode(p.read_bytes()).decode()}"


def build(runs: Path, out: Path, seed: int | None = None) -> dict:
    cases, rng = _cases(), random.Random(seed)
    key, blocks = {}, []
    for cdir in sorted(p for p in runs.iterdir() if p.is_dir()):
        case = cases.get(cdir.name)
        vers = sorted(p for p in cdir.iterdir() if p.is_dir())
        imgs = {v.name: next((f for f in sorted(v.iterdir()) if f.suffix.lower() in IMG), None) for v in vers}
        imgs = {k: v for k, v in imgs.items() if v}
        if not case or len(imgs) != 2:
            print(f'跳过 {cdir.name}：需要 cases.json 里有这个案例，并且正好两个版本各有一张图', file=sys.stderr)
            continue
        names = list(imgs)
        rng.shuffle(names)
        key[cdir.name] = {'A': names[0], 'B': names[1]}
        hard = ''.join(f'<label><input type="checkbox" data-case="{cdir.name}" data-side="{s}" data-hard="{i}"> {html.escape(h)}</label>'
                       for s in 'AB' for i, h in enumerate(case['hard']))
        blocks.append(f'''<section data-case="{cdir.name}">
<h2>{html.escape(case['title'])}</h2><p class="brief">{html.escape(case['first'])}</p>
<div class="pair">{''.join(f'<figure><img src="{_data_uri(imgs[n])}" alt="{s}"><figcaption>{s}</figcaption></figure>' for s, n in zip('AB', names))}</div>
<fieldset><legend>哪张更好</legend>{''.join(f'<label><input type="radio" name="{cdir.name}" value="{v}"> {t}</label>' for v, t in (('A', 'A'), ('B', 'B'), ('same', '差不多')))}</fieldset>
<fieldset class="hard"><legend>硬要求（做到的打勾，A 在前 B 在后）</legend>{hard}</fieldset>
<textarea data-case="{cdir.name}" placeholder="为什么"></textarea></section>''')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'key.json').write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding='utf-8')
    (out / 'sheet.html').write_text(PAGE.replace('{{BLOCKS}}', '\n'.join(blocks)), encoding='utf-8')
    return key


def summarize(key: dict, res: dict) -> dict:
    tally = {}
    for cid, sides in key.items():
        r = res.get(cid) or {}
        for s, ver in sides.items():
            t = tally.setdefault(ver, {'wins': 0, 'ties': 0, 'hard_passed': 0, 'cases': 0})
            t['cases'] += 1
            t['hard_passed'] += len((r.get('hard') or {}).get(s, []))
            if r.get('pick') == s:
                t['wins'] += 1
            elif r.get('pick') == 'same':
                t['ties'] += 1
    return tally


PAGE = '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HEX 对照盲评</title><style>
:root{--bg:#f6f4ef;--fg:#1f201d;--mute:#6b6a63;--line:#d6d1c6}
@media (prefers-color-scheme:dark){:root{--bg:#191a18;--fg:#ecebe6;--mute:#a3a29b;--line:#3a3b37}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 "Microsoft YaHei","PingFang SC",sans-serif}
main{max-width:1100px;margin:auto;padding:24px 16px 80px}section{border-top:1px solid var(--line);padding:28px 0}
.brief{color:var(--mute)}.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}figure{margin:0}img{width:100%;display:block}
figcaption{font-weight:700;padding:6px 0}fieldset{border:0;padding:0;margin:12px 0}legend{font-weight:700;padding:0}
label{display:block}textarea{width:100%;min-height:60px;background:transparent;color:inherit;border:1px solid var(--line)}
button{font:inherit;padding:10px 18px;margin-top:20px}@media(max-width:640px){.pair{grid-template-columns:1fr}}
</style></head><body><main><h1>HEX 对照盲评</h1>
<p class="brief">每个案例两张图随机标成 A、B。先凭第一眼选哪张更好，再逐条勾硬要求。全部评完点导出。</p>
{{BLOCKS}}
<button id="export">导出结果</button></main><script>
document.getElementById('export').onclick=function(){var r={};
document.querySelectorAll('section[data-case]').forEach(function(s){var c=s.dataset.case,p=s.querySelector('input[type=radio]:checked');
r[c]={pick:p?p.value:null,hard:{A:[],B:[]},why:s.querySelector('textarea').value};
s.querySelectorAll('input[type=checkbox]:checked').forEach(function(b){r[c].hard[b.dataset.side].push(+b.dataset.hard)})});
var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,1)],{type:'application/json'}));
a.download='results.json';a.click()};
</script></body></html>'''


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == 'build':
        key = build(Path(argv[1]), Path(argv[2]))
        print(f'已生成 {len(key)} 个案例：{Path(argv[2]) / "sheet.html"}（评完前不要打开 key.json）')
        return 0
    if len(argv) == 3 and argv[0] == 'summarize':
        key = json.loads(Path(argv[1]).read_text(encoding='utf-8'))
        res = json.loads(Path(argv[2]).read_text(encoding='utf-8'))
        print(json.dumps(summarize(key, res), ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
