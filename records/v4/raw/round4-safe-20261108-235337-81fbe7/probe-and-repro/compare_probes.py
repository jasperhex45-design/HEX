import json, re
def norm(x):
    s=json.dumps(x,ensure_ascii=False,sort_keys=True)
    s=re.sub(r'hx-\d{8}-\d{6}-[0-9a-f]{4}','hx-*',s); s=re.sub(r'\d{4}-\d\d-\d\dT[\d:]+\+00:00','<t>',s)
    s=s.replace('1.0.0a3','1.0.0aX').replace('1.0.0a4','1.0.0aX')
    s=re.sub(r'"note": "本轮没有写入[^"]*"','"note": <note>',s)
    s=re.sub(r', "retry": \{[^{}]*\}','',s)
    return s
print('# 第三轮独立复测探针：a3 vs a4 逐项对比（Claude 在沙盒里重跑 a3 轮的探针脚本，SIMULATED，不是真实宿主）\n')
print('归一化：会话编号、时间戳、版本号、拒收说明 note 文案、a4 新增的 retry 字段不计入差异。\n')
tot=crash=0
for name in ('probe','model','extra'):
    a=json.load(open(f'/home/claude/probe-a3/logs/{name}-summary-a3.json')); b=json.load(open(f'/home/claude/probe-a4/logs/{name}-summary-a4.json'))
    da={r['case']:r for r in a}; db={r['case']:r for r in b}
    diffs=[c for c in da if c in db and norm(da[c].get('actual'))!=norm(db[c].get('actual'))]
    cr=sum('CRASH' in json.dumps(r) for r in b)
    tot+=len(db); crash+=cr
    print(f'## {name}：{len(db)} 个场景，a4 崩溃 {cr} 次，与 a3 结果不同 {len(diffs)} 个；只在一边的：{sorted(set(da)^set(db))}\n')
    for c in diffs:
        print(f'### {c}\n- 期望：{db[c].get("expected")}\n- a3：`{norm(da[c].get("actual"))[:700]}`\n- a4：`{norm(db[c].get("actual"))[:700]}`\n')
print(f'\n合计 {tot} 个场景，a4 服务崩溃 {crash} 次。')
