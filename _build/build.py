#!/usr/bin/env python3
"""Turn parsed forum topics into contract JSON + mirror HTML pages, index and sitemap."""
import re, os, json, html, glob, hashlib, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

ROOT = os.environ.get('MIRROR_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get('DATA_DIR', os.path.join(ROOT, 'data'))
OUT = os.environ.get('OUTPUT_DIR', os.path.join(ROOT, 'repo'))
BASELINE_ROOT = os.environ.get('BASELINE_ROOT', ROOT)
_TPL_CANDIDATES = [os.path.join(ROOT, '_build', 'topic-template.html')]
_TPL = next((p for p in _TPL_CANDIDATES if os.path.exists(p)), None)
if not _TPL:
    raise SystemExit('template not found: expected _build/topic-template.html')
TEMPLATE = open(_TPL, encoding='utf8').read()
MIRROR = 'https://sherifmanga.github.io/mixr-topics/'
SEO_FILE = os.path.join(ROOT, '_build', 'seo.json')
try:
    SEO_OVERRIDES = json.load(open(SEO_FILE, encoding='utf8'))
except Exception:
    SEO_OVERRIDES = {}
SEO_OVERRIDES = {str(k).lstrip('t'): v for k, v in SEO_OVERRIDES.items() if str(v).strip()}
ADD_OG = True
HEADINGS = {'نموذج الترشيح', 'القصة (بدون حرق)', 'التعليقات', 'شوف كمان', 'سؤال واحد', 'اكتب ردك', 'مواضيع قريبة'}
LABELS = ['العنوان', 'التقييم', 'البلد', 'النوع', 'عدد الحلقات', 'الملصق', 'لماذا أرشحه']

def txt(s):
    s = re.sub(r'<[^>]+>', '', s)
    return re.sub(r'\s+', ' ', html.unescape(s)).strip()

def is_block(s):
    t = s.strip()
    return t.startswith(('<div', '<p', '<table', '<blockquote', '<ul', '<figure'))

def as_blocks(chunks):
    out = []
    for c in chunks:
        c = c.strip()
        if not c:
            continue
        out.append(c if is_block(c) else '<p>' + c + '</p>')
    return '\n'.join(out)

def split_body(body_html):
    s = re.sub(r'<a\b[^>]*>\s*<img[^>]*form-[^>]*>\s*</a>', '', body_html)
    s = re.sub(r'<div style="display:\s*none[^>]*>.*?</div>', '', s, flags=re.S)
    return [p.strip() for p in re.split(r'<br\s*/?>', s, flags=re.I)]

def parse_body(body_html):
    out = {'intro': [], 'story': [], 'comments': [], 'seealso': [], 'question': [], 'related': [],
           'fields': {}, 'date': None, 'poster': None}
    section = 'header'
    for chunk in split_body(body_html):
        t = txt(chunk)
        if not t and '<img' not in chunk:
            continue
        if t in HEADINGS:
            section = t
            continue
        m = re.match(r'^(%s)\s*:\s*(.*)$' % '|'.join(re.escape(l) for l in LABELS), t, re.S)
        if m and section in ('نموذج الترشيح', 'header'):
            out['fields'][m.group(1)] = m.group(2).strip()
            continue
        if section == 'header':
            if t.startswith('التاريخ:'):
                out['date'] = t.split(':', 1)[1].strip()
                continue
            im = re.search(r'<img[^>]+src="([^"]+)"[^>]*>', chunk)
            if im and not out['poster']:
                style = re.search(r'style="([^"]*)"', chunk)
                w = re.search(r'width:\s*(\d+)px', style.group(1)) if style else None
                h = re.search(r'height:\s*(\d+)px', style.group(1)) if style else None
                link = re.search(r'<a[^>]+href="([^"]+)"', chunk)
                out['poster'] = {'url': im.group(1), 'width': int(w.group(1)) if w else None,
                                 'height': int(h.group(1)) if h else None,
                                 'link': link.group(1) if link else None}
                continue
            if t:
                out['intro'].append(chunk)
        elif section == 'القصة (بدون حرق)':
            out['story'].append(chunk)
        elif section == 'التعليقات':
            out['comments'].append(chunk)
        elif section == 'شوف كمان':
            out['seealso'].append(chunk)
        elif section == 'سؤال واحد':
            out['question'].append(chunk)
        elif section == 'مواضيع قريبة':
            out['related'].append(chunk)
    return out

def work_and_year(field_title, topic_title):
    name = re.sub(r'^\s*\[[^\]]*\]\s*', '', field_title or topic_title or '')
    name = re.sub(r'^\s*مسلسل\s+', '', name)
    year = None
    m = re.search(r'\((\d{4})', name)
    if m:
        year = int(m.group(1))
    work = re.split(r'\s*\(', name)[0].strip(' ،|')
    return work, year

def esc(s):
    return html.escape(s or '', quote=True)

ASCII_DIGITS = set('0123456789')
ARABIC_DIGITS = set('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹')
ARABIC_TO_ASCII = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
ASCII_TO_ARABIC = str.maketrans('0123456789', '٠١٢٣٤٥٦٧٨٩')

def normalize_mixed_title_digits(title):
    """Fix only numeric runs that mix Latin and Arabic digits, by the title's majority."""
    runs = list(re.finditer(r'[0-9٠-٩۰-۹]+', title or ''))
    mixed = [m for m in runs
             if any(c in ASCII_DIGITS for c in m.group())
             and any(c in ARABIC_DIGITS for c in m.group())]
    if not mixed:
        return title
    ascii_count = sum(c in ASCII_DIGITS for c in title)
    arabic_count = sum(c in ARABIC_DIGITS for c in title)
    if ascii_count == arabic_count:
        raise SystemExit('REFUSED: mixed numeral run has no dominant digit system; review title before publishing')
    translation = ARABIC_TO_ASCII if ascii_count > arabic_count else ASCII_TO_ARABIC
    result = title
    for match in reversed(mixed):
        result = result[:match.start()] + match.group().translate(translation) + result[match.end():]
    return result

class IndexBodySanitizer(HTMLParser):
    """Keep only the simple text and forum-topic links used by the master index."""
    ALLOWED = {'div', 'strong', 'br', 'a'}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
    def handle_starttag(self, tag, attrs):
        if tag not in self.ALLOWED:
            return
        emit = True
        if tag == 'a':
            href = dict(attrs).get('href', '')
            u = urlsplit(href)
            emit = (u.scheme == 'https' and u.netloc == 'mixr.yoo7.com'
                    and re.fullmatch(r'/t\d+-[A-Za-z0-9%._~-]+', u.path or '') is not None
                    and not u.query and not u.fragment)
            if emit:
                self.parts.append('<a href="%s">' % esc(href))
        elif tag == 'br':
            self.parts.append('<br>')
        else:
            self.parts.append('<%s>' % tag)
        if tag != 'br':
            self.stack.append((tag, emit))
    def handle_endtag(self, tag):
        if tag not in self.ALLOWED or tag == 'br':
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                closing = self.stack[i:]
                del self.stack[i:]
                for name, emit in reversed(closing):
                    if emit:
                        self.parts.append('</%s>' % name)
                break
    def handle_data(self, data):
        self.parts.append(esc(data))
    def get_html(self):
        for name, emit in reversed(self.stack):
            if emit:
                self.parts.append('</%s>' % name)
        self.stack.clear()
        return ''.join(self.parts)

def render_master_index(d):
    """Render the forum's changing master index without treating it as a show recommendation."""
    canonical = d.get('canonical') or ''
    if not re.match(r'^https://mixr\.yoo7\.com/t354-', canonical):
        raise SystemExit('REFUSED: t354 has a missing or mismatched canonical')
    body_text = d.get('body_text') or ''
    updated = re.search(r'آخر تحديث:\s*([0-9]{1,2}[./][0-9]{1,2}[./][0-9]{4})', body_text)
    if not updated:
        raise SystemExit('REFUSED: t354 is missing its source update date')
    sanitizer = IndexBodySanitizer()
    sanitizer.feed(d.get('body_html') or '')
    body = sanitizer.get_html()
    desc = SEO_OVERRIDES.get('354', '').strip() or 'فهرس منتدى ميكسر: كل مواضيع المنتدى مرتبة حسب الأقسام، مع اسم العمل وسنته ورقم الموضوع ورابطه الأصلي.'
    title = d.get('title') or ''
    json_ld = json.dumps({'@context': 'https://schema.org', '@type': 'CollectionPage',
                          'name': title, 'inLanguage': 'ar', 'url': canonical,
                          'description': desc}, ensure_ascii=False, indent=2)
    return '\n'.join([
        '<!doctype html>', '<html lang="ar" dir="rtl">', '<head>',
        '<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>%s</title>' % esc(title),
        '<meta name="description" content="%s">' % esc(desc),
        '<meta property="og:description" content="%s">' % esc(desc),
        '<link rel="canonical" href="%s">' % esc(canonical),
        '<link rel="stylesheet" href="assets/style.css">',
        '<script type="application/ld+json">%s</script>' % json_ld,
        '</head>', '<body>', '<header class="site"><a href="index.html">مرآة منتدى ميكسر</a></header>',
        '<main><article>', '<h1>%s</h1>' % esc(title),
        '<p class="meta"><span>%s</span> · <span>آخر تحديث: %s</span></p>' % (esc(d.get('section_name')), esc(updated.group(1))),
        '<section class="forum-index">%s</section>' % body,
        '</article>', '<p class="original"><a href="%s">الموضوع الأصلي على المنتدى</a></p>' % esc(canonical),
        '</main>', '<footer class="site"><p>نصوص منشورة أصلًا في منتدى ميكسر. الصفحة دي نسخة للقراءة والاقتباس.</p></footer>',
        '</body>', '</html>', ''])

def render(d):
    t = d['_parsed']
    topic_title = d['title']
    f = t['fields']
    work, year = work_and_year(f.get('العنوان'), topic_title)
    poster = t['poster'] or {'url': '', 'width': None, 'height': None}
    intro_html = as_blocks(t['intro'])
    story_html = as_blocks(t['story'])
    comments_html = ('<blockquote>\n' + as_blocks(t['comments']) + '\n</blockquote>') if t['comments'] else ''
    question = ' '.join(txt(c) for c in t['question']).strip()
    see_also_html = ''
    if t['seealso']:
        chunk = t['seealso'][0]
        a = re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', chunk, re.S)
        if a:
            rest = txt(re.sub(r'<a[^>]*>.*?</a>', '', chunk, flags=re.S)).strip(' —-')
            see_also_html = '<a href="%s">%s</a>' % (esc(html.unescape(a.group(1))), txt(a.group(2)))
            if rest:
                see_also_html += ' — ' + esc(rest)
    related_items = []
    for chunk in t['related']:
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', chunk, re.S):
            related_items.append('<li><a href="%s">%s</a></li>' % (esc(html.unescape(m.group(1))), txt(m.group(2))))
    trailer_html = ''
    yt = re.search(r'(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{6,})', d.get('body_html') or '')
    if yt:
        trailer_html = '<p><a class="trailer" href="https://www.youtube.com/watch?v=%s">الإعلان على يوتيوب</a></p>' % yt.group(1)
    # seo: two lines naming the work, the year, the story and the rating
    intro_plain = ' '.join(txt(c) for c in t['intro']).strip()
    sentences = re.split(r'(?<=[.!؟])\s+', intro_plain)
    story = ' '.join(sentences[:2]).strip()
    if len(story) > 240:
        story = story[:240].rsplit(' ', 1)[0] + '…'
    head = 'قصة مسلسل %s' % work + ((' (%d)' % year) if year else '')
    tail_bits = []
    ep = f.get('عدد الحلقات') or ''
    if ep:
        tail_bits.append(ep)
    rt = f.get('التقييم') or ''
    if rt:
        tail_bits.append('تقييم ' + rt)
    seo = head + ': ' + story + ((' ' + '، '.join(tail_bits) + '.') if tail_bits else '')
    seo = re.sub(r'\s+', ' ', seo).strip()
    override = SEO_OVERRIDES.get(str(d['id']))
    if override:
        seo = override.strip()
    json_ld = json.dumps({'@context': 'https://schema.org', '@type': 'TVSeries', 'name': work,
                          'inLanguage': 'ar', 'url': d['canonical_url'], 'description': seo},
                         ensure_ascii=False, indent=2)
    if year:
        json_ld = json_ld.replace('"@type": "TVSeries"', '"@type": "TVSeries",\n  "datePublished": "%d"' % year, 1)
    repl = {
        '{{TITLE}}': esc(topic_title), '{{SEO_DESCRIPTION}}': esc(seo),
        '{{CANONICAL_URL}}': esc(d['canonical_url']), '{{SLUG}}': esc(d['slug']),
        '{{PUBLISHED_AT}}': esc(t['date']), '{{SECTION_NAME}}': esc(d.get('section_name')),
        '{{RATING_LINE}}': esc(f.get('التقييم', '')), '{{POSTER_URL}}': esc(poster['url']),
        '{{POSTER_ALT}}': esc('بوستر ' + work), '{{POSTER_WIDTH}}': str(poster['width'] or ''),
        '{{POSTER_HEIGHT}}': str(poster['height'] or ''), '{{INTRO_HTML}}': intro_html,
        '{{JSON_LD}}': json_ld, '{{FACT_TITLE}}': esc(f.get('العنوان')), '{{FACT_RATING}}': esc(f.get('التقييم')),
        '{{FACT_COUNTRY}}': esc(f.get('البلد')), '{{FACT_GENRE}}': esc(f.get('النوع')),
        '{{FACT_EPISODES}}': esc(f.get('عدد الحلقات')), '{{FACT_WHY}}': esc(f.get('لماذا أرشحه')),
        '{{TRAILER_HTML}}': trailer_html, '{{STORY_HTML}}': story_html,
        '{{COMMENTS_HTML}}': comments_html, '{{SEE_ALSO_HTML}}': see_also_html,
        '{{QUESTION}}': esc(question), '{{RELATED_HTML}}': '\n        '.join(related_items),
    }
    page = TEMPLATE
    for k, v in repl.items():
        page = page.replace(k, v)
    if ADD_OG or override:
        og = '<meta property="og:description" content="%s">' % esc(seo)
        if 'og:description' not in page:
            page = page.replace('<link rel="canonical"', og + '\n<link rel="canonical"', 1)
    return re.sub(r'^<!--.*?-->\s*', '', page, flags=re.S)

def published_baseline(path, sitemap_dates, section_order):
    """Read an already-published mirror page without rewriting it."""
    raw = open(path, encoding='utf8', errors='replace').read()
    tid = int(re.search(r't(\d+)\.html$', path).group(1))
    def one(pattern):
        m = re.search(pattern, raw, re.S | re.I)
        return html.unescape(m.group(1)).strip() if m else ''
    title = one(r'<h1\b[^>]*>(.*?)</h1>')
    title = txt(title)
    description = one(r'<meta\s+name="description"\s+content="([^"]*)"')
    canonical = one(r'<link\s+rel="canonical"\s+href="([^"]*)"')
    meta = re.search(r'<p\s+class="meta"[^>]*>(.*?)</p>', raw, re.S | re.I)
    spans = re.findall(r'<span[^>]*>(.*?)</span>', meta.group(1), re.S | re.I) if meta else []
    spans = [txt(x) for x in spans]
    section = spans[0] if len(spans) > 0 else ''
    date = re.sub(r'^نُشر في\s*', '', spans[1]) if len(spans) > 1 else ''
    rating = spans[2] if len(spans) > 2 else ''
    poster_match = re.search(r'<figure\s+class="poster"[^>]*>.*?<img\b([^>]*)>', raw, re.S | re.I)
    poster_attrs = poster_match.group(1) if poster_match else ''
    poster_url = one(r'<figure\s+class="poster"[^>]*>.*?<img\b[^>]*\bsrc="([^"]*)"')
    fields = {}
    for th, td in re.findall(r'<tr>\s*<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>\s*</tr>', raw, re.S | re.I):
        fields[txt(th)] = txt(td)
    required = {'title': title, 'description': description, 'canonical': canonical, 'section': section}
    missing = [k for k, v in required.items() if not v]
    if tid == 354:
        if missing or len(spans) < 2:
            raise SystemExit('baseline master index t354 lacks required metadata')
    elif missing or not poster_match or len(spans) < 3 or len(fields) < 6:
        raise SystemExit('baseline page %s lacks fields: %s' % (tid, ','.join(missing or ['poster/meta spans/facts table'])))
    dm = re.match(r'(\d{1,2})[./](\d{1,2})[./](\d{4})', date)
    iso_date = ('%s-%02d-%02d' % (dm.group(3), int(dm.group(2)), int(dm.group(1)))) if dm else None
    width = re.search(r'\bwidth="(\d+)"', poster_attrs)
    height = re.search(r'\bheight="(\d+)"', poster_attrs)
    return {'id': tid, 'title': title, 'meta_description': description,
            'canonical': canonical, 'section_name': section,
            'section_order': section_order.get(section, 999), 'topic_date': date,
            'iso_date': sitemap_dates.get(tid) or iso_date, 'rating': rating,
            'poster': poster_url, 'poster_width': int(width.group(1)) if width else None,
            'poster_height': int(height.group(1)) if height else None, 'fields': fields}

def existing_sitemap_dates(root):
    path = os.path.join(root, 'sitemap.xml')
    result = {}
    if not os.path.exists(path):
        raise SystemExit('baseline sitemap.xml missing')
    raw = open(path, encoding='utf8').read()
    for block in re.findall(r'<url>(.*?)</url>', raw, re.S):
        loc = re.search(r'<loc>[^<]*?/t(\d+)\.html</loc>', block)
        last = re.search(r'<lastmod>(\d{4}-\d{2}-\d{2})</lastmod>', block)
        if loc and last:
            result[int(loc.group(1))] = last.group(1)
    return result

def existing_section_order(root):
    path = os.path.join(root, 'index.html')
    if not os.path.exists(path):
        raise SystemExit('baseline index.html missing')
    raw = open(path, encoding='utf8').read()
    names = [txt(x) for x in re.findall(r'<h2[^>]*>(.*?)</h2>', raw, re.S | re.I)]
    return {name: i for i, name in enumerate(names)}

def main(ids=None):
    os.makedirs(OUT, exist_ok=True)
    root = BASELINE_ROOT
    os.makedirs(os.path.join(OUT, 'assets'), exist_ok=True)
    order = existing_section_order(root)
    sitemap_dates = existing_sitemap_dates(root)
    baseline = []
    for p in sorted(glob.glob(os.path.join(root, 't*.html'))):
        if re.fullmatch(r't\d+\.html', os.path.basename(p)):
            baseline.append(published_baseline(p, sitemap_dates, order))
    baseline_ids = {x['id'] for x in baseline}
    index_raw = open(os.path.join(root, 'index.html'), encoding='utf8').read()
    index_ids = {int(x) for x in re.findall(r'href="t(\d+)\.html"', index_raw)}
    sitemap_raw = open(os.path.join(root, 'sitemap.xml'), encoding='utf8').read()
    sitemap_ids = {int(x) for x in re.findall(r'/t(\d+)\.html', sitemap_raw)}
    if baseline_ids != index_ids or baseline_ids != sitemap_ids:
        raise SystemExit('published baseline page/index/sitemap IDs do not match')
    base_ids = baseline_ids
    if len(base_ids) != len(baseline):
        raise SystemExit('duplicate topic IDs in published baseline')
    generated = []
    for p in sorted(glob.glob(os.path.join(DATA, 't*.json'))):
        d = json.load(open(p, encoding='utf8'))
        tid = int(d['id'])
        if ids and tid not in ids:
            continue
        if tid in base_ids and tid != 354:
            raise SystemExit('REFUSED: refusing to overwrite existing published page t%d.html' % tid)
        canon = d.get('canonical')
        if not canon or not canon.startswith('https://mixr.yoo7.com/t%d-' % tid):
            raise SystemExit('REFUSED: missing or mismatched live canonical for t%d' % tid)
        d['canonical_url'] = canon
        d['slug'] = canon.split('mixr.yoo7.com/', 1)[-1]
        if tid == 354:
            page = render_master_index(d)
            desc = re.search(r'<meta name="description" content="([^"]*)">', page)
            og = re.search(r'<meta property="og:description" content="([^"]*)">', page)
            ld = re.search(r'"description"\s*:\s*"((?:[^"\\]|\\.)*)"', page, re.S)
            if not desc or not og or not ld:
                raise SystemExit('REFUSED: t354 is missing a description metadata field')
            update_date = re.search(r'آخر تحديث:\s*([0-9]{1,2}[./][0-9]{1,2}[./][0-9]{4})', d.get('body_text') or '')
            if not update_date:
                raise SystemExit('REFUSED: t354 is missing its source update date')
            dm = re.match(r'(\d{1,2})[./](\d{1,2})[./](\d{4})', update_date.group(1))
            open(os.path.join(OUT, 't354.html'), 'w', encoding='utf8').write(page)
            generated.append({'id': 354, 'title': d['title'], 'meta_description': html.unescape(desc.group(1)),
                              'canonical': canon, 'section_name': d['section_name'],
                              'section_order': order.get(d['section_name'], 999),
                              'topic_date': update_date.group(1),
                              'iso_date': '%s-%02d-%02d' % (dm.group(3), int(dm.group(2)), int(dm.group(1))),
                              'rating': '', 'poster': '', 'poster_width': None, 'poster_height': None, 'fields': {}})
            continue
        parsed = parse_body(d.get('body_html') or '')
        d['_parsed'] = parsed
        if not d.get('section_name') or not parsed.get('date') or not parsed.get('poster') or len(parsed.get('fields', {})) < 6:
            raise SystemExit('REFUSED: t%d is missing section/date/poster/fact fields' % tid)
        page = render(d)
        # All descriptions, including temporary generated ones, belong in all three metadata places.
        desc = re.search(r'<meta name="description" content="([^"]*)">', page)
        og = re.search(r'<meta property="og:description" content="([^"]*)">', page)
        ld = re.search(r'"description"\s*:\s*"((?:[^"\\]|\\.)*)"', page, re.S)
        if not desc or not og or not ld:
            raise SystemExit('REFUSED: t%d is missing one of the three description fields' % tid)
        open(os.path.join(OUT, 't%d.html' % tid), 'w', encoding='utf8').write(page)
        iso_date = None
        dm = re.match(r'(\d{1,2})[./](\d{1,2})[./](\d{4})', parsed['date'])
        if dm:
            iso_date = '%s-%02d-%02d' % (dm.group(3), int(dm.group(2)), int(dm.group(1)))
        generated.append({'id': tid, 'title': d['title'], 'meta_description': html.unescape(desc.group(1)),
                          'canonical': canon, 'section_name': d['section_name'],
                          'section_order': order.get(d['section_name'], 999),
                          'topic_date': parsed['date'], 'iso_date': iso_date,
                          'rating': parsed['fields'].get('التقييم', ''),
                          'poster': parsed['poster']['url'], 'poster_width': parsed['poster']['width'],
                          'poster_height': parsed['poster']['height'], 'fields': parsed['fields']})
    replaced_ids = {item['id'] for item in generated if item['id'] in base_ids}
    if replaced_ids:
        baseline = [item for item in baseline if item['id'] not in replaced_ids]
    pages = baseline + generated
    if len({p['id'] for p in pages}) != len(pages):
        raise SystemExit('duplicate topic IDs after merge')
    pages.sort(key=lambda x: x['id'], reverse=True)
    sections = {}
    for item in pages:
        key = (item['section_order'], item['section_name'])
        sections.setdefault(key, []).append(item)
    idx = ['<!doctype html>', '<html lang="ar" dir="rtl">', '<head>', '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<title>مرآة منتدى ميكسر — كل الترشيحات في صفحة واحدة</title>',
           '<meta name="description" content="فهرس نصوص ترشيحات مسلسلات من منتدى ميكسر، مرتب حسب القسم، بنص كامل وتقييم ومصادر، للقراءة والاقتباس.">',
           '<link rel="stylesheet" href="assets/style.css">', '</head>', '<body>',
           '<header class="site"><a href="index.html">مرآة منتدى ميكسر</a></header>', '<main>',
           '<h1>فهرس الترشيحات</h1>',
           '<p class="lead">كل موضوع في المنتدى بنصه الكامل، مرتب حسب القسم. كل صفحة فيها العمل، القصة، التقييم، وعدد الحلقات، ولينك الموضوع الأصلي.</p>']
    for (sid, sname), items in sorted(sections.items(), key=lambda kv: kv[0][0]):
        idx.append('    <section>')
        idx.append('      <h2>%s</h2>' % esc(sname))
        idx.append('      <ul class="topics">')
        for item in items:
            desc = (item.get('meta_description') or '')[:180]
            idx.append('        <li><a href="t%d.html">%s</a>%s</li>' % (
                item['id'], esc(normalize_mixed_title_digits(item['title'])), ('<span class="d">%s</span>' % esc(desc)) if desc else ''))
        idx.append('      </ul>')
        idx.append('    </section>')
    idx += ['</main>', '<footer class="site"><p>النصوص منشورة أصلًا في منتدى ميكسر، والصفحة دي نسخة للقراءة والاقتباس.</p></footer>', '</body>', '</html>']
    open(os.path.join(OUT, 'index.html'), 'w', encoding='utf8').write('\n'.join(idx) + '\n')
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
          '  <url><loc>%s</loc><changefreq>daily</changefreq></url>' % MIRROR]
    for item in sorted(pages, key=lambda x: x['id'], reverse=True):
        lastmod = item.get('iso_date')
        sm.append('  <url><loc>%st%d.html</loc>%s</url>' % (MIRROR, item['id'], ('<lastmod>%s</lastmod>' % lastmod) if lastmod else ''))
    sm.append('</urlset>')
    open(os.path.join(OUT, 'sitemap.xml'), 'w', encoding='utf8').write('\n'.join(sm) + '\n')
    new_count = sum(1 for item in generated if item['id'] not in base_ids)
    refresh_count = len(generated) - new_count
    print('built', new_count, 'new pages; refreshed', refresh_count, 'index pages; baseline', len(baseline), '; total', len(pages))
    return pages

if __name__ == '__main__':
    main()
