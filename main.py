import asyncio,os,time,json,sqlite3,html,io,logging,re
from pathlib import Path
from datetime import datetime,timezone
import httpx
from source import *
VERSION='1.3 Official Transfers & Staff — Final Reliability'
class Store:
 def __init__(self,path):
  self.c=sqlite3.connect(path);self.c.row_factory=sqlite3.Row
  self.c.executescript('''PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT); CREATE TABLE IF NOT EXISTS news(url TEXT PRIMARY KEY,id TEXT UNIQUE,title TEXT,data TEXT,state TEXT,kind TEXT,first REAL,next REAL,msg INTEGER,topic INTEGER,extra INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS journal(t REAL,detail TEXT); UPDATE news SET state='uncertain' WHERE state='sending';''');self.c.commit()
 def get(self,k,d=''):r=self.c.execute('SELECT v FROM settings WHERE k=?',(k,)).fetchone();return r[0] if r else d
 def set(self,k,v):self.c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(k,str(v)));self.c.commit()
 def log(self,s):self.c.execute('INSERT INTO journal VALUES(?,?)',(time.time(),str(s)[:1500]));self.c.execute('DELETE FROM journal WHERE rowid NOT IN (SELECT rowid FROM journal ORDER BY rowid DESC LIMIT 1000)');self.c.commit()
 def add(self,x,baseline=False):
  k=classify(x); k=k or ('review' if 'club statement' in x['title'].lower() else ''); old=bool(x['date']) and x['date']<float(self.get('start',str(time.time())))
  state='archive' if baseline or old else 'pending' if k else 'ignored'
  # Undated search results need a verified publication date before live sending.
  self.c.execute('INSERT OR IGNORE INTO news(url,id,title,data,state,kind,first,next) VALUES(?,?,?,?,?,?,?,?)',(x['url'],x['id'] or x['url'],x['title'],json.dumps(x,ensure_ascii=False),state,k,time.time(),0));self.c.commit()
 def rows(self,sql='',args=()):return self.c.execute('SELECT * FROM news '+sql,args).fetchall()
 def update(self,u,**kw):self.c.execute('UPDATE news SET '+','.join(k+'=?' for k in kw)+' WHERE url=?',(*kw.values(),u));self.c.commit()
 def report(self):return '\n'.join(datetime.fromtimestamp(r[0],timezone.utc).isoformat()+' | '+r[1] for r in self.c.execute('SELECT * FROM journal ORDER BY rowid DESC LIMIT 300'))
class TGError(Exception):
 def __init__(self,d):self.d=d;super().__init__(str(d.get('description','Telegram error')))
class Bot:
 def __init__(self):
  self.token=os.environ['BOT_TOKEN'];self.admin=int(os.environ['ADMIN_ID']);self.group=int(os.environ['GROUP_ID']);self.authorized=os.getenv('OFFICIAL_REPUBLISH_AUTHORIZED','0')=='1';self.dir=Path(os.getenv('DATA_DIR','data'));self.dir.mkdir(parents=True,exist_ok=True);self.db=Store(self.dir/'deals.sqlite3');self.client=Client(self.db,self.db.log);self.tg=httpx.AsyncClient(timeout=45);self.lock=asyncio.Lock();self.wake=asyncio.Event();self.offset=0
  for k,v in [('enabled','0'),('topic',os.getenv('DEALS_THREAD_ID','0')),('interval',os.getenv('CHECK_INTERVAL','120')),('start',time.time()),('format','full'),('categories',','.join(LABELS))]:
   if not self.db.get(k):self.db.set(k,v)
 def topic(self):return int(self.db.get('topic','0'))
 def valid(self):return self.topic()>1 and self.topic() not in (28,34,86,1787,341)
 def active(self):return self.db.get('enabled')=='1' and self.valid()
 async def api(self,method,**d):
  r=await self.tg.post('https://api.telegram.org/bot'+self.token+'/'+method,json=d);j=r.json()
  if not j.get('ok'):raise TGError(j)
  return j['result']
 async def photo(self,**kw):
  try:return await self.api('sendPhoto',**kw)
  except TGError as e:
   if e.d.get('error_code')!=400:raise
   self.db.log('photo URL rejected: '+str(e.d.get('description',''))[:250])
   # Explicit rejected request only: safe to retry as multipart, never on unknown delivery.
   try:payload=await self.download_photo(kw['photo'])
   except Exception as exc:
    self.db.log('photo download failed: '+type(exc).__name__);raise e
   try:return await self.multipart_photo(payload,kw)
   except TGError as exc:
    self.db.log('photo upload rejected: '+str(exc.d.get('error_code')));raise
 async def edit_photo(self,chat_id,message_id,pic,caption):
  media={'type':'photo','media':pic,'caption':caption,'parse_mode':'HTML'}
  try:return await self.api('editMessageMedia',chat_id=chat_id,message_id=message_id,media=media)
  except TGError as e:
   if e.d.get('error_code')!=400:raise
   try:data,ct=await self.download_photo(pic)
   except Exception as exc:self.db.log('edit photo download failed: '+type(exc).__name__);raise e
   media['media']='attach://photo';ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[ct]
   r=await self.tg.post('https://api.telegram.org/bot'+self.token+'/editMessageMedia',data={'chat_id':str(chat_id),'message_id':str(message_id),'media':json.dumps(media,ensure_ascii=False)},files={'photo':('chelsea.'+ext,data,ct)})
   j=r.json()
   if not j.get('ok'):raise TGError(j)
   return j['result']
 async def download_photo(self,u):
  if not image(u):raise ValueError('unapproved image host')
  async with self.client.http.stream('GET',image(u),follow_redirects=False) as r:
   r.raise_for_status();ct=r.headers.get('content-type','').split(';')[0].lower()
   if ct not in ('image/jpeg','image/png','image/webp'):raise ValueError('unsupported image')
   chunks=[];size=0
   async for chunk in r.aiter_bytes():
    size+=len(chunk)
    if size>10_000_000:raise ValueError('image too large')
    chunks.append(chunk)
   if not size:raise ValueError('empty image')
   return b''.join(chunks),ct
 async def multipart_photo(self,payload,kw):
  data,ct=payload;ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[ct]
  fields={k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list,bool)) else str(v) for k,v in kw.items() if k!='photo'}
  r=await self.tg.post('https://api.telegram.org/bot'+self.token+'/sendPhoto',data=fields,files={'photo':('chelsea.'+ext,data,ct)});j=r.json()
  if not j.get('ok'):raise TGError(j)
  return j['result']
 async def send(self,text,chat=None,**kw):return await self.api('sendMessage',chat_id=self.admin if chat is None else chat,text=text,**kw)
 def status(self):
  counts=dict(self.db.c.execute('SELECT state,count(*) FROM news GROUP BY state').fetchall());p=float(self.db.get('pause','0'));return f'🔵 BLUECORE {VERSION}\nLIVE: {self.db.get("enabled")} | Тема: {self.topic()}\nИнтервал: {self.db.get("interval")} сек.\nРазрешение текста/фото: {self.authorized}\nФормат: {self.db.get("format")}\nСостояния: {counts}\nПоследняя проверка: {self.db.get("last","—")}\nПауза UTC: {datetime.fromtimestamp(p,timezone.utc).isoformat() if p>time.time() else "нет"}'
 async def discover(self):
  # First successful snapshot of each route is baseline; dated new announcements can still be recovered.
  routes=list(ROUTES.values()); idx=int(self.db.get('route_index','0'))%len(routes)
  for route in routes[idx:]+routes[:idx]:
   self.db.set('route_index',(routes.index(route)+1)%len(routes))
   if not self.active():return
   try:
    r=await self.client.get(route);xs=listing(r.text);self.ingest(route,xs);await self.process()
   except Block:raise
   except Exception as e:self.db.log(route+' '+type(e).__name__)
  # Rotate searches across cycles; relevance ordering is not chronological.
  i=int(self.db.get('search_index','0'));term=TERMS[i%len(TERMS)];page=1+(i//len(TERMS))%3
  try:
   r=await self.client.get('/en/api/search/article',{'searchTerm':term,'pageIndex':page,'pageSize':15,'countryCode':os.getenv('CHELSEA_COUNTRY_CODE','GB')});self.ingest('search:'+term,search(r.json()),search_mode=True);self.db.set('search_index',i+1)
  except Block:raise
  except Exception as e:self.db.log('search '+type(e).__name__)
 def ingest(self,route,xs,search_mode=False):
  baseline=not self.db.get('seed:'+route)
  for x in xs:
   x['search_mode']=search_mode; x['listing_verified']=not search_mode and not baseline
   # Unknown dates on initial snapshot are not live announcements; later search candidates require article date.
   self.db.add(x,baseline and not search_mode and bool(x['date']) and x['date']<float(self.db.get('start')))
   old=self.db.rows('WHERE url=?',(x['url'],))
   if old and old[0]['state']=='pending' and not search_mode:
    prior=json.loads(old[0]['data']); prior.update({k:v for k,v in x.items() if v}); prior['search_mode']=False; self.db.update(x['url'],data=json.dumps(prior))
  self.db.set('seed:'+route,'1');self.db.log(f'{route}: {len(xs)} articles; baseline={baseline}')
 async def fetch_article(self,x):
  if x['restricted']:return None
  r=await self.client.get(x['url']);return article(r.text,x)
 def render(self,x,k,body=''):
  return '<b>'+html.escape(LABELS[k])+'</b>\n\n<b>'+html.escape(x['title'])+'</b>'+ ('\n\n'+html.escape(body) if body else '')+'\n\n<a href="'+html.escape(x['url'],quote=True)+'">Chelsea Official</a>'
 async def publish(self,r,x,k,body=''):
  if not self.active():return
  topic=self.topic();url=x['url'];photo=x.get('image') if self.authorized else '';text=self.render(x,k,body);short=self.render(x,k)
  # Long articles use a photo/title followed by numbered text parts; persisted per-part progress.
  self.db.update(url,state='sending',topic=topic,data=json.dumps(x),kind=k)
  try:
   if photo:
    try:m=await self.photo(chat_id=self.group,message_thread_id=topic,photo=photo,caption=text if len(text)<950 else short,parse_mode='HTML');mode='image' if len(text)<950 else 'photo_short'
    except TGError as e:
     if e.d.get('error_code')!=400:raise
     self.db.log('photo rejected: '+str(e.d.get('description',''))[:300]+' '+url)
     m=await self.send(text if len(text)<3900 else short,self.group,message_thread_id=topic,parse_mode='HTML');mode='text' if len(text)<3900 else 'text_short'
   else:m=await self.send(text if len(text)<3900 else short,self.group,message_thread_id=topic,parse_mode='HTML');mode='text' if len(text)<3900 else 'text_short'
   x['delivery_body']=body if mode.endswith('short') else '';x['mode']=mode;x['media_sent']=mode in ('image','photo_short');x['body_sent']=bool(body and not mode.endswith('short'));self.db.update(url,state='sent',msg=m['message_id'],data=json.dumps(x),next=time.time()+900);self.db.log(f'sent {url} topic={topic} photo={x["media_sent"]} chars={len(body)} delay_since_discovery={time.time()-r["first"]:.1f}s')
   if body and mode.endswith('short'):await self.continue_body(url,x,topic,body,m['message_id'])
  except TGError as e:
   row=self.db.rows('WHERE url=?',(url,))[0]
   if row['state']=='sending':self.db.update(url,state='sent' if row['msg'] else 'pending',next=time.time()+max(60,int(e.d.get('parameters',{}).get('retry_after',60))))
   self.db.log('Telegram '+str(e.d.get('error_code')))
  except Exception as e:
   row=self.db.rows('WHERE url=?',(url,))[0]
   if row['state']=='sending':self.db.update(url,state='uncertain')
   self.db.log('delivery '+type(e).__name__)
 async def continue_body(self,url,x,topic,body,msg):
  import textwrap
  body=x.get('delivery_body') or body;x['delivery_body']=body;self.db.update(url,data=json.dumps(x))
  chunks=textwrap.wrap(body,3000,replace_whitespace=False,drop_whitespace=False)
  row=self.db.rows('WHERE url=?',(url,))[0]
  for i in range(row['extra'],len(chunks)):
   # Unknown outcome is never automatically retried.
   self.db.update(url,state='sending')
   await self.send(f'Part {i+1}/{len(chunks)}\n\n'+chunks[i],self.group,message_thread_id=topic,reply_parameters={'message_id':msg});self.db.update(url,extra=i+1,state='sent')
  x['body_sent']=True;x.pop('delivery_body',None);self.db.update(url,data=json.dumps(x),state='sent')
 async def process(self):
  for r in self.db.rows("WHERE state='pending' AND next<=? ORDER BY first DESC LIMIT 20",(time.time(),)):
   if not self.active():return
   x=json.loads(r['data']);k=r['kind'];body='';a=None
   try:
    if not x['restricted']:a=await self.fetch_article(x)
   except Block:
    if classify(x)==k and k in self.db.get('categories').split(',') and x.get('listing_verified') and (float(self.db.get('start'))<=x['date']<=time.time()+300) and x['category'].lower() in ("men's team",'academy','cobham next gen','under-18s','u18s'):
     await self.publish(r,x,k);continue
    self.db.update(x['url'],next=time.time()+900);continue
   except Exception as e:self.db.log('article '+type(e).__name__+' '+x['url'])
   if not a and (not x.get('listing_verified') or not x['date']):
    self.db.update(x['url'],next=time.time()+1800);continue
   if a:
    x.update({z:a[z] for z in ('title','category','category_url','date','image') if a.get(z)});body=a['body'];x['body']=body;k=classify({**x,'body':body});self.db.log(f"article parsed: {len(body)} chars; category={k}; image={bool(x['image'])}; {x['url']}")
   self.db.update(x['url'],data=json.dumps(x),kind=k or '',title=x['title'])
   if k=='review':self.db.update(x['url'],next=time.time()+1800);continue
   if not k:self.db.update(x['url'],state='ignored');self.db.log('ignored: '+(rejection(x) or 'classification')+' '+x['url']);continue
   if (x['category'].lower()=='transfer news' and not a) or (x.get('search_mode') and not x['date']) or (not x['date'] and not x.get('listing_verified')):self.db.update(x['url'],next=time.time()+1800);continue
   if x['date'] and x['date']<float(self.db.get('start')):self.db.update(x['url'],state='archive');self.db.log('archive: before activation '+x['url']);continue
   if not x['date'] or x['date']>time.time()+300:self.db.update(x['url'],next=time.time()+1800);self.db.log('pending: unverified publication date '+x['url']);continue
   if not re.search(r'men.s team|mens-team|academy|cobham|u18|under-18|club|transfer news|transfer-news', x['category']+' '+x.get('category_url',''),re.I):self.db.update(x['url'],next=time.time()+1800);continue
   if k not in self.db.get('categories').split(','):self.db.update(x['url'],state='ignored');continue
   # Same normalized headline within a bounded interval, not a permanent person-level ban.
   if any(norm(q['title'])==norm(x['title']) for q in self.db.rows("WHERE state='sent' AND first>?",(time.time()-7*86400,))):self.db.update(x['url'],state='duplicate');continue
   await self.publish(r,x,k,body if self.authorized and self.db.get('format')=='full' else '')
 async def enrich(self):
  if not self.authorized or not self.active():return
  for r in self.db.rows("WHERE state='sent' AND next<=? AND first>? ORDER BY next LIMIT 5",(time.time(),time.time()-7*86400)):
   x=json.loads(r['data']); want=self.db.get('format')=='full'
   if x.get('delivery_body') and not x.get('body_sent') and r['topic']==self.topic():
    try:await self.continue_body(x['url'],x,r['topic'],x['delivery_body'],r['msg'])
    except TGError as e:self.db.update(x['url'],state='sent',next=time.time()+max(60,int(e.d.get('parameters',{}).get('retry_after',60))));self.db.log('continuation Telegram '+str(e.d.get('error_code')))
    except Exception as e:self.db.update(x['url'],state='uncertain');self.db.log('continuation '+type(e).__name__)
    continue
   if (x.get('body_sent') or not want) and x.get('media_sent'):self.db.update(x['url'],next=time.time()+86400*8);continue
   self.db.update(x['url'],next=time.time()+1800)
   try:a=await self.fetch_article(x)
   except Block:return
   except Exception as e:self.db.log('enrichment '+type(e).__name__);continue
   if not a or not classify(a):continue
   if r['topic']!=self.topic():continue
   self.db.log(f"enrichment parsed: {len(a['body'])} chars; {x['url']}")
   body=a['body'] if want else ''; pic=a.get('image'); short=self.render(x,r['kind']); text=self.render(x,r['kind'],body)
   try:
    if pic and not x.get('media_sent') and not x.get('photo_uncertain') and not r['extra'] and (not x.get('body_sent') or (body and len(text)<950)):
     await self.edit_photo(self.group,r['msg'],pic,text if len(text)<950 else short);x['media_sent']=True;x['mode']='image';x['body_sent']=bool(body and len(text)<950)
    elif pic and not x.get('media_sent') and x.get('body_sent') and not x.get('photo_uncertain'):
     x['photo_uncertain']=True;self.db.update(x['url'],data=json.dumps(x))
     try:
      await self.photo(chat_id=self.group,message_thread_id=r['topic'],photo=pic,reply_parameters={'message_id':r['msg']});x['media_sent']=True;x['photo_uncertain']=False
     except TGError:
      x['photo_uncertain']=False;self.db.update(x['url'],data=json.dumps(x));raise
    elif body and not x.get('body_sent') and not r['extra']:
     lim=950 if x.get('media_sent') else 3900
     if len(text)<lim:
      await self.api('editMessageCaption' if x.get('mode') in ('image','photo_short') else 'editMessageText',chat_id=self.group,message_id=r['msg'],parse_mode='HTML',**({'caption':text} if x.get('mode') in ('image','photo_short') else {'text':text}));x['body_sent']=True
    self.db.update(x['url'],data=json.dumps(x))
    if body and not x.get('body_sent'):await self.continue_body(x['url'],x,r['topic'],body,r['msg'])
   except TGError as e:self.db.log('enrichment Telegram '+str(e.d.get('error_code')))
   except Exception as e:self.db.log('enrichment '+type(e).__name__)
 async def reclassify_archive(self):
  if self.db.get('archive_rules_v13')!='1':
   for r in self.db.rows("WHERE state='archive'"):
    x=json.loads(r['data']);k=classify(x)
    if rejection(x) or (x.get('body') and not k):
     self.db.update(r['url'],state='ignored',kind='');self.db.log('archive rejected: '+(rejection(x) or 'classification')+' '+r['url'])
    elif k:self.db.update(r['url'],kind=k)
   self.db.set('archive_rules_v13','1')
  # Verify up to two old entries per cycle, persisted cursor; never enqueue archive items.
  cursor=int(self.db.get('archive_cursor_v13','0'))
  rows=self.db.c.execute("SELECT rowid AS rid,* FROM news WHERE state='archive' AND rowid>? ORDER BY rowid LIMIT 2",(cursor,)).fetchall()
  for r in rows:
   if not self.active():return
   x=json.loads(r['data'])
   try:
    a=await self.fetch_article(x)
    if a:
     k=classify(a);self.db.update(r['url'],data=json.dumps(a),title=a['title'],kind=k or '',state='archive' if k else 'ignored');self.db.log('archive verified: '+str(k)+' '+r['url'])
   except Block:return
   except Exception as e:self.db.log('archive review '+type(e).__name__+' '+r['url'])
   self.db.set('archive_cursor_v13',r['rid'])
 async def pipeline_test(self):
  # Synthetic event through the actual process/publish path; isolated DB and fake Telegram only.
  import tempfile
  with tempfile.TemporaryDirectory() as tmp:
   b=object.__new__(Bot);b.db=Store(Path(tmp)/'test.sqlite3');b.group=-100;b.admin=1;b.authorized=True
   for k,v in [('enabled','1'),('topic','999'),('start',time.time()-60),('format','full'),('categories',','.join(LABELS))]:b.db.set(k,v)
   calls=[]
   async def fake_api(method,**kw):calls.append((method,kw));return {'message_id':123}
   async def fetch(x):return {**x,'body':'Example Player has completed a permanent transfer from Chelsea to Example FC.'}
   b.api=fake_api;b.fetch_article=fetch
   x=dict(url=BASE+'/en/news/article/synthetic-test',id='synthetic-test',title='Example Player departs Chelsea on permanent transfer',category="Men's Team",category_url='',image='https://img.chelseafc.com/image/upload/test.jpg',date=time.time(),restricted=False,body='',listing_verified=True)
   try:
    b.db.add(x);await b.process();n=len(calls);await b.process();r=b.db.rows()[0];ok=r['state']=='sent' and n==1 and len(calls)==n and calls[0][0]=='sendPhoto' and calls[0][1]['message_thread_id']==999 and 'Example FC' in calls[0][1]['caption'];return 'Pipeline: '+('PASS' if ok else 'FAIL')+' | изолированная база, имитация Telegram, реальная очередь и антидубли. В группу ничего не отправлено.'
   finally:b.db.c.close()
 async def cycle(self):
  while True:
   self.wake.clear()
   if self.active():
    async with self.lock:
     try:await self.process();await self.discover();await self.process();await self.enrich();self.db.set('last',datetime.now(timezone.utc).isoformat());await self.reclassify_archive()
     except Block as e:self.db.log(str(e))
     except Exception as e:self.db.log('cycle '+type(e).__name__)
   try:await asyncio.wait_for(self.wake.wait(),max(120,int(self.db.get('interval'))))
   except asyncio.TimeoutError:pass
 async def document(self,name,data):
  r=await self.tg.post('https://api.telegram.org/bot'+self.token+'/sendDocument',data={'chat_id':str(self.admin)},files={'document':(name,data)});j=r.json()
  if not j.get('ok'):raise TGError(j)
 async def command(self,m):
  if m.get('chat',{}).get('type')!='private' or m.get('from',{}).get('id')!=self.admin:return
  t=m.get('text','').strip();parts=t.split();cmd=parts[0].split('@')[0] if parts else ''
  if cmd in ('/start','/help'):await self.send(self.status()+'\n\n/topic ID — тема\n/on /off — режим\n/status /check /diagnostics\n/interval 120\n/format full|link\n/categories — список\n/category TYPE on|off\n/test 1|5|10 — архив в ЛС\n/testtopic — тест темы\n/backup — SQLite\n/uncertain — неясная доставка\n/queue — очередь\n/latest — события по дате\n/pipeline — безопасный тест очереди',reply_markup={'keyboard':[[{'text':'/status'},{'text':'/check'}],[{'text':'/on'},{'text':'/off'}],[{'text':'/diagnostics'},{'text':'/test 5'}],[{'text':'/testtopic'},{'text':'/backup'}]],'resize_keyboard':True});return
  if cmd=='/topic' and len(parts)==2:
   n=int(parts[1]);
   if n<=1 or n in (28,34,86,1787,341):await self.send('Выберите отдельную тему (не существующие темы ботов).');return
   if self.active():await self.send('Сначала /off');return
   self.db.set('topic',n)
  elif cmd=='/on':
   if not self.valid():await self.send('Сначала /topic ID');return
   self.db.set('enabled','1');self.wake.set()
  elif cmd=='/off':self.db.set('enabled','0')
  elif cmd=='/interval' and len(parts)==2:self.db.set('interval',max(120,min(3600,int(parts[1]))))
  elif cmd=='/format' and len(parts)==2 and parts[1] in ('full','link'):self.db.set('format',parts[1])
  elif cmd=='/categories':await self.send('\n'.join(k+' '+v for k,v in LABELS.items())+'\nАктивны: '+self.db.get('categories'));return
  elif cmd=='/category' and len(parts)==3 and parts[1].replace('_',' ').upper() in LABELS and parts[2] in ('on','off'):
   a=set(self.db.get('categories').split(','));a.add(parts[1].replace('_',' ').upper()) if parts[2]=='on' else a.discard(parts[1].replace('_',' ').upper());self.db.set('categories',','.join(sorted(a)))
  elif cmd=='/check':self.wake.set();await self.send('Проверка запрошена. '+('Активна защитная пауза.' if float(self.db.get('pause','0'))>time.time() else 'Защитной паузы нет.'));return
  elif cmd=='/pipeline':await self.send(await self.pipeline_test());return
  elif cmd in ('/queue','/latest'):
   rows=self.db.rows("WHERE state IN ('pending','uncertain') ORDER BY first DESC LIMIT 15" if cmd=='/queue' else "WHERE state IN ('archive','sent','pending') AND kind!='' ORDER BY COALESCE(CAST(json_extract(data,'$.date') AS REAL),0) DESC,first DESC LIMIT 15")
   lines=[]
   for r in rows:
    x=json.loads(r['data']);date=datetime.fromtimestamp(x['date'],timezone.utc).isoformat() if x.get('date') else 'дата не подтверждена';lines.append(f'{r["state"]} | {r["kind"]} | {date}\n{r["title"]}\n{r["url"]}')
   await self.send(('\n\n'.join(lines) or 'Нет записей')[:3900]);return
  elif cmd=='/diagnostics':await self.document('BLUECORE_Deals_diagnostics.txt',(self.status()+'\n\nОчередь:\n'+'\n'.join(r['state']+' | '+r['title']+' | '+r['url'] for r in self.db.rows("WHERE state IN ('pending','uncertain')"))+'\n\n'+self.db.report()).encode());return
  elif cmd=='/testtopic':
   if not self.valid():await self.send('Тема не назначена');return
   await self.send('BLUECORE Official Transfers & Staff — topic test',self.group,message_thread_id=self.topic());await self.send('Тест отправлен');return
  elif cmd=='/test':
   n=min(10,max(1,int(parts[1]) if len(parts)>1 else 1));a=json.loads(Path(__file__).with_name('archive.json').read_text());xs=[x for d in a for x in search(d) if classify(x) in LABELS];await self.send('АРХИВНЫЙ ТЕСТ — не новые события')
   for x in xs[:n]:
    body='';k=classify(x);note=''
    if self.authorized and self.db.get('format')=='full':
     try:
      async with self.lock:a=await self.fetch_article(x)
      if a:
       if not classify(a):await self.send('Архив: исключено фильтром '+x['title']);continue
       x=a;k=classify(a);body=a['body'];note=f'Тест: извлечено {len(body)} символов; фото: {bool(x["image"])}'
      else:note='Тест: статья требует авторизации'
     except Exception as e:note='Тест: полный текст недоступен — '+type(e).__name__
    text=self.render(x,k,body);short=self.render(x,k);sent=False;included=False
    if self.authorized and x['image']:
     try:
      included=len(text)<950;await self.photo(chat_id=self.admin,photo=x['image'],caption=text if included else short,parse_mode='HTML');sent=True
     except TGError as e:
      if e.d.get('error_code')!=400:raise
    if not sent:
     included=len(text)<3900;await self.send(text if included else short,parse_mode='HTML')
    if body and not included:
     import textwrap
     chunks=textwrap.wrap(body,3000,replace_whitespace=False,drop_whitespace=False)
     for i,chunk in enumerate(chunks):await self.send(f'Part {i+1}/{len(chunks)}\n\n'+chunk)
    if note:
     note+=f'; фото отправлено: {sent}';self.db.log(note+' '+x['url']);await self.send(note)
   return
  elif cmd=='/backup':
   p=self.dir/'backup.sqlite3';dest=sqlite3.connect(p);self.db.c.backup(dest);dest.close();await self.document('deals.sqlite3',p.read_bytes());p.unlink();return
  elif cmd=='/uncertain':await self.send('\n'.join(r['url'] for r in self.db.rows("WHERE state='uncertain'"))[:3900] or 'Нет');return
  await self.send(self.status())
 async def run(self):
  task=asyncio.create_task(self.cycle())
  try:
   while True:
    try:
     for u in await self.api('getUpdates',offset=self.offset,timeout=25,allowed_updates=['message']):
      self.offset=u['update_id']+1
      try:await self.command(u.get('message',{}))
      except Exception as e:self.db.log('admin '+type(e).__name__);await self.send('Ошибка команды: '+type(e).__name__)
    except Exception as e:self.db.log('poll '+type(e).__name__+(' code='+str(e.d.get('error_code')) if isinstance(e,TGError) else ''));await asyncio.sleep(5)
  finally:task.cancel();await self.client.http.aclose();await self.tg.aclose()
if __name__=='__main__':asyncio.run(Bot().run())
