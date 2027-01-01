#!/usr/bin/env python3
"""Safe incremental updater for the Mixr mirror. Read-only on the forum."""
from __future__ import annotations
import argparse, html, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
FORUM = 'https://mixr.yoo7.com/'
MIRROR = 'https://sherifmanga.github.io/mixr-topics/'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

class StopRun(RuntimeError):
    pass

def git(*args, check=True, capture=True, env=None):
    p = subprocess.run(['git', *args], cwd=ROOT, text=True, stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.PIPE if capture else None, env=env)
    if check and p.returncode:
        raise StopRun(f'git {args[0]} failed with exit {p.returncode}: {(p.stderr or "").strip()}')
    return p

def clean_status():
    return git('status', '--porcelain', '--untracked-files=all').stdout

def current_ids():
    ids = set()
    for p in ROOT.glob('t*.html'):
        m = re.fullmatch(r't(\d+)\.html', p.name)
        if m:
            ids.add(int(m.group(1)))
    if not ids:
        raise StopRun('No published topic pages found in repository root')
    return ids

def read_latest():
    latest_url = urljoin(FORUM, 'latest')
    req = Request(latest_url, headers={'User-Agent': UA, 'Accept-Language': 'ar,en;q=0.9', 'Accept': 'text/html'})
    try:
        with urlopen(req, timeout=30) as resp:
            code = resp.getcode()
            final_url = resp.geturl()
            body = resp.read()
    except HTTPError as e:
        raise StopRun(f'/latest returned HTTP {e.code}; stopped without retry')
    except Exception as e:
        raise StopRun(f'/latest request failed; stopped without retry ({type(e).__name__})')
    text = body.decode('utf-8', 'ignore')
    if code != 200 or len(body) < 20000 or 'ميكسر' not in text or 'معلومات' in text or 'rate limit' in text.lower():
        raise StopRun(f'unusual /latest response (HTTP {code}, {len(body)} bytes); stopped without retry')
    if urlsplit(final_url).netloc.lower() != 'mixr.yoo7.com':
        raise StopRun(f'/latest redirected to unexpected host {urlsplit(final_url).netloc}; stopped without retry')
    links = {}
    for m in re.finditer(r'href\s*=\s*(["\'])([^"\']+)\1', text, re.I):
        href = html.unescape(m.group(2))
        link = urljoin(final_url, href)
        parts = urlsplit(link)
        if parts.scheme != 'https' or parts.netloc.lower() != 'mixr.yoo7.com':
            continue
        idm = re.match(r'/t(\d+)-', parts.path)
        if not idm:
            continue
        tid = int(idm.group(1))
        links.setdefault(tid, parts._replace(fragment='').geturl())
    if len(links) != 50:
        raise StopRun(f'/latest contained {len(links)} unique topic links, expected 50; stopped without updating')
    return links, len(body)

def verify_baseline(ids, expected_count=None):
    index = (ROOT / 'index.html').read_text(encoding='utf-8')
    index_ids = {int(x) for x in re.findall(r'href="t(\d+)\.html"', index)}
    sitemap = (ROOT / 'sitemap.xml').read_text(encoding='utf-8')
    sitemap_ids = {int(x) for x in re.findall(r'/t(\d+)\.html', sitemap)}
    if expected_count is not None and len(ids) != expected_count:
        raise StopRun(f'expected {expected_count} published topic files, found {len(ids)}')
    if len(index_ids) != len(ids) or index_ids != ids:
        raise StopRun(f'index/topic baseline mismatch: files={len(ids)}, index={len(index_ids)}')
    if len(sitemap_ids) != len(ids) or sitemap_ids != ids:
        raise StopRun(f'sitemap/topic baseline mismatch: files={len(ids)}, sitemap={len(sitemap_ids)}')
    # Every published page supplies the baseline fields needed to rebuild without forum refetches.
    for tid in ids:
        text = (ROOT / f't{tid}.html').read_text(encoding='utf-8')
        required = ('<h1', 'name="description"', 'rel="canonical"', 'class="meta"')
        if tid != 354:
            required += ('class="poster"', 'class="facts"')
        if not all(mark in text for mark in required):
            raise StopRun(f't{tid} is missing one or more baseline fields')
        if tid == 354 and 'الموضوع الأصلي على المنتدى' not in text:
            raise StopRun('t354 is missing its original-forum link')
    return len(index_ids), len(sitemap_ids)

def run_fetch_build(new_items, ids_before, dry_run=False):
    if dry_run:
        print('DRY_RUN=1, no topic downloads, build, writes, commits, or push')
        return
    work = Path(tempfile.mkdtemp(prefix='mixr-mirror-'))
    try:
        topics = {str(tid): {'url': new_items[tid]} for tid in sorted(new_items)}
        (work / 'topics.json').write_text(json.dumps(topics, ensure_ascii=False, indent=2), encoding='utf-8')
        env = os.environ.copy()
        env.update({'MIRROR_ROOT': str(work), 'TOPICS_FILE': str(work / 'topics.json'),
                    'RAW_DIR': str(work / 'raw'), 'DATA_DIR': str(work / 'data')})
        fetch_ids = sorted(set(new_items) - {354}) + ([354] if 354 in new_items else [])
        subprocess.run([sys.executable, str(ROOT / '_build' / 'fetch.py'), *map(str, fetch_ids)],
                       cwd=ROOT, env=env, check=True)
        stops = list((work / 'raw').glob('STOP_*.html')) if (work / 'raw').exists() else []
        if stops:
            raise StopRun(f'fetch.py wrote stop evidence {stops[0].name}; inspect and report, do not retry')
        subprocess.run([sys.executable, str(ROOT / '_build' / 'parse.py')], cwd=ROOT, env=env, check=True)
        build_env = env.copy()
        build_env.update({'MIRROR_ROOT': str(ROOT), 'DATA_DIR': str(work / 'data'),
                          'OUTPUT_DIR': str(work / 'generated'), 'BASELINE_ROOT': str(ROOT)})
        subprocess.run([sys.executable, str(ROOT / '_build' / 'build.py')], cwd=ROOT, env=build_env, check=True)
        generated = work / 'generated'
        for tid in sorted(new_items):
            src, dest = generated / f't{tid}.html', ROOT / f't{tid}.html'
            if dest.exists() and tid != 354:
                raise StopRun(f't{tid} already exists locally; refusing overwrite')
            if not src.is_file():
                raise StopRun(f'build did not produce t{tid}.html')
            shutil.copy2(src, dest)
        for name in ('index.html', 'sitemap.xml'):
            src = generated / name
            if not src.is_file():
                raise StopRun(f'build did not produce {name}')
            shutil.copy2(src, ROOT / name)
        expected_count = len(ids_before) + len(set(new_items) - ids_before)
        verify_baseline(current_ids(), expected_count=expected_count)
        # The repository was clean before any fetch; stage the generated mirror updates as one commit.
        git('add', '-A')
        staged = set(git('diff', '--cached', '--name-only').stdout.splitlines())
        expected = {f't{tid}.html' for tid in sorted(new_items)} | {'index.html', 'sitemap.xml'}
        if staged != expected:
            raise StopRun('staged paths differ from generated mirror files; refusing commit')
        msg = 'Update mirror: ' + ', '.join('t' + str(x) for x in sorted(new_items))
        git('commit', '-m', msg)
        token_file = os.environ.get('MIRROR_GITHUB_TOKEN_FILE')
        if not token_file or not Path(token_file).is_file():
            raise StopRun('MIRROR_GITHUB_TOKEN_FILE is required for push; local commit created, not pushed')
        helper = "!f() { printf 'username=x-access-token\\npassword='; cat \"$MIRROR_GITHUB_TOKEN_FILE\"; printf '\\n'; }; f"
        push_env = os.environ.copy()
        push_env['GIT_TERMINAL_PROMPT'] = '0'
        git('-c', f'credential.helper={helper}', 'push', 'origin', 'HEAD:main', env=push_env, capture=False)
        try:
            Path(token_file).unlink(missing_ok=True)
        except Exception:
            print('WARNING: could not remove token file; remove it securely now', file=sys.stderr)
        commit = git('rev-parse', 'HEAD').stdout.strip()
        print('PUSHED_COMMIT=' + commit)
        new_topic_ids = sorted(set(new_items) - ({354} if 354 in ids_before else set()))
        print('NEW_TOPICS=' + ','.join(map(str, new_topic_ids)))
        if 354 in new_items:
            print('REFRESHED_MASTER_INDEX=t354')
        print('MIRROR_TOPIC_PAGES=' + str(len(current_ids())))
        time.sleep(50)
        for tid in sorted(new_items):
            url = MIRROR + f't{tid}.html'
            req = Request(url, headers={'User-Agent': UA, 'Accept': 'text/html'})
            try:
                with urlopen(req, timeout=30) as resp:
                    page = resp.read().decode('utf-8', 'ignore')
                    status = resp.getcode()
            except Exception as e:
                raise StopRun(f'public verification failed for {tid} ({type(e).__name__}); report, do not retry')
            if status != 200 or 'الموضوع الأصلي على المنتدى' not in page or new_items[tid] not in page:
                raise StopRun(f'public verification failed for t{tid}: HTTP {status} or required link/text missing')
            print(f'PUBLIC_OK={url}')
    finally:
        shutil.rmtree(work, ignore_errors=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--expect-pages', type=int, default=None, help='optional assertion for the current baseline')
    args = parser.parse_args()
    branch = git('branch', '--show-current').stdout.strip()
    if branch != 'main':
        raise StopRun(f'expected branch main, found {branch!r}')
    before = clean_status()
    if before:
        raise StopRun('working tree is not clean; refusing to include or overwrite existing changes')
    ids = current_ids()
    index_count, sitemap_count = verify_baseline(ids, expected_count=args.expect_pages)
    links, latest_bytes = read_latest()
    max_id = max(ids)
    if max(links) < max_id:
        raise StopRun(f'/latest highest topic t{max(links)} is below mirror highest t{max_id}; response may be stale or incomplete')
    new_items = {tid: url for tid, url in links.items() if tid > max_id and tid not in ids}
    if 354 in ids:
        existing_index = (ROOT / 't354.html').read_text(encoding='utf-8')
        canonical = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', existing_index, re.I)
        if not canonical:
            raise StopRun('t354 baseline page has no canonical source URL; stopped without update')
        new_items[354] = html.unescape(canonical.group(1))
    elif 354 in links:
        new_items[354] = links[354]
    if not new_items:
        print('مفيش جديد')
        print(f'LATEST_LIST_BYTES={latest_bytes}; MAX_LATEST_TOPIC={max(links)}; MIRROR_MAX_TOPIC={max_id}; LATEST_ENTRIES={len(links)}')
        print(f'PUBLISHED_TOPIC_FILES={len(ids)}; INDEX_LINKS={index_count}; SITEMAP_TOPIC_LINKS={sitemap_count}')
        if clean_status() != before:
            raise StopRun('dry run changed repository files')
        return 0
    new_topic_ids = sorted(set(new_items) - ({354} if 354 in ids else set()))
    print('NEW_TOPICS=' + ','.join(map(str, new_topic_ids)))
    if 354 in new_items:
        print('REFRESHED_MASTER_INDEX=t354')
    if args.dry_run:
        print('DRY_RUN=1, detected new topic IDs only; no downloads or writes performed')
        if clean_status() != before:
            raise StopRun('dry run changed repository files')
        return 0
    if not args.dry_run:
        token_file = os.environ.get('MIRROR_GITHUB_TOKEN_FILE')
        if not token_file or not Path(token_file).is_file():
            raise StopRun('missing or unavailable token-file path; report before fetching/pushing')
    run_fetch_build(new_items, ids_before=ids)
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except StopRun as e:
        print('STOP:', e, file=sys.stderr)
        sys.exit(2)
