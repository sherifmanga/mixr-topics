#!/usr/bin/env python3
"""Reads the live topic list from mixr.yoo7.com and rewrites index.html. Run: python3 build.py (safe to repeat; only rewrites the file when the topic list changed)"""
import time, re, urllib.request, html, datetime
from concurrent.futures import ThreadPoolExecutor
BASE = 'https://mixr.yoo7.com'
TODAY = datetime.date.today().isoformat()
SELF = 'https://sherifmanga.github.io/mixr-topics/'
UA = {'User-Agent': 'Mozilla/5.0'}
def get(u):
    for k in range(5):
        try:
            return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25).read().decode('utf8', 'ignore')
        except Exception:
            time.sleep(1.5 * (k + 1))
    return ''
def clean(s): return html.unescape(re.sub('<[^>]+>', '', s)).strip()
home = get(BASE + '/')
forums = {}
for m in re.finditer(r'<a[^>]+href="(/f(\d+)-[^"]*)"[^>]*>(.*?)</a>', home, re.S):
    t = clean(m.group(3))
    if t and m.group(2) not in forums:
        forums[m.group(2)] = (m.group(1), t)
if not forums: raise SystemExit('could not read forum sections')
topics = {}
for fid, (path, name) in forums.items():
    start = 0
    while start <= 1000:
        u = BASE + (path if start == 0 else re.sub(r'^/f%s-' % fid, '/f%sp%d-' % (fid, start), path))
        h = get(u)
        found = 0
        for m in re.finditer(r'<a[^>]*class="topictitle"[^>]*>', h):
            a = m.group(0); end = h.find('</a>', m.end())
            hr = re.search(r'href="(/t(\d+)-[^"#?]*)"', a)
            if not hr: continue
            found += 1
            topics.setdefault(hr.group(2), (fid, hr.group(1), clean(h[m.end():end])))
        if not found: break
        start += 25
def desc(item):
    i, v = item
    m = None
    for k in range(4):
        h = get(BASE + v[1])
        m = re.search(r'<meta name="description" content="([^"]*)"', h)
        if m: break
        time.sleep(1.5 * (k + 1))
    d = html.unescape(m.group(1)).strip() if m else ''
    return i, d
with ThreadPoolExecutor(3) as ex:
    descs = dict(ex.map(desc, list(topics.items())))
# a line shared by many topics is a site default, not the topic's own text: drop it
from collections import Counter
cnt = Counter(descs.values())
for i, d in list(descs.items()):
    if len(d) < 25 or cnt[d] > 1:
        descs[i] = ''
def title(t):
    t = re.sub(r'^\s*\[[^\]]*\]\s*', '', t)
    return t
def esc(s): return html.escape(s, quote=True)
order = sorted(forums, key=int)
body = []
for fid in order:
    items = sorted([(int(i), v) for i, v in topics.items() if v[0] == fid], reverse=True)
    if not items: continue
    body.append('<section><h2><a href="%s%s">%s</a> <span>%d</span></h2><ul>' % (BASE, forums[fid][0], esc(forums[fid][1]), len(items)))
    for i, v in items:
        d = descs.get(str(i), '')
        body.append('<li><a href="%s%s">%s</a>%s</li>' % (BASE, v[1], esc(title(v[2])), ('<p>%s</p>' % esc(d)) if d else ''))
    body.append('</ul></section>')
n = len(topics)
def render(d):
    return '''<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>فهرس مواضيع منتدى ميكسر | ترشيحات مسلسلات وأنمي ودراما كورية حسب منصتك وذوقك</title>
<meta name="description" content="فهرس كامل بكل مواضيع منتدى ميكسر: ترشيحات مسلسلات أمريكية وكورية وآسيوية وأنمي مرتبة حسب المنصة والنوع، مع سطر تعريفي لكل موضوع وروابط مباشرة للمنتدى.">
<link rel="canonical" href="%(self)s">
<style>
:root{--g:#c9a24a;--t:#2bb3a6;--bg:#14110f;--c:#1d1916;--tx:#efe7d8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:17px/1.7 Tahoma,"Segoe UI",Arial,sans-serif}
header{padding:34px 18px 22px;text-align:center;border-bottom:2px solid var(--g);background:linear-gradient(#211b14,var(--bg))}
h1{margin:0 0 6px;font-size:2rem;color:var(--g)}header p{margin:0 auto;max-width:640px;color:#cfc6b4}
.go{display:inline-block;margin:18px 0 4px;padding:13px 44px;border-radius:10px;background:#16202c;color:#e8c766;border:1px solid #c9a227;box-shadow:inset 0 0 0 1px rgba(201,162,39,.18);text-decoration:none;font-weight:700;font-size:1.12rem;letter-spacing:.2px}.go:hover,.go:focus{background:#1f2c3a;color:#f2d888;border-color:#e8c766}
main{max-width:900px;margin:0 auto;padding:18px}
section{background:var(--c);border:1px solid #2d2721;border-radius:12px;margin:16px 0;padding:6px 18px 12px}
h2{font-size:1.2rem;margin:10px 0;color:var(--g)}h2 a{color:inherit;text-decoration:none}h2 span{font-size:.8rem;background:#2d2721;border-radius:10px;padding:1px 9px;color:var(--t);margin-right:6px}
ul{list-style:none;margin:0;padding:0}li{padding:7px 0;border-top:1px dotted #3a332b}li:first-child{border:0}
li p{margin:2px 0 0;font-size:.88rem;line-height:1.6;color:#a89f8d}li a{color:var(--tx);text-decoration:none}li a:hover,li a:focus{color:var(--t);text-decoration:underline}
footer{text-align:center;padding:22px;color:#8d8576;font-size:.85rem}footer a{color:var(--t)}
</style></head><body>
<header><h1>فهرس مواضيع منتدى ميكسر</h1><p>خلطة المشاهدة الصح: ترشيحات مسلسلات وأنمي ودراما كورية وآسيوية حسب منصتك وذوقك، بالعربي.</p>
<a class="go" href="%(base)s/">ادخل المنتدى</a></header>
<main><p>%(n)d موضوع في %(s)d قسم، الأحدث أولا.</p>
%(body)s
</main>
<footer>آخر تحديث للفهرس: %(d)s · <a href="%(base)s/">mixr.yoo7.com</a></footer>
</body></html>''' % dict(d=d, base=BASE, self=SELF, n=n, s=len([1 for f in order if any(v[0]==f for v in topics.values())]), body='\n'.join(body))
import os
old = open('index.html', encoding='utf8').read() if os.path.exists('index.html') else ''
m = re.search(r'آخر تحديث للفهرس: (\d{4}-\d{2}-\d{2})', old)
# keep the old date unless something else changed, so repeat runs change nothing
if m and render(m.group(1)) + '\n' == old:
    print('no change, topics linked:', n)
else:
    open('index.html', 'w', encoding='utf8').write(render(TODAY) + '\n')
    print('index.html updated, topics linked:', n)
