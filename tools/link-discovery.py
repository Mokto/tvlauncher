#!/usr/bin/env python3
import argparse
import getpass
import http.cookiejar
import json
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def link(base, service, jellyfin):
    base = base.rstrip('/')
    url = urllib.parse.urlsplit(base)
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
            or url.query or url.fragment or '\\' in base or any(c.isspace() for c in base)):
        raise ValueError('Use an HTTP(S) base URL without credentials, query or fragment.')
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(jar))

    def fetch(path, data=None, headers=None):
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(base + path, data=body, headers={
            'Content-Type': 'application/json', **(headers or {})})
        with opener.open(req, timeout=8) as reply:
            return json.load(reply)

    if service == 'seerr':
        fetch('/api/v1/status?checkUpdateAvailable=false')
        xsrf = next((c.value for c in jar if c.name == 'XSRF-TOKEN'), None)
        identity = 'username' if jellyfin else 'email'
        login = {identity: input(f'Seerr {identity}: '), 'password': getpass.getpass('Password: ')}
        fetch('/api/v1/auth/' + ('jellyfin' if jellyfin else 'local'), login,
              {'X-XSRF-TOKEN': xsrf} if xsrf else {})
        account = fetch('/api/v1/auth/me')
        cookies = {c.name: c.value for c in jar}
        if not account.get('id') or not cookies.get('connect.sid'):
            raise ValueError('No Seerr session was returned.')
        entry = {'url': base, 'cookie': '; '.join(f'{k}={cookies[k]}' for k in ('connect.sid', '_csrf') if k in cookies)}
        if xsrf := cookies.get('XSRF-TOKEN'):
            entry['csrf'] = xsrf
        return entry
    path = '/api/auth/jellyfin' if jellyfin else '/api/auth/'
    result = fetch(path, {'username': input('Watcharr username: '), 'password': getpass.getpass('Password: ')})
    if not isinstance(result.get('token'), str) or not result['token']:
        raise ValueError('No Watcharr session was returned.')
    return {'url': base, 'token': result['token']}


def main():
    parser = argparse.ArgumentParser(description='Save a per-profile TV launcher session. Passwords are not saved.')
    parser.add_argument('file', type=Path, help='local discovery.json to create or update')
    parser.add_argument('service', choices=('seerr', 'watcharr'))
    parser.add_argument('url', help='canonical base URL; prefer HTTPS')
    parser.add_argument('--jellyfin', action='store_true', help='sign in with an existing Jellyfin-linked account')
    args = parser.parse_args()
    try:
        config = json.loads(args.file.read_text()) if args.file.exists() else {}
        if not isinstance(config, dict):
            raise ValueError('Expected a JSON object in the existing file.')
        config[args.service] = link(args.url, args.service, args.jellyfin)
        fd, tmp = tempfile.mkstemp(prefix='.discovery-', dir=args.file.parent)
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump(config, f)
            os.replace(tmp, args.file)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except urllib.error.HTTPError as e:
        parser.exit(1, f'{args.service}: HTTP {e.code}; check the canonical URL and account.\n')
    except (OSError, ValueError, KeyError, urllib.error.URLError):
        parser.exit(1, f'{args.service}: could not link the account or save the session.\n')
    print(f'Saved {args.service} session to {args.file}. Keep this file private.')


if __name__ == '__main__':
    main()
