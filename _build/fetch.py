#!/usr/bin/env python3
"""Fetch forum topic pages one at a time, slowly, and store raw HTML. Stops on anything unusual."""
import json, os, re, sys, time, urllib.request, urllib.error, datetime
BASE='https://mixr.yoo7.com'
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
GAP=25
ROOT=os.environ.get('MIRROR_ROOT','/tmp/mirror')
RAW=os.path.join(ROOT,'raw')
os.makedirs(RAW, exist_ok=True)
TOPICS_FILE=os.environ.get('TOPICS_FILE', os.path.join(ROOT,'topics.json'))
topics=json.load(open(TOPICS_FILE, encoding='utf8'))
def get(url):
    req=urllib.request.Request(url, headers={'User-Agent':UA,'Accept-Language':'ar,en;q=0.9','Accept':'text/html'})
    with urllib.request.urlopen(req, timeout=30) as r:
        code=r.getcode(); data=r.read()
        return code, data, dict(r.headers), r.geturl()
def main(ids):
    for i, tid in enumerate(ids):
        path=os.path.join(RAW,'t%s.html'%tid)
        if tid != 354 and os.path.exists(path) and os.path.getsize(path)>5000:
            print('skip (have)', tid); continue
        url=topics[str(tid)]['url']
        try:
            code,data,hdr,final_url=get(url)
        except urllib.error.HTTPError as e:
            print('STOP http error', tid, e.code); return 2
        except Exception as e:
            print('STOP error', tid, repr(e)[:120]); return 2
        txt=data.decode('utf8','ignore')
        size=len(data)
        if not final_url.startswith(BASE + '/t%s-' % tid):
            print('STOP unexpected final URL for', tid); return 3
        print(tid, 'code',code,'bytes',size, 'len_text',len(txt), flush=True)
        if code!=200 or size<8000 or 'topic-title' not in txt or 'content clearfix' not in txt:
            print('STOP unusual response for', tid, 'code',code,'bytes',size); 
            open(os.path.join(RAW,'STOP_%s.html'%tid),'wb').write(data)
            return 3
        open(path,'wb').write(data)
        if i < len(ids)-1:
            time.sleep(GAP)
    return 0
if __name__=='__main__':
    ids=[int(x) for x in sys.argv[1:]]
    sys.exit(main(ids))
