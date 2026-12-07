import unittest,json,tempfile,os,time,asyncio
from pathlib import Path
from source import *
from main import Store,Bot
class Tests(unittest.TestCase):
 def setUp(self):self.items=[x for d in json.loads(Path(__file__).with_name('archive.json').read_text()) for x in search(d)]
 def test_archive(self):self.assertEqual(len(self.items),75)
 def test_women(self):
  for x in self.items:
   if 'women' in x['category'].lower():self.assertIsNone(classify(x),x['title'])
 def test_interviews(self):
  for x in self.items:
   if any(z in x['title'].lower() for z in ('interview','gallery:','deadline day','squad number','facts you')):self.assertIsNone(classify(x),x['title'])
 def test_examples(self):
  for name in ('Nicolas Jackson departs','Tosin Adarabioyo departs','Alfie Osborne joins','Landon Emenalo completes','Trevoh Chalobah leaves'):
   self.assertTrue(classify(next(x for x in self.items if x['title'].startswith(name))))
 def test_image(self):self.assertTrue(self.items[0]['image'].startswith('https://img.chelseafc.com/'))
 def test_url(self):self.assertIsNone(url('https://evil.example/en/news/article/foo'))
 def test_dedup(self):
  d=Store(':memory:');d.set('start',time.time());x=self.items[0];d.add(x);d.add(x);self.assertEqual(len(d.rows()),1)
 def test_baseline(self):
  d=Store(':memory:');d.add(self.items[0],True);self.assertEqual(d.rows()[0]['state'],'archive')
 def test_restart(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'db';d=Store(p);d.add(self.items[0]);d.update(self.items[0]['url'],state='sending');d.c.close();d=Store(p);self.assertEqual(d.rows()[0]['state'],'uncertain');d.c.close()
 def test_staff(self):
  x={**self.items[0],'title':'Club statement: John Smith','body':'Chelsea head coach John Smith has departed the club.'};self.assertEqual(classify(x),'STAFF DEPARTURE')
 def test_old(self):
  d=Store(':memory:');d.set('start',time.time());d.add({**self.items[0],'date':time.time()-10*86400});self.assertEqual(d.rows()[0]['state'],'archive')
class RuntimeTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.tmp=tempfile.TemporaryDirectory();os.environ.update(BOT_TOKEN='test',ADMIN_ID='1',GROUP_ID='-100',DATA_DIR=self.tmp.name,OFFICIAL_REPUBLISH_AUTHORIZED='1');self.b=Bot();self.b.db.set('topic',999);self.b.db.set('enabled','1');self.x=search(json.loads(Path(__file__).with_name('archive.json').read_text())[0])[0];self.x['listing_verified']=True;self.b.db.add(self.x);self.calls=[]
  async def api(method,**kw):self.calls.append((method,kw));return {'message_id':42}
  self.b.api=api
 async def asyncTearDown(self):await self.b.client.http.aclose();await self.b.tg.aclose();self.b.db.c.close();self.tmp.cleanup()
 async def test_publish_photo(self):
  await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT','Example text');self.assertEqual(self.calls[0][0],'sendPhoto');self.assertEqual(self.calls[0][1]['message_thread_id'],999);self.assertEqual(self.b.db.rows()[0]['state'],'sent')
 async def test_protected_topic(self):
  self.b.db.set('topic',86);await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT');self.assertEqual(self.calls,[])
 async def test_article_pause(self):
  self.x['date']=time.time();self.b.db.update(self.x['url'],data=json.dumps(self.x));self.b.db.set('pause',time.time()+900);await self.b.process();self.assertEqual(self.b.db.rows()[0]['state'],'sent');self.assertEqual(self.calls[0][0],'sendPhoto')
 async def test_unknown_delivery(self):
  async def fail(*a,**k):raise TimeoutError()
  self.b.api=fail;await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT');self.assertEqual(self.b.db.rows()[0]['state'],'uncertain')
class FullTests(RuntimeTests):
 async def test_auto_new(self):
  x={**self.x,'date':time.time(),'listing_verified':True};self.b.db.update(x['url'],data=json.dumps(x),kind=classify(x));body='Confirmed permanent transfer. '+('Additional details. '*250)
  async def fetch(a):return {**a,'body':body}
  self.b.fetch_article=fetch
  await self.b.process();r=self.b.db.rows()[0];self.assertEqual(r['state'],'sent');self.assertTrue(json.loads(r['data'])['body_sent']);self.assertEqual(self.calls[0][0],'sendPhoto');self.assertTrue(all(c[1]['message_thread_id']==999 for c in self.calls));n=len(self.calls);await self.b.process();self.assertEqual(len(self.calls),n)
 async def test_live_archive(self):
  async def fetch(a):return {**a,'body':'Confirmed announcement. '*10}
  self.b.fetch_article=fetch
  await self.b.command({'chat':{'type':'private'},'from':{'id':1},'text':'/test 1'});self.assertTrue(any('Confirmed announcement.' in c[1].get('caption','') for c in self.calls));self.assertTrue(all(c[1]['chat_id']==1 for c in self.calls))
 async def test_staff_exclusions(self):
  for title in ('Chelsea midfielder appointed Ecuador captain','New CPO director appointed','Chelsea Foundation appoints two new trustees'):
   self.assertIsNone(classify({**self.x,'title':title}))

class ReliabilityTests(unittest.TestCase):
 def sample(self,title,body=''):
  return dict(title=title,body=body,category="Men's Team",category_url='',url=BASE+'/en/news/article/test')
 def test_release_false_positives(self):
  for title in ('Updated supporter sanctions and appeals policy released','New Chelsea song by Olly Hite released','Premier League fixtures to be released on Thursday','Chelsea player reacts to appointment'):
   self.assertIsNone(classify(self.sample(title)),title)
 def test_direction(self):
  self.assertEqual(classify(self.sample('Deivid Washington completes permanent transfer','Deivid Washington has completed a permanent transfer to RC Strasbourg.')),'TRANSFER OUT')
  self.assertEqual(classify(self.sample('Axel Disasi completes loan switch','Axel Disasi has joined Crystal Palace on loan.')),'LOAN OUT')
 def test_real_release(self):
  self.assertEqual(classify(self.sample('Chelsea retained and released players confirmed')),'RELEASED')
class RecoveryTests(RuntimeTests):
 async def test_old_pending(self):
  async def fetch(a):return {**a,'date':time.time()-3600,'body':'Confirmed transfer.'}
  self.b.fetch_article=fetch;await self.b.process();self.assertEqual(self.b.db.rows()[0]['state'],'archive');self.assertFalse(self.calls)
 async def test_undated_pending(self):
  async def fetch(a):return {**a,'date':0,'body':'Confirmed transfer.'}
  self.b.fetch_article=fetch;await self.b.process();self.assertEqual(self.b.db.rows()[0]['state'],'pending');self.assertFalse(self.calls)
 async def test_photo_recovery(self):
  from main import TGError
  async def api(method,**kw):
   if method=='sendPhoto':raise TGError({'error_code':400,'description':'Bad photo'})
   self.calls.append((method,kw));return {'message_id':42}
  self.b.api=api;await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT','Confirmed transfer.');self.b.db.update(self.x['url'],next=0)
  async def fetch(a):return {**a,'body':'Confirmed transfer.'}
  self.b.fetch_article=fetch;await self.b.enrich();self.assertTrue(any(c[0]=='editMessageMedia' for c in self.calls));self.assertTrue(json.loads(self.b.db.rows()[0]['data'])['media_sent'])

class FinalRulesTests(unittest.TestCase):
 def sample(self,title,body=''):
  return dict(title=title,body=body,category="Men's Team",category_url='',url=BASE+'/en/news/article/test')
 def test_media_watch(self):
  self.assertIsNone(classify(self.sample('Media Watch: Conte to be appointed as Tottenham boss, Bettinelli makes Chelsea goalkeeper claim')))
 def test_reactions(self):
  for title in ('Xabi Alonso thrilled great personality Joao Pedro has signed new contract',"Alonso on Palmer's new contract: You want to keep the best for years",'Former team-mates react to Frank Lampard appointment'):
   self.assertIsNone(classify(self.sample(title)),title)
 def test_staff_departure(self):
  self.assertEqual(classify(self.sample('Gianfranco Zola departs Chelsea','Gianfranco Zola, our assistant first-team coach, has left Chelsea.')),'STAFF DEPARTURE')
 def test_player_not_staff(self):
  self.assertEqual(classify(self.sample('Player departs Chelsea','The defender has left Chelsea. Head coach thanks him.')),'TRANSFER OUT')
 def test_date_sources(self):
  expected=timestamp('2026-12-07T10:00:00Z')
  self.assertEqual(publication_date(BeautifulSoup('<meta property="article:published_time" content="2026-12-07T10:00:00Z">','html.parser'),{}),expected)
  self.assertEqual(publication_date(BeautifulSoup('<script type="application/ld+json">{"@graph":[{"@type":"NewsArticle","datePublished":"2026-12-07T10:00:00Z"}]}</script>','html.parser'),{}),expected)
 def test_modified_not_published(self):
  self.assertEqual(publication_date(BeautifulSoup('<meta property="article:modified_time" content="2026-12-07T10:00:00Z">','html.parser'),{'dateModified':'2026-12-07T10:00:00Z'}),0)
 def test_date_only(self):self.assertEqual(timestamp('2026-12-07'),0)

class FinalRuntimeTests(RuntimeTests):
 async def test_pipeline(self):
  self.assertIn('PASS',await self.b.pipeline_test());self.assertEqual(self.calls,[])
 async def test_upload_fallback(self):
  from main import TGError
  async def api(method,**kw):
   if method=='sendPhoto':raise TGError({'error_code':400,'description':'Bad photo'})
   self.calls.append((method,kw));return {'message_id':42}
  async def download(url):return b'fake image','image/jpeg'
  async def upload(payload,kw):self.calls.append(('multipart',kw));return {'message_id':42}
  self.b.api=api;self.b.download_photo=download;self.b.multipart_photo=upload
  await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT','Example text')
  self.assertEqual(self.calls[0][0],'multipart');self.assertEqual(self.calls[0][1]['message_thread_id'],999);self.assertTrue(json.loads(self.b.db.rows()[0]['data'])['media_sent'])
 async def test_unknown_photo_no_upload(self):
  async def api(*a,**kw):raise TimeoutError()
  async def download(url):self.fail('Unknown outcome must not retry')
  self.b.api=api;self.b.download_photo=download
  await self.b.publish(self.b.db.rows()[0],self.x,'TRANSFER OUT','Example text');self.assertEqual(self.b.db.rows()[0]['state'],'uncertain')
 async def test_archive_reclassify(self):
  x={**self.x,'title':'Media Watch: Conte to be appointed as Tottenham boss'};self.b.db.update(x['url'],data=json.dumps(x),state='archive')
  await self.b.reclassify_archive();self.assertEqual(self.b.db.rows()[0]['state'],'ignored');self.assertEqual(self.calls,[])
 async def test_archive_staff_reclassify(self):
  x={**self.x,'title':'Gianfranco Zola departs Chelsea'};self.b.db.update(x['url'],data=json.dumps(x),state='archive')
  async def fetch(a):return {**a,'body':'Gianfranco Zola, our assistant coach, has left Chelsea.','date':time.time()-86400}
  self.b.fetch_article=fetch;await self.b.reclassify_archive();self.assertEqual(self.b.db.rows()[0]['kind'],'STAFF DEPARTURE');self.assertEqual(self.b.db.rows()[0]['state'],'archive');self.assertEqual(self.calls,[])
 async def test_latest_sort(self):
  for i,date in enumerate((time.time()-50,time.time()-500)):
   x={**self.x,'url':BASE+'/en/news/article/test'+str(i),'id':str(i),'title':'Player '+str(i)+' departs Chelsea','date':date};self.b.db.add(x,True)
  await self.b.command({'chat':{'type':'private'},'from':{'id':1},'text':'/latest'});text=self.calls[-1][1]['text'];self.assertLess(text.index('Player 0'),text.index('Player 1'))

if __name__=='__main__':unittest.main(verbosity=2)
