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
if __name__=='__main__':unittest.main(verbosity=2)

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
