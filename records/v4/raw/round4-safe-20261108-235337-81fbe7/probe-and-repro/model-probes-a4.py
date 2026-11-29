from pathlib import Path
prefix=Path('/home/claude/probe-a4/harness/probe-a4.py').read_text().split('# Actual transport')[0]
prefix=prefix.replace("LOG=W/'logs/probes-a4.jsonl'", "LOG=W/'logs/model-probes-a4.jsonl'").replace("W/'states-a4'","W/'states-model-a4'")
exec(prefix)
EN_AT=['soft window light from the left','warm brown and cream palette','cat in the lower right with empty space on the left']
def en(dd):
 # a3 契约变更：英文提示词里，每条中文决定要用 at 指出它在最终提示词里的原文片段
 for x,a in zip(dd['decisions'],EN_AT):x['at']=a
 return dd
for i,brief in enumerate(['不要用 Midjourney，我用即梦，画一只猫','之前用 Midjourney，现在换成即梦，画一只猫','用即梦，不要用 Midjourney，画一只猫']):
 c=fresh('model-negation-'+str(i),brief);r=c.tool('hex_status',{});dd=d();dd['model']='seedream';r2=c.turn({'draft':dd});result(c.name,'bind currently selected 即梦, not rejected old model',{'understood':r.get('understood'),'draft_ok':r2.get('ok'),'errors':r2.get('errors')});c.close()
c=fresh('positive-avoid-dropped','用 Nano Banana，画猫咪，不要人物');dd=d();dd['model']='nano-banana';dd['prompt']='A cat sitting on a wooden table, soft window light from the left, warm brown and cream palette, cat in the lower right with empty space on the left.';dd['avoid']=['人物'];r=c.turn({'draft':en(dd)});result(c.name,'hard exclusion must survive rendered prompt',r);c.close()
c=fresh('flux-avoid-dropped','用 FLUX，画猫咪，不要人物');dd=d();dd['model']='flux';dd['prompt']='A cat sitting on a wooden table, soft window light from the left, warm brown and cream palette, cat in the lower right with empty space on the left.';dd['avoid']=['人物'];r=c.turn({'draft':en(dd)});result(c.name,'hard exclusion must survive final prompt as positive equivalent',r);c.close()
(W/'logs/model-summary-a4.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
