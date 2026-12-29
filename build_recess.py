#!/usr/bin/env python3
"""Build an isolated Saturday Recess TEST addon; inputs remain immutable."""
import csv,json,os,re,time,random,math,hashlib,datetime,unicodedata,urllib.parse,urllib.request,urllib.error
from zoneinfo import ZoneInfo
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from functools import lru_cache
BASE=Path(__file__).resolve().parent
OUT=BASE/'build'; DATA=BASE/'data'
TODAY=datetime.datetime.now(ZoneInfo('America/New_York')).date()
ORDER=['Classic Animated Movies','Modern Animated Movies','Family Favorites','Newer Animated Movies','Daily Shuffle','Saturday Cartoons','Superhero Cartoons','Live-Action Shows','Christmas','Halloween','PreSchool Shows']
SERIES={'Saturday Cartoons','Superhero Cartoons','Live-Action Shows','PreSchool Shows'}
MOVIES=set(ORDER)-SERIES
BLOCK_IMDB={'tt8097030'}; BLOCK_TMDB={508947}
API=os.environ.get('TMDB_API_KEY','')
def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if c.isalnum() and not unicodedata.combining(c))
def api(path,**params):
    if not API: raise RuntimeError('TMDB_API_KEY is missing')
    url='https://api.themoviedb.org/3/'+path+'?'+urllib.parse.urlencode(dict(api_key=API,language='en-US',**params))
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'Accept':'application/json'}),timeout=25) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code==404:return {}
            if e.code in (401,403):raise RuntimeError('TMDB authorization failed') from None
            if e.code==429 or e.code>=500:time.sleep(min(20,2**attempt));continue
            raise RuntimeError('TMDB HTTP '+str(e.code)) from None
        except (OSError,ValueError):
            time.sleep(min(15,2**attempt))
    raise RuntimeError('TMDB retries exhausted')
def imdb(s): return bool(re.fullmatch(r'tt\d{7,10}',str(s or '')))
def dateof(m,kind):return m.get('release_date' if kind=='movie' else 'first_air_date','') or ''
def name(m,kind):return m.get('title' if kind=='movie' else 'name','') or ''
def same(row,m,kind):
    title=norm(row['name']); year=str(row.get('year',''))[:4]; actual=dateof(m,kind)[:4]
    names={norm(name(m,kind)),norm(m.get('original_title' if kind=='movie' else 'original_name',''))}
    return title in names and (not year.isdigit() or not actual.isdigit() or abs(int(year)-int(actual))<=1)
def blocked(row,m=None):
    return row.get('id') in BLOCK_IMDB or norm(row.get('name',''))=='turningred' or (m or {}).get('id') in BLOCK_TMDB
@lru_cache(maxsize=None)
def find(id,kind):
    res=api('find/'+id,external_source='imdb_id')
    return res.get('movie_results' if kind=='movie' else 'tv_results',[])
@lru_cache(maxsize=None)
def detail(kind,mid):return api(('movie' if kind=='movie' else 'tv')+'/'+str(mid),append_to_response='external_ids')
def resolve(row):
    kind=row['type']; id=row.get('id',''); m=None
    if blocked(row):return None,'explicit exclusion'
    supplied=id
    if imdb(id):
        matches=find(id,kind)
        exact=[x for x in matches if same(row,x,kind)]
        if len(exact)==1:m=exact[0]
        elif len(matches)==1 and norm(name(matches[0],kind))==norm(row['name']):m=matches[0]
        elif len(matches)==1 and row.get('status','').startswith(('existing','live')) and dateof(matches[0],kind)[:4]==row['year']:
            # Existing supplied IMDb identity matches type and year. Retain its original display title.
            m=matches[0]
    if m is None:
        mid=str(row.get('tmdb_id','') or '')
        if not mid and str(id).startswith('tmdb:'):mid=str(id).split(':')[-1]
        mid=re.sub(r'\.0+$','',mid)
        if mid.isdigit():
            d=detail(kind,mid)
            if d and same(row,d,kind):m=d
        if m is None:
            res=api('search/'+('movie' if kind=='movie' else 'tv'),query=row['name'],include_adult='false')
            exact=[x for x in res.get('results',[]) if same(row,x,kind)]
            if len(exact)!=1:return None,'unresolved or ambiguous title/year'
            m=exact[0]
        d=detail(kind,m['id'])
        id=d.get('external_ids',{}).get('imdb_id') or d.get('imdb_id')
        if not imdb(id):return None,'TMDB identity has no IMDb ID'
    if blocked({**row,'id':id},m):return None,'explicit exclusion'
    dt=dateof(m,kind)
    if dt and dt>TODAY.isoformat():return None,'future release'
    if m.get('adult'):return None,'adult metadata'
    poster=m.get('poster_path')
    meta={'id':id,'type':kind,'name':row['name'] or name(m,kind),'poster':('https://image.tmdb.org/t/p/w500'+poster if poster else 'https://images.metahub.space/poster/medium/'+id+'/img'),'posterShape':'poster','releaseInfo':dt[:4] or row['year'],'description':m.get('overview','')}
    if m.get('backdrop_path'):meta['background']='https://image.tmdb.org/t/p/w1280'+m['backdrop_path']
    if m.get('vote_average'):meta['imdbRating']=None;meta.pop('imdbRating',None) # TMDB scores must not be labeled IMDb
    return {'meta':meta,'tmdb_id':m['id'],'genres':m.get('genre_ids') or [x['id'] for x in m.get('genres',[])],'score':m.get('vote_average',0),'votes':m.get('vote_count',0),'release_date':dt,'alias':name(m,kind)!=row['name'],'canonical_name':name(m,kind),'old_id':supplied if supplied!=id else None,'popularity':m.get('popularity',0)},None
def load():
    rows={x:[] for x in ORDER}
    for filename in ('movies.csv','tv.csv'):
        with (DATA/filename).open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                cat=r['category']
                rows[cat].append({'name':r['title'],'year':str(r['year'])[:4],'id':r['imdb_id'],'tmdb_id':r.get('tmdb_id',''),'status':r.get('status',''),'rank':int(r.get('proposed_rank') or r.get('draft_rank')),'type':'series' if cat in SERIES else 'movie'})
    for c in json.loads((DATA/'seasonal-newer.json').read_text()):
        rows[c['name']]=[{**r,'status':'live baseline'} for r in c['items']]
    for cat,rs in rows.items():
        rs.sort(key=lambda r:r['rank'])
        assert [r['rank'] for r in rs]==list(range(1,len(rs)+1)),cat+' input rank gaps'
    assert sum(len(rows[c]) for c in ORDER[:3])==596
    assert sum(len(rows[c]) for c in SERIES)==488
    return rows
def preschool_movie(x):
    n=norm(x['meta']['name'])
    return any(n.startswith(p) for p in ('cocomelon','babyshark','baby einstein'.replace(' ',''),'bluesclues','bluesbigcityadventure','peppapig','pawpatrol','sesamestreet','dora the explorer'.replace(' ',''),'littlebabybum','superwhy','wordparty','teletubbies','barney','danieltiger','thomasandfriends','thomasthetankengine','mickeymouseclubhouse','numberblocks','alphablocks','thewiggles','bobthebuilder','tayo','pororo','pinkfong','octonauts','pocoyo'))
def weighted_pick(pool,n,rng,used):
    # Rank-weighted without replacement, favor top fifth but retain variety.
    ranked=[]
    for i,x in enumerate(pool):
        id=x['meta']['id']
        if id in used or preschool_movie(x):continue
        weight=5 if i<math.ceil(len(pool)*.2) else 1.0
        ranked.append((rng.random()**(1/weight),x))
    chosen=[]
    for _,x in sorted(ranked,key=lambda p:p[0],reverse=True):
        id=x['meta']['id']
        if id not in used:
            chosen.append(x);used.add(id)
        if len(chosen)>=n:break
    return chosen
def shuffle(catalogs):
    rng=random.Random('saturday-recess-'+TODAY.isoformat())
    used=set();result=[]
    # Cap seasonal titles across *all* sources, including overlaps.
    christmas={x['meta']['id'] for x in catalogs['Christmas']}
    halloween={x['meta']['id'] for x in catalogs['Halloween']}
    seasonal=christmas|halloween
    quotas={'Christmas':10 if TODAY.month==12 else 5,'Halloween':10 if TODAY.month==10 else 5}
    for c,n in quotas.items():result+=weighted_pick([x for x in catalogs[c] if (c!='Halloween' or x['meta']['id'] not in christmas) and (c!='Christmas' or x['meta']['id'] not in halloween)],n,rng,used)
    for c,n in [('Classic Animated Movies',55),('Modern Animated Movies',60),('Family Favorites',55),('Newer Animated Movies',20)]:
        result+=weighted_pick([x for x in catalogs[c] if x['meta']['id'] not in seasonal],n,rng,used)
    pool=[x for c in ORDER[:4] for x in catalogs[c] if x['meta']['id'] not in seasonal]
    if len(result)<200:result+=weighted_pick(pool,200-len(result),rng,used)
    rng.shuffle(result)
    return result[:200]
def discover(known):
    # Recent, released family animation candidates; only strict matches in the new row.
    # Long-term curated genres receive a separately scored review queue.
    result=[]
    for p in range(1,4):
        d=api('discover/movie',with_genres='16,10751',include_adult='false',sort_by='popularity.desc',primary_release_date_lte=TODAY.isoformat(),primary_release_date_gte=str(TODAY.year-2)+'-01-01',page=p,with_original_language='en',vote_count_gte=50,vote_average_gte=5.5)
        for m in d.get('results',[]):
            if m.get('id') in BLOCK_TMDB or m.get('id') in known:continue
            if not m.get('release_date') or m['release_date']>TODAY.isoformat():continue
            # Require a US subscription/free/ad-supported provider before automatic admission.
            providers=api('movie/'+str(m['id'])+'/watch/providers').get('results',{}).get('US',{})
            if not any(providers.get(k) for k in ('flatrate','free','ads')):continue
            d=detail('movie',m['id'])
            row={'name':m['title'],'year':m['release_date'][:4],'id':d.get('external_ids',{}).get('imdb_id'),'tmdb_id':m['id'],'type':'movie','status':'discovery'}
            if not imdb(row['id']):continue
            x,why=resolve(row)
            if x and 16 in x['genres'] and 10751 in x['genres']:
                result.append(x);known.add(m['id'])
    return sorted(result,key=lambda x:(x['score']*math.log1p(x['votes']),x['release_date']),reverse=True)
# Discovery is deliberately conservative: preserve hand-curated positions.
# Scan the wider inventory automatically, rank independently by category,
# and retain borderline candidates in a review queue rather than guessing.
def catalog_candidates(catalogs):
    known={c:{x['tmdb_id'] for x in rs} for c,rs in catalogs.items()}
    lanes=[
      ('Classic Animated Movies','movie',{'with_genres':'16,10751','primary_release_date_lte':'2000-12-31','vote_count_gte':100,'vote_average_gte':6}),
      ('Modern Animated Movies','movie',{'with_genres':'16,10751','primary_release_date_gte':'2001-01-01','vote_count_gte':200,'vote_average_gte':6}),
      ('Family Favorites','movie',{'with_genres':'10751','without_genres':'16,27,99','vote_count_gte':250,'vote_average_gte':6}),
      ('Saturday Cartoons','series',{'with_genres':'16,10762|10751','without_genres':'10768','vote_count_gte':25,'vote_average_gte':6}),
      ('Superhero Cartoons','series',{'with_genres':'16,10759','vote_count_gte':25,'vote_average_gte':6}),
      ('Live-Action Shows','series',{'with_genres':'10762|10751','without_genres':'16,10764,10763,99','vote_count_gte':30,'vote_average_gte':6}),
      ('PreSchool Shows','series',{'with_genres':'10762','vote_count_gte':10,'vote_average_gte':5.5}),
    ]
    # Holiday relevance is keyword-driven, not inferred from a generic family tag.
    for c,term in [('Christmas','christmas'),('Halloween','halloween')]:
        kw=api('search/keyword',query=term).get('results',[])
        exact=[str(k['id']) for k in kw if k['name'].lower()==term]
        if exact:lanes.append((c,'movie',{'with_genres':'10751','with_keywords':'|'.join(exact),'vote_count_gte':25,'vote_average_gte':5.5}))
    queue=[]
    for cat,kind,criteria in lanes:
        endpoint='movie' if kind=='movie' else 'tv'
        date_key='primary_release_date_lte' if kind=='movie' else 'first_air_date_lte'
        params={date_key:TODAY.isoformat(),'sort_by':'vote_count.desc','include_adult':'false','with_original_language':'en',**criteria}
        seen=set()
        for page in range(1,4):
            for m in api('discover/'+endpoint,**params,page=page).get('results',[]):
                mid=m.get('id');dt=dateof(m,kind)
                if not mid or mid in seen or mid in known[cat] or (kind=='movie' and mid in BLOCK_TMDB) or not dt or dt>TODAY.isoformat():continue
                seen.add(mid)
                title=name(m,kind)
                if not title or norm(title)=='turningred':continue
                if cat in ORDER[:3] and any(mid in known[c] for c in ORDER[:3]):continue
                # The rank score is editorial guidance, not an override of existing ranks.
                votes=m.get('vote_count',0); rating=m.get('vote_average',0)
                score=rating*math.log1p(votes)
                if cat=='Classic Animated Movies':score+=min(2.0,max(0,TODAY.year-int(dt[:4]))/25)
                if cat in ('Saturday Cartoons','Live-Action Shows'):score+=min(1.5,max(0,TODAY.year-int(dt[:4]))/30)
                queue.append({'catalog':cat,'type':kind,'tmdb_id':mid,'title':title,'year':dt[:4],'score':round(score,3),'tmdb_vote_average':rating,'votes':votes,'status':'review required: audience/theme/identity'})
    return sorted(queue,key=lambda x:(ORDER.index(x['catalog']),-x['score'],x['tmdb_id']))
def slug(s):return re.sub(r'[^a-z0-9]+','-',s.lower()).strip('-')
def dump(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
def main():
    rows=load();api('configuration') # validate secret before processing
    tasks=[(cat,r) for cat,rs in rows.items() for r in rs]
    catalogs={x:[] for x in ORDER};audit=[];seen={x:set() for x in ORDER}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for (cat,r),(x,why) in zip(tasks,ex.map(resolve,[r for cat,r in tasks])):
            if x is None:audit.append({'catalog':cat,**r,'reason':why});continue
            id=x['meta']['id']
            if id in seen[cat]:audit.append({'catalog':cat,**r,'reason':'duplicate resolved ID'});continue
            if x['alias']:audit.append({'catalog':cat,**r,'reason':'canonical title differs','resolved_name':x['canonical_name']})
            if x.get('old_id'):audit.append({'catalog':cat,**r,'reason':'identity remapped after exact title/year match','resolved_id':id})
            if cat=='Newer Animated Movies':
                if 16 not in x['genres']:audit.append({'catalog':cat,**r,'reason':'not verified animation'});continue
                # Existing row stays in observed order, but recent releases require streaming availability.
                if x['release_date'][:4]>=str(TODAY.year-1):
                    providers=api('movie/'+str(x['tmdb_id'])+'/watch/providers').get('results',{}).get('US',{})
                    if not any(providers.get(k) for k in ('flatrate','free','ads')):audit.append({'catalog':cat,**r,'reason':'recent release without verified US streaming'});continue
            seen[cat].add(id);catalogs[cat].append(x)
    additions=discover({x['tmdb_id'] for x in catalogs['Newer Animated Movies']})
    for x in additions:
        if x['meta']['id'] not in seen['Newer Animated Movies']:
            catalogs['Newer Animated Movies'].append(x);seen['Newer Animated Movies'].add(x['meta']['id'])
    # Deterministic recency/recognition ranking, not a shuffle. Preserve older seeds for now.
    def newer_score(x):
        try: age=max(0,(TODAY-datetime.date.fromisoformat(x['release_date'])).days)
        except ValueError: age=3650
        return (3.5*math.exp(-age/730)+0.55*math.log1p(x['votes'])+0.2*x['score']+0.18*math.log1p(x['popularity']),x['release_date'],x['meta']['id'])
    catalogs['Newer Animated Movies'].sort(key=newer_score,reverse=True)
    catalogs['Daily Shuffle']=shuffle(catalogs)
    assert len(catalogs['Daily Shuffle'])==200,'insufficient shuffle pool'
    assert not any(preschool_movie(x) for x in catalogs['Daily Shuffle'])
    for c in ('Christmas','Halloween'):
        seasonal={x['meta']['id'] for x in catalogs[c]}
        assert sum(x['meta']['id'] in seasonal for x in catalogs['Daily Shuffle']) <= (10 if (c=='Christmas' and TODAY.month==12) or (c=='Halloween' and TODAY.month==10) else 5)
    for cat,rs in catalogs.items():
        ids=[x['meta']['id'] for x in rs]
        assert len(ids)==len(set(ids))
        assert not set(ids)&BLOCK_IMDB
        assert all(x['meta']['type']==('series' if cat in SERIES else 'movie') for x in rs)
    for cat in ('Modern Animated Movies','Halloween'):
        for id in ('tt0837562','tt2510894','tt5220122','tt9848626'):
            if id not in seen[cat]:audit.append({'catalog':cat,'id':id,'reason':'protected crossover needs resolution'})
    for cat in ('Family Favorites','Halloween'):
        for id in ('tt0267913','tt0331632'):
            if id not in seen[cat]:audit.append({'catalog':cat,'id':id,'reason':'protected crossover needs resolution'})
    queue=catalog_candidates(catalogs)
    dump(OUT/'discovery-review.json',queue)
    entries=[];root=OUT/'test'
    for cat in ORDER:
        kind='series' if cat in SERIES else 'movie'
        catalog_id=slug(cat);metas=[x['meta'] for x in catalogs[cat]]
        entries.append({'type':kind,'id':catalog_id,'name':cat,'extra':[{'name':'skip','isRequired':False}]})
        dest=root/'catalog'/kind/catalog_id
        dump(dest.parent/(catalog_id+'.json'),{'metas':metas[:100]})
        for skip in range(0,len(metas)+100,100):dump(dest/('skip='+str(skip)+'.json'),{'metas':metas[skip:skip+100]})
        dump(OUT/'review'/ (catalog_id+'.json'),{'metas':metas})
    dump(root/'manifest.json',{'id':'com.kevin.saturdayrecess.test','version':'1.0.1','name':'Saturday Recess TEST','description':'Reviewed family movie and television catalogs','types':['movie','series'],'resources':['catalog'],'catalogs':entries,'idPrefixes':['tt']})
    report={'date':TODAY.isoformat(),'input_counts':{k:len(v) for k,v in rows.items()},'output_counts':{k:len(v) for k,v in catalogs.items()},'audit_reasons':dict(Counter(x['reason'] for x in audit)),'discovery_count':len(additions),'curated_discovery_candidates':len(queue),'notes':['Test build only. Curated ranking order retained among resolved items; Newer Animated uses deterministic recency and recognition. Unresolved items are held, not removed from source.','Curated category discovery runs automatically with scored review queues; only recent animation is auto-admitted until curated audience/theme checks are approved.','No IMDb ratings synthesized from TMDB scores.']}
    dump(OUT/'audit.json',audit);dump(OUT/'report.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
