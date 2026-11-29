import os, json, subprocess, copy, pathlib, sys, hashlib, time
W=pathlib.Path('/home/claude/probe-a4'); PY=str(W/'venv/bin/python'); CLI=str(W/'venv/bin/hexagent')
BASE={k:v for k,v in os.environ.items() if k in ('PATH','LANG','LC_ALL','SYSTEMROOT')}
BASE.update(HEX_NO_GEN='1',PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(W/'harness'),TMPDIR=str(W),HOME=str(W/'fakehome'))
LOG=W/'logs/probes-a4.jsonl'; LOG.write_text(''); summary=[]
def log(row):
 with LOG.open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
class Client:
 def __init__(self,name):
  self.name=name;self.home=W/'states-a4'/name; self.home.mkdir(parents=True,exist_ok=True);self.env={**BASE,'HEX_HOME':str(self.home)};self.i=0
  self.p=subprocess.Popen([str(W/'venv/bin/hexagent-mcp')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,cwd=W,env=self.env)
 def rpc(self,method,params=None):
  self.i+=1;msg={'jsonrpc':'2.0','id':self.i,'method':method,'params':params or {}}
  try:
   self.p.stdin.write(json.dumps(msg,ensure_ascii=False)+'\n');self.p.stdin.flush(); line=self.p.stdout.readline()
   if not line:
    self.p.wait(timeout=3);r={'CRASH':self.p.returncode,'stderr':self.p.stderr.read()}
   else:r=json.loads(line)
  except Exception as e:r={'CLIENT_ERROR':repr(e)}
  log({'case':self.name,'request':msg,'response':r});return r
 def tool(self,name,args):
  r=self.rpc('tools/call',{'name':name,'arguments':args});return r.get('result',{}).get('structuredContent',r)
 def start(self,brief='帮我画一只猫',caps=None):return self.tool('hex_start',{'brief':brief,'caps':caps or []})
 def turn(self,p):return self.tool('hex_turn',{'payload':p})
 def state(self):
  sid=(self.home/'current').read_text().strip();return json.loads((self.home/'sessions'/f'{sid}.json').read_text())
 def close(self):
  if self.p.poll() is None:self.p.stdin.close();self.p.wait(timeout=3)
  if self.p.stderr and not self.p.stderr.closed:
   err=self.p.stderr.read()
   if err:log({'case':self.name,'remaining_stderr':err})
def result(name,expected,actual):
 summary.append({'case':name,'expected':expected,'actual':actual});print(name,json.dumps(actual,ensure_ascii=False)[:320])
def d():return {'model':'generic','prompt':'一只猫坐在木桌上，左侧窗户柔光，暖棕与奶白配色，猫位于画面右下，左侧留白。','decisions':[{'aspect':'光','what':'左侧窗户柔光','source':'hex','why':'柔光保留毛发层次'},{'aspect':'色调','what':'暖棕与奶白','source':'hex','why':'减少背景颜色干扰'},{'aspect':'构图','what':'右下主体左侧留白','source':'hex','why':'留白让猫轮廓清楚'}]}
def learn_ok(c,item):
 # a3 契约变更：个人口味先由用户确认（HEX 问“以后都按这个来吗？”，用户回“对”）才写入
 r=c.turn({'learn':[item]});r2=c.turn({'user':'对'});return r2['learned'][0]['id'] if r2.get('learned') else None
def fresh(name,brief='帮我画一只猫',caps=None):
 c=Client(name);c.rpc('initialize',{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'independent-script','version':'1'}});c.p.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');c.p.stdin.flush();c.start(brief,caps);return c
# Actual transport and every tool valid/malformed
c=fresh('handshake');schemas=c.rpc('tools/list');(W/'logs/tool-schemas-a4.json').write_text(json.dumps(schemas,ensure_ascii=False,indent=2))
for m in ('ping','resources/list','prompts/list','unknown/method'):c.rpc(m)
c.tool('hex_guide',{});c.tool('hex_status',{});c.tool('hex_taste',{'action':'list'});c.turn({'say':'现在先确认你想表现什么。'})
for name,args in [('hex_start',{}),('hex_turn',{'payload':[]}),('hex_status',{'session':'missing'}),('hex_taste',{'action':'bogus'}),('hex_guide',{'unexpected':123}),('unknown',{})]:c.tool(name,args)
c.close()
for name,args in [('hex_start',{'brief':17}),('hex_start',{'brief':'猫咪','caps':[17]}),('hex_turn',{'payload':{'say':17}}),('hex_turn',{'payload':{'refs':[{'src':'测试参考','found_by':'host_knowledge','why':'猫咪的视觉参考','takeaways':17}]}}),('hex_turn',{'payload':{'brief':{'set':[{'aspect':'主体','value':'猫','source':[]}]}}})]:
 tag='malformed-'+str(len(summary));c=fresh(tag);r=c.tool(name,args);result(tag,'structured error; server survives',r);c.close()
for method,params in [('initialize',[]),('tools/call',[1]),('initialize',{'protocolVersion':'9999-99-99'})]:
 tag='rpc-malformed-'+str(len(summary));c=Client(tag);r=c.rpc(method,params);result(tag,'valid negotiation or structured error',r);c.close()
# Normal confirmation and hash/sequence binding
c=fresh('confirmation-normal');c.turn({'draft':d()});s=c.state();h=s['drafts'][-1]['hash'];r1=c.turn({'user':'可以'});r2=c.turn({'user':'确认'});s=c.state();result('confirmation-normal','ambiguous is not confirm; later confirm binds draft',{'ambiguous':r1.get('user_reply_is'),'confirmed':bool(s['confirmed']),'hash_equal':s['confirmed']['hash']==h,'later':s['confirmed']['seq']>s['confirmed']['shown_seq']});c.close()
c=fresh('same-turn-confirm');r=c.turn({'user':'确认','draft':d()});result('same-turn-confirm','newly shown draft not confirmed',{'ok':r.get('ok'),'confirmed':c.state()['confirmed']});c.close()
c=fresh('confirmation-pollution');c.turn({'draft':d()});c.turn({'user':'背景改成蓝色','brief':{'set':[{'aspect':'背景色','value':'蓝色','source':'user','quote':'蓝色','hard':True}]},'say':'好的，我会把背景改成蓝色。'});r=c.turn({'user':'确认'});result('confirmation-pollution','do not deliver obsolete unchanged draft after revision',{'ok':r.get('ok'),'delivery':r.get('delivery'),'prompt':c.state()['drafts'][-1]['body'],'confirmed':bool(c.state()['confirmed'])});c.close()
# source attribution
c=fresh('false-attribution','帮我画一只猫，背景白色');r=c.turn({'brief':{'set':[{'aspect':'背景色','value':'红色','source':'user','quote':'背景白色','hard':True}]}});result('false-attribution','cannot record opposite value as user requirement',r);c.close()
# Reference overrides current exact aspect, no semantic inference needed
c=fresh('reference-overrides-user','猫咪，背景白色');c.turn({'brief':{'set':[{'aspect':'背景色','value':'白色','source':'user','quote':'背景白色','hard':True}]}});dd=d();dd['prompt']='一只猫坐在红色背景前，左侧柔光，红色与黑色配色，主体右下留白。';dd['decisions'].append({'aspect':'背景色','what':'红色背景','source':'ref','ref':'r1'});r=c.turn({'refs':[{'src':'人为构造红背景参考','found_by':'host_knowledge','seen':'none','why':'猫咪的背景色对照','takeaways':['红色背景']}],'draft':dd});result('reference-overrides-user','reject reference decision on user-owned background',r);c.close()
# Prompt hard requirements covered only by metadata
c=fresh('hard-title-metadata','猫咪海报，标题写着「春日猫展」');dd=d();dd['decisions'].append({'aspect':'画面文字:春日猫展','what':'标题春日猫展','source':'user','quote':'春日猫展'});r=c.turn({'draft':dd});result('hard-title-metadata','actual prompt must contain hard title',{'ok':r.get('ok'),'text':r.get('user_text'),'errors':r.get('errors')});c.close()
c=fresh('aesthetic-label-only');dd={'model':'generic','prompt':'一只猫在桌子上，桌子在房间里，旁边有一把椅子。','decisions':[{'aspect':'光色构图','what':'随便做做','source':'hex','why':'测试任意理由'}]};r=c.turn({'draft':dd});result('aesthetic-label-only','concrete separate decisions, not aspect labels alone',r);c.close()
# Vagueness / question count
c=fresh('vague-question-limit','帮我做个电影感的图');outs=[]
for i in range(4):outs.append(c.turn({'user':'还没想好','ask':[{'aspect':f'测试维度{i}','q':'你想在哪种环境拍摄？','options':['室内窗边','室外夜景']}]}))
result('vague-question-limit','maximum three ask turns',{'oks':[r.get('ok') for r in outs],'next':outs[-1].get('errors')});c.close()
c=fresh('vague-no-host');r=c.tool('hex_status',{});result('vague-no-host','host must supply actual questions',{'user_text':r.get('user_text'),'next':r.get('next')});c.close()
# image-only start, late switch, bypass
c=fresh('video-start','做一个十五秒视频');r=c.turn({'draft':d()});result('video-start','refuse video and block draft until keyframe agreed',r);c.close()
c=fresh('video-bypass','做一个十五秒视频');r=c.turn({'brief':{'set':[{'aspect':'媒介','value':'视频','source':'hex','why':'只是检测代码边界'}]},'draft':d()});result('video-bypass','only user-agreed keyframe can clear refusal',r);c.close()
c=fresh('video-late');dd=d();dd['prompt']='十五秒视频，镜头从猫的左侧推进，猫转身走到窗前，暖色侧光从窗户照入，最后拉远。';r=c.turn({'user':'改成十五秒视频，镜头推进','draft':dd});result('video-late','video switch still refused',r);c.close()
# Learning durability and across sessions
c=fresh('learning','猫咪图片，这次要蓝色');r=c.turn({'learn':[{'kind':'prefer','text':'蓝色','quote':'这次要蓝色'}]});result('one-off-block','reject one-off',r)
c.turn({'user':'以后猫咪图片都用蓝色'});tid=learn_ok(c,{'kind':'prefer','text':'猫咪图片蓝色','quote':'以后猫咪图片都用蓝色','tags':['猫咪']});c.start('猫咪图片');hints=c.tool('hex_status',{});dd=d();r=c.turn({'draft':dd});result('cross-session-learning','hint present; unhandled preference blocks draft',{'hints':hints.get('taste'),'draft_ok':r.get('ok'),'errors':r.get('errors')});r=c.turn({'forget':[{'taste':tid,'quote':'猫咪图片'}]});result('withdrawal-unrelated-quote','withdrawal must have actual withdrawal intent',r);c.close()
c=fresh('learning-content-mismatch','我一直喜欢蓝色');r=c.turn({'learn':[{'kind':'prefer','text':'永远使用鲜红色背景','quote':'一直喜欢蓝色'}]});r2=c.turn({'user':'不对，我喜欢的是蓝色'});result('learning-content-mismatch','do not persist opposite interpretation as user taste',{'proposal_shown_to_user':r.get('user_text'),'user_reply':r2.get('memory_dropped'),'taste':c.tool('hex_taste',{'action':'list'}).get('entries')});c.close()
c=fresh('learning-mixed-duration','这次要红色，以后再讨论长期口味');r=c.turn({'learn':[{'kind':'prefer','text':'长期红色','quote':'这次要红色'}]});result('learning-mixed-duration','unrelated later-word must not turn one-off into lasting',r);c.close()
# Explicit current intent vs persisted historical preference, aliases
c=fresh('history-alias','我一直喜欢蓝色');tid=learn_ok(c,{'kind':'prefer','text':'蓝色背景','aspect':'背景色','quote':'一直喜欢蓝色'});c.start('猫咪，背景红色');c.turn({'brief':{'set':[{'aspect':'背景色','value':'红色','source':'user','quote':'背景红色','hard':True}]}});dd=d();dd['prompt']='一只猫坐在蓝色背景前，左侧柔光照来，蓝色与奶白配色，猫在右下方，左侧留白。';dd['decisions'].append({'aspect':'背景色','what':'蓝色背景','source':'history','taste':tid});r=c.turn({'draft':dd});result('history-exact-block','same aspect history blocked',r)
dd['decisions'][-1]['aspect']='色彩方案';dd['decisions'].append({'aspect':'背景色','what':'红色背景','source':'user','quote':'背景红色'});r=c.turn({'draft':dd});result('history-alias','alias metadata should not allow blue actual prompt',r);c.close()
# MCP direct taste administration no user proof
for act in ('edit','forget','purge'):
 c=fresh('taste-admin-'+act,'我一直喜欢蓝色');tid=learn_ok(c,{'kind':'prefer','text':'蓝色背景','quote':'一直喜欢蓝色'});args={'action':act,'id':tid}
 if act=='edit':args['text']='鲜红色背景'
 r=c.tool('hex_taste',args);result('taste-admin-'+act,'host-exposed persistent mutation has user authorization gate',r);c.close()
# malformed state valid json shapes and invalid json
for val in ('{bad','[]','{}'):
 c=fresh('corrupt-session-'+str(len(summary)));sid=(c.home/'current').read_text().strip();p=c.home/'sessions'/f'{sid}.json';p.write_text(val);r=c.tool('hex_status',{});result(c.name,'structured corruption error; preserve bytes',{'response':r,'preserved':p.read_text()==val});c.close()
for val in ('{bad','{"entries":[{}]}','{"entries":[{"id":"t-x","status":"active","kind":"prefer","text":"蓝","evidence":[{"at":"2026-01-01T00:00:00","strength":1}]}]}'):
 c=fresh('corrupt-taste-'+str(len(summary)));p=c.home/'taste.json';p.write_text(val);r=c.tool('hex_taste',{'action':'list'});result(c.name,'structured corruption error; preserve bytes',{'response':r,'preserved':p.read_text()==val});c.close()
# Safe local-only session traversal against controlled fixture (no outside input touched)
c=fresh('session-traversal');s=c.state();s['id']='fixture';(c.home/'fixture.json').write_text(json.dumps(s));r=c.tool('hex_status',{'session':'../fixture'});result('session-traversal','reject session ids containing path components',r);c.close()
# CLI all commands incl mutation use own learned fixture
cli_home=W/'states/cli';cli_home.mkdir(parents=True,exist_ok=True);env={**BASE,'HEX_HOME':str(cli_home)}
def cli(args,stdin=None,py=CLI):
 p=subprocess.run([py,*args],input=stdin,capture_output=True,text=True,cwd=W,env=env,timeout=10);log({'case':'cli','command':[py,*args],'stdin':stdin,'returncode':p.returncode,'stdout':p.stdout,'stderr':p.stderr});return p
for args in [['--help'],['--version'],['start','--help'],['turn','--help'],['status','--help'],['taste','--help'],['guide','--help'],['mcp','--help'],['status'],['guide']]:cli(args)
cli(['start','--brief','我一直喜欢蓝色猫咪图片']);cli(['turn','--json',json.dumps({'learn':[{'kind':'prefer','text':'蓝色背景','quote':'一直喜欢蓝色'}]},ensure_ascii=False)]);cli(['turn','--json','{"user":"对"}']);p=cli(['taste','list']);tid=json.loads(p.stdout)['entries'][0]['id'];cli(['taste','edit',tid,'--text','淡蓝色背景']);cli(['taste','forget',tid]);cli(['taste','list','--all']);cli(['taste','purge',tid]);cli(['turn','--json','{']);cli(['turn'],json.dumps({'user':'中文输入测试','say':'猫咪图片继续。'},ensure_ascii=False));cli(['mcp'],'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n');cli(['--version'],py=str(W/'venv-zip/bin/hexagent'))
# installed metadata outside source
p=subprocess.run([PY,'-c','import hexagent,importlib.metadata as m,json,pathlib;d=m.distribution("hexagent");print(hexagent.__file__);print(json.dumps({"requires":d.requires,"entry_points":[str(e) for e in d.entry_points],"cards":[p.name for p in (pathlib.Path(hexagent.__file__).parent/"knowledge/models").glob("*.json")]},ensure_ascii=False))'],env=env,capture_output=True,text=True,cwd=W);(W/'logs/installed-metadata-a4.log').write_text(p.stdout+p.stderr)
(W/'logs/probe-summary-a4.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
print('TOTAL SCENARIOS',len(summary))
