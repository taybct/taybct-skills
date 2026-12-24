#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Create / update Git releases for taybct release repositories on Gitee, GitHub, GitCode.

Highlights:
  - Reads release notes markdown; strips the leading "# ..." title line.
  - Gitee / GitCode use application/x-www-form-urlencoded (JSON is rejected with 400).
  - GitCode release_status is always set to "latest" (otherwise "latest" stays on old version).
  - Existing release for the tag is updated in place (no duplicate / no delete needed).
  - Tokens come from environment variables (GITEE_TOKEN / GITHUB_TOKEN / GITCODE_TOKEN);
    on Windows they fall back to the user-level environment (HKCU\\Environment).
  - stdlib only.

Usage:
  python create_release.py --project cloud --tag 3.5.6 \
      --title "spring-taybct-cloud 3.5.6" \
      --body-file tmp/release-notes/cloud-3.5.6.md \
      --platforms gitee,github,gitcode --target-commitish main

  # preview only
  python create_release.py ... --dry-run
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

OWNER = 'taybct'
ORG_URL = {
    'gitee': 'https://gitee.com/{owner}/{repo}/releases/tag/{tag}',
    'github': 'https://github.com/{owner}/{repo}/releases/tag/{tag}',
    'gitcode': 'https://gitcode.com/{owner}/{repo}/releases/tag/{tag}',
}
DEFAULT_REPO = {
    'tools': 'spring-taybct-tools',
    'cloud': 'spring-taybct-cloud',
    'single': 'spring-taybct-single',
}
TOKEN_VARS = {
    'gitee': 'GITEE_TOKEN',
    'github': 'GITHUB_TOKEN',
    'gitcode': 'GITCODE_TOKEN',
}


def get_token(platform):
    name = TOKEN_VARS[platform]
    val = os.environ.get(name)
    if val:
        return val
    if os.name == 'nt':
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment')
            v, _ = winreg.QueryValueEx(k, name)
            if v:
                return v
        except OSError:
            pass
    raise RuntimeError('missing token env var: %s' % name)


def request(method, url, headers=None, data=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def as_json(raw):
    text = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)
    try:
        return json.loads(text)
    except ValueError:
        return text


def read_body(path):
    with open(path, encoding='utf-8') as f:
        text = f.read().replace('\r\n', '\n').strip('\n')
    lines = text.split('\n')
    # strip a single leading markdown H1 line
    for i, line in enumerate(lines):
        if line.strip():
            if line.startswith('# '):
                lines = lines[:i] + lines[i + 1:]
                while lines and not lines[0].strip():
                    lines = lines[1:]
            break
    return '\n'.join(lines).strip() + '\n'


# ---------------- Gitee ----------------

def gitee_upsert(repo, tag, title, body, target, prerelease, token):
    base = 'https://gitee.com/api/v5/repos/%s/%s/releases' % (OWNER, repo)
    code, raw = request('GET', base + '?access_token=%s&per_page=100' % token)
    existing = None
    if code == 200:
        for r in as_json(raw) or []:
            if r.get('tag_name') == tag:
                existing = r
                break
    form = {
        'access_token': token,
        'tag_name': tag,
        'name': title,
        'body': body,
        'prerelease': 'true' if prerelease else 'false',
        'target_commitish': target,
    }
    if existing:
        url = '%s/%s' % (base, existing['id'])
        code, raw = request('PATCH', url, data=urllib.parse.urlencode(form).encode())
        action = 'updated'
    else:
        code, raw = request('POST', base, data=urllib.parse.urlencode(form).encode())
        action = 'created'
    return finish('gitee', repo, tag, action, code, raw)


# ---------------- GitHub ----------------

def github_upsert(repo, tag, title, body, target, prerelease, token):
    headers = {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'Content-Type': 'application/json',
    }
    base = 'https://api.github.com/repos/%s/%s/releases' % (OWNER, repo)
    code, raw = request('GET', base + '/tags/' + urllib.parse.quote(tag), headers)
    existing = as_json(raw) if code == 200 else None
    payload = {
        'name': title,
        'body': body,
        'draft': False,
        'prerelease': bool(prerelease),
        'make_latest': 'true',
    }
    if isinstance(existing, dict) and existing.get('id'):
        url = '%s/%s' % (base, existing['id'])
        code, raw = request('PATCH', url, headers, json.dumps(payload).encode())
        action = 'updated'
    else:
        payload.update({'tag_name': tag, 'target_commitish': target})
        code, raw = request('POST', base, headers, json.dumps(payload).encode())
        action = 'created'
    return finish('github', repo, tag, action, code, raw)


# ---------------- GitCode ----------------

def gitcode_upsert(repo, tag, title, body, target, prerelease, token):
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
    base = 'https://gitcode.com/api/v5/repos/%s/%s/releases' % (OWNER, repo)
    code, raw = request('GET', base + '?per_page=100', headers)
    existing = None
    if code == 200:
        data = as_json(raw)
        if isinstance(data, list):
            for r in data:
                if r.get('tag_name') == tag:
                    existing = r
                    break
    form = {
        'tag_name': tag,
        'name': title,
        'body': body,
        'prerelease': 'true' if prerelease else 'false',
        'target_commitish': target,
        'release_status': 'latest',
    }
    encoded = urllib.parse.urlencode(form).encode()
    headers['Content-Type'] = 'application/x-www-form-urlencoded'
    if existing:
        url = '%s/%s' % (base, urllib.parse.quote(tag))
        code, raw = request('PATCH', url, headers, encoded)
        action = 'updated'
    else:
        code, raw = request('POST', base, headers, encoded)
        action = 'created'
    return finish('gitcode', repo, tag, action, code, raw)


def finish(platform, repo, tag, action, code, raw):
    data = as_json(raw)
    ok = 200 <= code < 300
    info = {
        'platform': platform,
        'action': action,
        'ok': ok,
        'status': code,
        'url': ORG_URL[platform].format(owner=OWNER, repo=repo, tag=tag),
    }
    if isinstance(data, dict):
        for key in ('id', 'tag_name', 'release_status', 'html_url', 'message'):
            if key in data:
                info[key] = data[key]
    else:
        info['message'] = str(data)[:300]
    if not ok:
        info['error'] = str(data)[:300]
    return info


def main():
    ap = argparse.ArgumentParser(description='Create/update Gitee/GitHub/GitCode releases from a markdown file')
    ap.add_argument('--project', choices=sorted(DEFAULT_REPO), help='tools | cloud | single (used to derive repo name)')
    ap.add_argument('--repo', help='repository name, e.g. spring-taybct-cloud (overrides --project)')
    ap.add_argument('--tag', required=True)
    ap.add_argument('--title', help='release title, default "<repo> <tag>"')
    ap.add_argument('--body-file', required=True, help='release notes markdown (leading H1 is stripped)')
    ap.add_argument('--platforms', default='gitee,github,gitcode')
    ap.add_argument('--target-commitish', default='main')
    ap.add_argument('--prerelease', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    repo = args.repo or (DEFAULT_REPO[args.project] if args.project else None)
    if not repo:
        ap.error('either --repo or --project is required')
    title = args.title or ('%s %s' % (repo, args.tag))
    body = read_body(args.body_file)
    platforms = [p.strip().lower() for p in args.platforms.split(',') if p.strip()]
    for p in platforms:
        if p not in TOKEN_VARS:
            ap.error('unknown platform: %s' % p)

    if args.dry_run:
        print('dry-run repo=%s tag=%s title=%r platforms=%s target=%s prerelease=%s body_chars=%d' % (
            repo, args.tag, title, platforms, args.target_commitish, args.prerelease, len(body)))
        print('body head:', body.split('\n')[0][:100])
        return 0

    handlers = {'gitee': gitee_upsert, 'github': github_upsert, 'gitcode': gitcode_upsert}
    failed = 0
    for p in platforms:
        try:
            token = get_token(p)
            info = handlers[p](repo, args.tag, title, body, args.target_commitish, args.prerelease, token)
        except Exception as e:  # noqa: BLE001
            info = {'platform': p, 'ok': False, 'error': str(e)}
        status = 'OK' if info.get('ok') else 'FAIL'
        if not info.get('ok'):
            failed += 1
        extra = []
        for k in ('action', 'status', 'id', 'release_status', 'html_url', 'error', 'message'):
            if info.get(k) not in (None, ''):
                extra.append('%s=%s' % (k, info[k]))
        print('[%s] %s %s | %s' % (status, p, info.get('url', ''), ' '.join(extra)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
