import re,json,datetime as dt
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup
BASE='https://www.chelseafc.com'
ROUTES={k:BASE+'/en/news/'+v for k,v in {'transfer':'category/transfer-news','men':'category/mens-team','latest':'latest-news','academy':'category/cobham-next-gen','u18':'category/u18s'}.items()}
SEARCH=BASE+'/en/api/search/article'
TERMS=['transfer','loan','signs','contract','appointed','appointment','departs','leaves','club statement','retirement','released','recall']
CATEGORIES=['TRANSFER IN','TRANSFER OUT','TRANSFER','LOAN IN','LOAN OUT','LOAN','LOAN RETURN','LOAN RECALL','CONTRACT','TERMINATION','RELEASED','STAFF APPOINTMENT','STAFF DEPARTURE','BOARD CHANGES','RETIREMENT']
def props(s,name):
 n=s.select_one('[data-component="'+name+'"]'); return json.loads(n.get('data-props','{}')) if n else {}
def url(v):
 p=urlsplit(urljoin(BASE,str(v or '')))
 if p.hostname=='www.chelseafc.com' and re.fullmatch(r'/en/news/article/[\w%\-]+/?',p.path): return BASE+p.path.rstrip('/')
def image(v):
 if isinstance(v,dict): v=(v.get('file') or {}).get('url','')
 p=urlsplit(str(v or ''))
 if p.hostname=='img.chelseafc.com' and p.scheme in ('http','https'): return p._replace(scheme='https').geturl()
 if p.hostname=='res.cloudinary.com' and p.path.startswith('/chelsea-production/image/'): return p._replace(scheme='https').geturl()
 return ''
def timestamp(v):
 try:
  raw=str(v);
  if not re.search(r'\d{2}:\d{2}',raw):return 0
  x=dt.datetime.fromisoformat(raw.replace('Z','+00:00')); return x.replace(tzinfo=x.tzinfo or dt.timezone.utc).timestamp()
 except (ValueError,TypeError): return 0

def item(x):
 if not isinstance(x,dict) or str(x.get('type','Article')).lower()!='article': return None
 u=url(x.get('url')); t=str(x.get('title') or '').strip(); c=x.get('category') or {}; c=c if isinstance(c,dict) else {'title':str(c)}
 if not u or not t: return None
 return dict(url=u,id=str(x.get('id') or ''),title=t,category=str(c.get('title') or ''),category_url=str(c.get('url') or ''),image=image(x.get('thumbnail') or x.get('image')),date=timestamp(x.get('date') or x.get('publishedDate') or x.get('publicationDate') or x.get('releaseDate')),restricted=bool(x.get('requiresLogin') or x.get('isPremiumContent')),body='')
def listing(raw):
 s=BeautifulSoup(raw,'html.parser'); d=props(s,'NewsListModule'); content=d.get('initialContent') or {}; return search(content)
def search(d):
 if not isinstance(d,dict) or not isinstance(d.get('items'),list): raise ValueError('Missing items array')
 return [a for x in d['items'] if (a:=item(x))]
def _classify(a):
 t=a['title'].lower().replace('’',"'"); c=(a['category']+' '+a.get('category_url','')).lower(); body=a.get('body','').lower(); u=a['url'].lower()
 if re.search(r"women|cfcw|ladies|girls|female",c+' '+t+' '+u) or re.search(r'\b(chelsea women|women.s team|women.s super league|she has joined|she has signed|she will join|her new contract)\b',body): return None
 if re.search(r'gallery|in pictures|interview|first training|first session|first words|squad number|facts you|things you|everything you|round.up|loan report|loan watch|loan update|loan round|deadline day|transfer window|summer transfers|career in|remembered|nominated|award|ticket|rumou?r|linked with|could |might |in talks|on why|on experience|on joy|can.t wait|dream|watch |highlights|preview|report:',t): return None
 if re.search(r'\b(subject to|agreement in principle|transfer agreed|deal agreed)\b',t): return None
 if re.search(r'\b(captain|national team|ecuador captain|patron|pitch owners|cpo|foundation|trustees)\b',t): return None
 # Transfer category can include women or old articles: require non-female category and explicit event phrase.
 if re.search(r'\b(board|director|chairman|chief executive|ceo)\b',t) and re.search(r'appoint|joins|depart|leaves|steps down|resigns',t): return 'BOARD CHANGES'
 if re.search(r'\b(appointed|appoints|appointment|named as)\b',t): return 'STAFF APPOINTMENT'
 if re.search(r'\b(coach|manager|staff)\b',t) and re.search(r'depart|leaves|dismiss|sack|steps down|part ways|resign',t): return 'STAFF DEPARTURE'
 if 'club statement' in t:
  if re.search(r'(head coach|manager|director|staff).{0,100}(left|depart|parted company|dismiss|step down|resign|leave)',body): return 'STAFF DEPARTURE'
  if re.search(r'(appointed|appointment of).{0,100}(head coach|manager|director)',body): return 'STAFF APPOINTMENT'
  return None
 if re.search(r'\b(retire[sd]?|retirement)\b',t): return 'RETIREMENT'
 if re.search(r'contract.{0,30}(terminated|termination)|mutual consent',t): return 'TERMINATION'
 if re.search(r'\b(released|free agent)\b',t): return 'RELEASED'
 if re.search(r'\b(recall(?:ed|s)?|recalled from)\b',t) and 'loan' in t: return 'LOAN RECALL'
 if re.search(r'returns? from loan|returns? to chelsea.{0,25}loan|loan (?:ends|ended)',t): return 'LOAN RETURN'
 if re.search(r'(signs?|signed|extends?|extension|agrees?|pens?|new|professional).{0,35}\bcontract\b|contract extension',t): return 'CONTRACT'
 if 'loan' in t and re.search(r'\b(completes|joins|moves|departs|leaves|signs|loaned|seals)\b',t):
  if re.search(r'joins chelsea|signs for chelsea|chelsea sign',t): return 'LOAN IN'
  if re.search(r'departs|leaves|loaned to|joins (?!chelsea)|moves to',t): return 'LOAN OUT'
  return 'LOAN'
 if re.search(r'\b(signs for chelsea|joins chelsea|chelsea (?:complete|sign|announce).*signing|chelsea complete .*transfer)\b',t): return 'TRANSFER IN'
 if re.search(r'\b(departs|leaves|joins (?!chelsea)|moves to)\b',t) and (re.search(r'men.s team|mens-team|academy|transfer news|transfer-news|cobham|u18',c) or 'chelsea' in t): return 'TRANSFER OUT'
 if re.search(r'\bcompletes (?:permanent (?:transfer|move)|transfer to|chelsea transfer)\b',t): return 'TRANSFER'
 return None

def rejection(a):
 t=norm(a['title']); u=norm(a['url']); b=norm(a.get('body',''))[:650]
 if re.search(r'\bmedia watch\b|\bpaper talk\b|\bpress review\b|/media-watch',t+' '+u):return 'press review'
 if re.search(r'\b(thrilled|delighted|excited|reacts?|reaction|reflects?|speaks?|discusses?|explains?|reveals?|hails?|praises?|determined|repay|thoughts on)\b',t) and not re.search(r'^chelsea (?:fc |football club )?(?:is|are) delighted to (?:announce|confirm)',t):return 'reaction or interview'
 if re.search(r'\bon\s+.{1,80}(?:contract|appointment|signing|transfer|loan)\b',t) and not re.search(r'\bon (?:a |an )?(?:permanent|season.long|short.term|long.term|loan)\b',t):return 'commentary about event'
 if re.search(r'\b(to be|set to|expected to|reportedly|could|might|linked with|in talks)\b',t):return 'unconfirmed'
 return ''

def classify(a):
 if rejection(a):return None
 t=norm(a['title']); b=norm(a.get('body','')); lead=b[:450]
 if re.search(r"\b(song|fixtures?|policy|sanctions|appeals|tickets?|kit|trailer|schedule|soundtrack|documentary)\b",t) and not re.search(r'\b(players?|squad) (?:retained|released)\b',t):return None
 if re.search(r'\b(reacts?|reaction|inspirational|conversations|excitement|determined|repay|reflects?|speaks?|discusses?|from the archive|former team.mates|on his|on her|on the)\b',t):return None
 if re.search(r'\b(to be|will be|could be|set to|expected to) (released|appointed|signed)\b',t):return None
 k=_classify(a)
 # Role must describe the subject of the announcement, not a quoted coach later in the article.
 if k in ('TRANSFER OUT','TRANSFER IN','TRANSFER') and re.search(r'\b(?:assistant (?:first.team )?(?:coach|manager)|member of (?:the |our )?(?:coaching|backroom) staff|coaching staff|head coach|technical director)\b',lead):
  first=re.split(r'[.!?]',lead,1)[0]
  if re.search(r'\b(?:assistant (?:first.team )?(?:coach|manager)|head coach|technical director|coaching staff)\b',first) and not re.search(r'\b(player|striker|midfielder|defender|goalkeeper|permanent transfer)\b',first):return 'STAFF DEPARTURE' if k=='TRANSFER OUT' else 'STAFF APPOINTMENT'
 if k=='RELEASED' and not re.search(r'\b(players?|retained|free agent|released by chelsea|released from|released at the end)\b',t+' '+lead):return None
 if k=='STAFF APPOINTMENT' and not re.search(r'\b(coach|manager|director|head|officer|president|staff|leadership|sporting|technical|advisor|adviser)\b',t+' '+lead):return None
 if k in ('TRANSFER','LOAN','TRANSFER OUT','LOAN OUT','TRANSFER IN','LOAN IN'):
  if re.search(r'(?:from chelsea|leaves? chelsea|depart(?:s|ed)? chelsea|end(?:s|ing)? his time at chelsea)',lead):return 'LOAN OUT' if k.startswith('LOAN') else 'TRANSFER OUT'
  if re.search(r'(?:has joined|joins|has signed for|signed for|transfer to|move to) chelsea\b',lead):return 'LOAN IN' if k.startswith('LOAN') else 'TRANSFER IN'
  if k in ('TRANSFER','LOAN') and re.search(r'(?:permanent (?:transfer|move)|loan (?:move|switch)|transfer) to (?!chelsea\b)[a-z]',lead+' '+t):return k+' OUT'
  if k=='LOAN' and re.search(r'has joined (?!chelsea\b).{1,100} on loan',lead):return 'LOAN OUT'
 return k

def publication_date(s,d):
 # Only publication fields; never use dateModified, current time, or a date from article prose.
 for key in ('date','publishedDate','publicationDate','datePublished','firstPublishedAt','releaseDate'):
  if (v:=timestamp(d.get(key))):return v
 for n in s.select('meta[property="article:published_time"],meta[itemprop="datePublished"],meta[name="datePublished"],time[itemprop="datePublished"]'):
  if (v:=timestamp(n.get('content') or n.get('datetime'))):return v
 def walk(obj):
  if isinstance(obj,list):
   for x in obj:yield from walk(x)
  elif isinstance(obj,dict):
   typ=obj.get('@type',[]);typ=[typ] if isinstance(typ,str) else typ
   if any(x in ('NewsArticle','Article','BlogPosting') for x in (typ or [])):
    yield timestamp(obj.get('datePublished'))
   if '@graph' in obj:yield from walk(obj['@graph'])
 for n in s.select('script[type="application/ld+json"]'):
  try:
   for v in walk(json.loads(n.string or n.get_text())):
    if v:return v
  except (ValueError,TypeError):pass
 return 0

def article(raw,a):
 s=BeautifulSoup(raw,'html.parser'); h=props(s,'ArticleHeader'); d=h.get('articleHeaderDetails') or {}; overlay=props(s,'ArticleLoginOverlay')
 if overlay.get('requiresLogin') or d.get('requiresLogin'): raise PermissionError('restricted article')
 if not d.get('title'): raise ValueError('missing ArticleHeader')
 c=d.get('category') or {}; root=s.select_one('.news-article-page__body'); blocks=[]
 if root:
  summary=root.select_one('.news-article-page__summary')
  if summary: blocks.append(summary.get_text(' ',strip=True))
  for n in root.select('contentful-rich-text p,contentful-rich-text h2,contentful-rich-text h3,contentful-rich-text li'):
   if (n.name!='li' and n.find_parent('li')) or n.find_parent(attrs={'data-component':True}): continue
   text=n.get_text(' ',strip=True)
   if text and text not in blocks: blocks.append(text)
 return {**a,'title':d['title'],'category':c.get('title') or a['category'],'category_url':c.get('url') or a['category_url'],'date':publication_date(s,d) or a['date'],'image':image((h.get('header') or {}).get('backgroundImage')) or a['image'],'body':'\n\n'.join(blocks)}

# Runtime transport: no authentication or restricted redirects.
import time,httpx,unicodedata
LABELS={x:'🔄 OFFICIAL — '+x for x in CATEGORIES}
for k,v in {'TRANSFER IN':'🟢','TRANSFER OUT':'🔴','LOAN OUT':'🟠','LOAN IN':'🔵','CONTRACT':'📝','STAFF APPOINTMENT':'👔','STAFF DEPARTURE':'🚪'}.items(): LABELS[k]=v+' OFFICIAL — '+k
norm=lambda s:' '.join(unicodedata.normalize('NFKC',str(s)).casefold().split())
class Block(Exception):pass
class Client:
 def __init__(self,db,log):
  self.db=db;self.log=log;self.http=httpx.AsyncClient(timeout=15,follow_redirects=False,headers={'User-Agent':'BLUECORE-Official-Deals/1.0'})
 async def get(self,path,params=None):
  if float(self.db.get('pause','0'))>time.time():raise Block('Chelsea cooldown')
  u=urljoin(BASE,path);p=urlsplit(u)
  if p.scheme!='https' or p.hostname!='www.chelseafc.com':raise ValueError('invalid host')
  r=await self.http.get(u,params=params);self.log(f'HTTP {r.status_code} {r.request.url.path} bytes={len(r.content)}')
  if r.status_code in (401,403,429) or 300<=r.status_code<400:
   from email.utils import parsedate_to_datetime
   raw=r.headers.get('Retry-After','900')
   try:delay=max(900,int(raw))
   except ValueError:
    try:delay=max(900,parsedate_to_datetime(raw).timestamp()-time.time())
    except Exception:delay=900
   self.db.set('pause',str(time.time()+delay));raise Block('Chelsea access/redirect; cooldown')
  r.raise_for_status()
  if len(r.content)>12_000_000:raise ValueError('response too large')
  return r
