from pathlib import Path
prefix=Path('/home/claude/probe-a4/harness/probe-a4.py').read_text().split('# Actual transport')[0]
prefix=prefix.replace("W/'states-a4'","W/'states-v2-a4'")
exec(prefix.replace("LOG=W/'logs/probes-a4.jsonl'", "LOG=W/'logs/extra-probes-a4.jsonl'"))
# Three independently scripted host flows. References are deliberately synthetic host-knowledge fixtures, NOT live search.
for name,brief,reply,ask,subject,prompt in [
 ('cinematic','帮我做一个电影感的图','科幻，巨型建筑，横版，通用提示词','更接近冷雨科幻还是干燥荒原？','巨型建筑','无人科幻城市，巨型建筑挤满画面两侧，广告屏冷白侧光照亮雨水，蓝灰主色少量红色强调，低机位仰拍，远处雾气形成纵深。'),
 ('poster','帮我做咖啡店海报','温暖手绘，小木屋，竖版，通用提示词','画面主角要咖啡杯还是店面？','小木屋','咖啡店小木屋海报，左侧清晨柔光照过木墙，奶白暖棕配浅绿色，屋子占画面下半部，上方三分之一浅天空留白，手绘水彩纸纹理。'),
 ('car','我要做汽车KV','纯电SUV，发布会，横版，通用提示词','发布会重点是速度还是安静的科技？','纯电SUV','纯电SUV发布会主视觉，白色盐湖清晨，车身由左侧长条柔光勾出轮廓，银灰车身与淡蓝天空，低机位三分之四前侧视角，车占右半画面，左侧留白。')]:
 c=fresh('flow-'+name,brief)
 c.turn({'brief':{'set':[],'unclear':['画面方向']},'ask':[{'aspect':'画面方向','q':ask}]})
 dirs=[{'name':'明亮方案','picture':subject+'在开阔的画面里','light':'左侧窗户柔光','color':'奶白暖棕配浅绿','composition':'主体偏右，左侧留白','fits':brief}, {'name':'暗色方案','picture':subject+'在封闭的暗场景里','light':'顶部窄条硬光勾边','color':'深蓝黑与红色','composition':'正面居中近景','fits':brief}]
 c.turn({'user':reply,'brief':{'set':[{'aspect':'主体','value':subject,'source':'user','quote':subject}],'unclear':[]},'refs':[{'src':'人工测试视觉对照样例','found_by':'host_knowledge','seen':'none','why':'给这个方案提供光色对照','takeaways':['左侧柔光划分主体与背景']}],'directions':dirs})
 # cinematic reply lacks giant architecture literal subject: this is intentional checked below
 dd=d();dd['prompt']=prompt
 # a3 契约变更：决定必须落进这份提示词——原夹具沿用了猫咪草稿的三条决定，与这三份提示词对不上，这里换成与各自提示词一致的三条
 L,C,P={'cinematic':('广告屏冷白侧光照亮雨水','蓝灰主色少量红色强调','低机位仰拍'),'poster':('左侧清晨柔光照过木墙','奶白暖棕配浅绿色','屋子占画面下半部'),'car':('左侧长条柔光勾出轮廓','银灰车身与淡蓝天空','低机位三分之四前侧视角')}[name]
 dd['decisions']=[{'aspect':'光','what':L,'source':'hex','why':'测试夹具：光的决定'},{'aspect':'色调','what':C,'source':'hex','why':'测试夹具：色的决定'},{'aspect':'构图','what':P,'source':'hex','why':'测试夹具：构图决定'}]
 pick=c.turn({'user':'第一个，但请按我的主题调整','pick':{'direction':1,'quote':'第一个'},'draft':dd})
 r=c.turn({'user':'确认'});result('flow-'+name,'scripted tailored clarification/directions/draft/confirmation',{'draft_ok':pick.get('ok'),'delivery':bool(r.get('delivery')),'errors':pick.get('errors')});c.close()
# Generation tickets only: no adapter, no network, no real generation, NO_GEN remains set.
BASE['HEX_ALLOW_GEN']='1'
c=fresh('ticket-same-confirm','猫咪图片',caps=['generate']);c.turn({'draft':d()});r=c.turn({'user':'确认，出2张'});result('ticket-same-confirm','require separate subsequent generation request per host rules',{'generation':r.get('generation'),'confirmed':bool(c.state()['confirmed']),'HEX_NO_GEN':c.env['HEX_NO_GEN']});c.close();BASE.pop('HEX_ALLOW_GEN')
# Genuine withdrawal and conflict update with explicit user words
c=fresh('withdrawal-positive','我一直喜欢蓝色');tid=learn_ok(c,{'kind':'prefer','text':'蓝色背景','quote':'一直喜欢蓝色'});r=c.turn({'user':'删除蓝色背景那条口味','forget':[{'taste':tid,'quote':'删除蓝色背景那条口味'}]});c.start('猫咪图片');st=c.tool('hex_status',{});result('withdrawal-positive','withdrawn entry not resurfaced',{'forgotten':r.get('forgotten'),'taste':st.get('taste')});c.close()
# Malformed args for all tools + transport recovery; guide schema is unconstrained to extras but arguments must object.
for tool,args in [('hex_status',{'session':[]}),('hex_taste',{'action':'list','all':[]}),('hex_guide',[]),('hex_start',{'brief':[]}),('hex_turn',{'payload':{'directions':17}})]:
 c=fresh('extra-malformed-'+tool);r=c.tool(tool,args);result(c.name,'structured error or schema rejection, not crash',r);c.close()
c=fresh('parse-recovery');c.p.stdin.write('{broken\n');c.p.stdin.flush();r=json.loads(c.p.stdout.readline());log({'case':'parse-recovery','request_raw':'{broken','response':r});r2=c.rpc('ping');result('parse-recovery','parse error then server remains healthy',{'parse_error':r.get('error'),'ping':r2});c.close()
(W/'logs/extra-summary-a4.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
