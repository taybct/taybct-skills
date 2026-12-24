#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
导出 Nacos 配置并覆盖项目仓库的 _ini/nacos/nacos-config.zip（仅标准库）。

适用于 Nacos 3.x（v1/v2 配置接口已返回 410），流程：
  1) POST /v3/auth/user/login 取 accessToken
  2) GET  /v3/admin/cs/config/list 分页取全部配置 id
  3) GET  /v3/admin/cs/config/export?ids=...&namespaceId=... 下载 zip
  4) 校验导出包并可选检查 <group>/taybct.yml 中的 application.version

用法：
  python nacos_export_config.py \
      --server http://127.0.0.1:8848/nacos --username nacos --password nacos \
      --namespace taybct-3-5-x --group dev \
      --out D:/dev/projects/gitee/spring-taybct/spring-taybct-cloud/_ini/nacos/nacos-config.zip \
      --expected-version 3.5.6

  # 只导出/校验，不写文件
  python nacos_export_config.py ... --check-only
"""
import argparse
import io
import json
import os
import re

import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile


def http(url, data=None, headers=None, method=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def login(server, username, password):
    url = server.rstrip('/') + '/v3/auth/user/login'
    body = urllib.parse.urlencode({'username': username, 'password': password}).encode()
    code, raw = http(url, body, {'Content-Type': 'application/x-www-form-urlencoded'})
    if code != 200:
        raise RuntimeError('login failed: HTTP %s %s' % (code, raw.decode('utf-8', 'replace')[:200]))
    tok = json.loads(raw.decode('utf-8')).get('accessToken')
    if not tok:
        raise RuntimeError('login failed: no accessToken in response')
    return tok


def list_config_ids(server, token, namespace, group):
    base = server.rstrip('/') + '/v3/admin/cs/config/list'
    ids, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            'pageNo': page, 'pageSize': 100,
            'namespaceId': namespace, 'groupName': group, 'accessToken': token,
        })
        code, raw = http(base + '?' + q)
        if code != 200:
            raise RuntimeError('list failed: HTTP %s %s' % (code, raw.decode('utf-8', 'replace')[:200]))
        data = json.loads(raw.decode('utf-8')).get('data') or {}
        items = data.get('pageItems') or []
        ids.extend(str(x['id']) for x in items)
        if not items or page >= int(data.get('pagesAvailable') or 1):
            break
        page += 1
    return ids


def export_zip(server, token, namespace, ids):
    base = server.rstrip('/') + '/v3/admin/cs/config/export'
    q = urllib.parse.urlencode({'ids': ','.join(ids), 'namespaceId': namespace, 'accessToken': token})
    code, raw = http(base + '?' + q, timeout=60)
    if code != 200 or not raw.startswith(b'PK'):
        raise RuntimeError('export failed: HTTP %s %s' % (code, raw[:200].decode('utf-8', 'replace')))
    return raw


def find_version(text):
    m = re.search(r"^application:\s*$(?:.|\n)*?^\s+version:\s*[\"']?([^\"'\s#]+)", text, re.M)
    if m:
        return m.group(1)
    m = re.search(r"^\s*version:\s*[\"']?([^\"'\s#]+)", text, re.M)
    return m.group(1) if m else None


def diff_zip(old_path, new_bytes):
    new = zipfile.ZipFile(io.BytesIO(new_bytes))
    names = sorted(new.namelist())
    print('entries: %d' % len(names))
    bad = new.testzip()
    if bad:
        raise RuntimeError('zip corrupt at %s' % bad)
    if old_path and os.path.exists(old_path):
        old = zipfile.ZipFile(old_path)
        old_names = set(old.namelist())
        only_old = sorted(old_names - set(names))
        only_new = sorted(set(names) - old_names)
        changed = [n for n in names if n in old_names and old.read(n) != new.read(n)]
        print('old entries: %d | only_old: %s | only_new: %s' % (len(old_names), only_old, only_new))
        print('changed files: %d %s' % (len(changed), changed[:10]))
    return new


def main():
    ap = argparse.ArgumentParser(description='Export Nacos configs to a zip (Nacos 3.x v3 API)')
    ap.add_argument('--server', default='http://127.0.0.1:8848/nacos', help='Nacos base URL incl. context path')
    ap.add_argument('--username', default='nacos')
    ap.add_argument('--password', default='nacos')
    ap.add_argument('--namespace', required=True, help='namespaceId, e.g. taybct-3-5-x')
    ap.add_argument('--group', default='dev', help='groupName, default dev')
    ap.add_argument('--out', help='target zip path, e.g. <repo>/_ini/nacos/nacos-config.zip')
    ap.add_argument('--expected-version', help='expected application.version in <group>/taybct.yml')
    ap.add_argument('--check-only', action='store_true', help='do not write the zip')
    args = ap.parse_args()

    token = login(args.server, args.username, args.password)
    ids = list_config_ids(args.server, token, args.namespace, args.group)
    if not ids:
        print('ERROR: no configs found in namespace=%s group=%s' % (args.namespace, args.group), file=sys.stderr)
        return 1
    raw = export_zip(args.server, token, args.namespace, ids)
    print('exported configs: %d, bytes: %d' % (len(ids), len(raw)))

    new = diff_zip(args.out, raw)
    taybct_name = '%s/taybct.yml' % args.group
    version = None
    if taybct_name in new.namelist():
        version = find_version(new.read(taybct_name).decode('utf-8', 'replace'))
        print('application version in %s: %s' % (taybct_name, version or '<not found>'))
    else:
        print('WARN: %s not in zip' % taybct_name)

    if args.expected_version:
        if version != args.expected_version:
            print('ERROR: expected version %s but got %s' % (args.expected_version, version), file=sys.stderr)
            return 2
        print('version check OK: %s' % version)

    if args.check_only:
        print('check-only: nothing written')
        return 0
    if not args.out:
        print('ERROR: --out is required unless --check-only', file=sys.stderr)
        return 2
    parent = os.path.dirname(os.path.abspath(args.out))
    if not os.path.isdir(parent):
        print('ERROR: parent dir does not exist: %s' % parent, file=sys.stderr)
        return 2
    tmp = args.out + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(raw)
    os.replace(tmp, args.out)
    print('written: %s' % args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
