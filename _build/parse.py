#!/usr/bin/env python3
"""Parse saved raw topic HTML into structured JSON (one object per topic)."""
import re, os, json, html, glob, datetime
ROOT=os.environ.get('MIRROR_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW=os.environ.get('RAW_DIR', os.path.join(ROOT, 'raw'))
OUT=os.environ.get('DATA_DIR', os.path.join(ROOT, 'data'))
os.makedirs(OUT, exist_ok=True)

def find_div_block(h, start_marker):
    """Return the inner HTML of the div starting at start_marker, tracking nesting."""
    i = h.find(start_marker)
    if i < 0: return None
    j = h.find('>', i) + 1
    depth = 1
    pos = j
    for m in re.finditer(r'<(/?)div\b[^>]*>', h[j:]):
        if m.group(1) == '':
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return h[j:j+m.start()]
        pos = j + m.end()
    return h[j:j+20000]

def strip_tags(s):
    s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'</(p|div|li|h[1-6])>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    return html.unescape(s)

def clean_text(s):
    lines = [re.sub(r'[ \t\u00a0]+', ' ', l).strip() for l in s.split('\n')]
    out = []
    for l in lines:
        if l or (out and out[-1]):
            out.append(l)
    return '\n'.join(out).strip()

def parse(path):
    h = open(path, encoding='utf8', errors='ignore').read()
    tid = int(re.search(r't(\d+)\.html$', path).group(1))
    out = {'id': tid}
    m = re.search(r'rel="canonical" href="([^"]+)"', h)
    out['canonical'] = html.unescape(m.group(1)) if m else None
    m = re.search(r'<h2 class="topic-title">.*?<a [^>]*>(.*?)</a>', h, re.S)
    out['title'] = clean_text(html.unescape(re.sub(r'<[^>]+>', '', m.group(1)))).replace('\n', ' ') if m else None
    if not out['title']:
        m = re.search(r'<title>(.*?)</title>', h, re.S)
        out['title'] = clean_text(m.group(1)) if m else None
    # breadcrumb: category + section
    m = re.search(r'<div class="pathname-box">(.*?)</div>', h, re.S)
    if m:
        crumbs = re.findall(r'<a[^>]+href="(/(?:c|f)\d+-[^"]*)"[^>]*>\s*<span>(.*?)</span>', m.group(1), re.S)
        out['breadcrumb'] = [{'href': c[0], 'name': clean_text(html.unescape(c[1]))} for c in crumbs]
        for c in out['breadcrumb']:
            if re.match(r'/f\d+-', c['href']):
                out['section_id'] = int(re.match(r'/f(\d+)-', c['href']).group(1))
                out['section_name'] = c['name']
                out['section_url'] = 'https://mixr.yoo7.com' + c['href']
            elif re.match(r'/c\d+-', c['href']):
                out['category_name'] = c['name']
    m = re.search(r'<meta name="description" content="([^"]*)"', h)
    out['meta_description'] = html.unescape(m.group(1)) if m else None
    m = re.search(r'<p class="author">(.*?)</p>', h, re.S)
    if m:
        a = strip_tags(m.group(1))
        out['author_line'] = clean_text(a).replace('\n', ' ')
        am = re.search(r'من طرف\s*(.*?)\s*(?:في|اليوم|أمس|امس|اليوم في|أمس في|امس في)\s*(.*)$', out['author_line'])
        out['author'] = clean_text(re.sub(r'<[^>]+>', '', re.search(r'<strong>(.*?)</strong>', m.group(1)).group(1))) if re.search(r'<strong>(.*?)</strong>', m.group(1)) else None
        out['posted_relative'] = out['author_line']
    body = find_div_block(h, '<div class="content clearfix">')
    if body:
        # cut trailing member-profile noise if it leaked in
        for cut in ['معلومات العضو', 'إحصائية العضو']:
            k = body.find(cut)
            if k > 0: body = body[:k]
        body = re.sub(r'<script.*?</script>', '', body, flags=re.S)
        body = re.sub(r'<div style="display:\s*none.*?</div>', '', body, flags=re.S)
        out['body_html'] = body.strip()
        txt = clean_text(strip_tags(body))
        out['body_text'] = txt
        # form fields
        fields = {}
        labels = ['العنوان', 'التقييم', 'البلد', 'النوع', 'عدد الحلقات', 'الملصق', 'لماذا أرشحه',
                  'القصة (بدون حرق)', 'التعليقات', 'قبل ما تبدأ', 'شوف كمان', 'سؤال واحد', 'اكتب ردك', 'مواضيع قريبة']
        lines = [l for l in txt.split('\n')]
        for lab in labels:
            for i, l in enumerate(lines):
                if l.startswith(lab + ':'):
                    fields[lab] = l[len(lab) + 1:].strip()
                    break
        out['fields'] = fields
        m = re.search(r'التاريخ:\s*([0-9]{1,2}[./][0-9]{1,2}[./][0-9]{4})', txt)
        out['topic_date'] = m.group(1) if m else None
        imgs = re.findall(r'<img[^>]+src="([^"]+)"', body)
        big = [u for u in imgs if 'servimg' in u and 'form-' not in u and 'admin-' not in u and 'foun' not in u]
        out['images'] = big
        out['poster'] = big[0] if big else None
        links = re.findall(r'<a[^>]+href="(https://(?:servimg\.com|i\.servimg\.com)/[^"]+)"', body)
        out['poster_link'] = links[0] if links else None
    return out

if __name__ == '__main__':
    n = 0
    for p in sorted(glob.glob(os.path.join(RAW, 't*.html'))):
        d = parse(p)
        json.dump(d, open(os.path.join(OUT, 't%d.json' % d['id']), 'w'), ensure_ascii=False, indent=1)
        n += 1
    print('parsed', n, 'files')
