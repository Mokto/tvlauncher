#!/usr/bin/env python3
import argparse
import io
import json
import os
import runpy
import shutil
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageChops, ImageDraw


HERE = Path(__file__).resolve().parent
MOVIE = dict(id=201, mediaType='movie', title='The Night Projection', posterPath='/test.jpg',
             releaseDate='2026-01-02', overview='A projectionist finds a reel documenting a future that has not happened yet.')
SHOW = dict(id=202, mediaType='tv', name='Signal Room', posterPath='/show.jpg', firstAirDate='2025-12-10')
SEEN = dict(MOVIE, id=100, title='A film already seen')
OWNED = dict(MOVIE, id=101, title='A film already owned')


class Handler(BaseHTTPRequestHandler):
    writes = []
    gets = []
    translations = []
    offline = False
    posters = {}
    signins = []
    history = [dict(type='tmdb_movie', name='The Martian', ids={'tmdb': 100},
                    watched=dict(id=1, status='FINISHED', rating=9)),
               dict(type='tmdb_movie', name='The Martian', ids={'tmdb': 101},
                    watched=dict(id=2, status='FINISHED', rating=8))]

    def log_message(self, *_):
        pass

    def reply(self, body, status=200, headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        self.gets.append(path)
        language = parse_qs(url.query).get('language', [''])[0]
        cookie = self.headers.get('Cookie', '')
        if language:
            self.translations.append((path, language, cookie.split(';')[0]))
        if self.offline:
            return self.reply({}, 503)
        if path in self.posters:
            return self.reply(self.posters[path], headers=(('Content-Type', 'image/jpeg'),))
        if path == '/api/v1/status':
            return self.reply({}, headers=(('Set-Cookie', '_csrf=secret; Path=/'), ('Set-Cookie', 'XSRF-TOKEN=fake-xsrf; Path=/')))
        if language:
            if language == 'da' and 'connect.sid=fake-seerr' in cookie:
                if path == '/api/v1/movie/101':
                    return self.reply(dict(id=101, title='Marsboeren', overview='En astronaut strandet på Mars.'))
                if path == '/api/v1/tv/102':
                    return self.reply(dict(id=102, name='Signalet', overview='En historie fra Mars.'))
            if path == '/api/v1/movie/101' and language == 'fr' and cookie == 'connect.sid=fake-adult':
                return self.reply(dict(id=101, title='Seul sur Mars', overview='  '))
            return self.reply({}, 401)
        if path.startswith('/api/v1/') and 'connect.sid=fake-seerr' in cookie:
            if path == '/api/v1/auth/me':
                return self.reply({'id': 5})
            if path == '/api/v1/discover/trending':
                return self.reply({'results': [MOVIE, SHOW, SEEN, OWNED]})
            if path.endswith(('/recommendations', '/similar')):
                return self.reply({'results': [MOVIE, SEEN, OWNED]})
            if path == '/api/v1/movie/201':
                return self.reply(dict(MOVIE, runtime=112, genres=[{'name': 'Mystery'}, {'name': 'Drama'}],
                                       voteAverage=8.2, credits={'cast': [{'name': 'Robin Lane'}, {'name': 'Avery Chen'}]},
                                       overview='A projectionist at a closing cinema finds a reel documenting a future that has not happened yet. '
                                                'As the images grow more familiar, she has one night to find out who filmed them and whether the ending can change.'))
            if path == '/api/v1/tv/202':
                return self.reply(dict(SHOW, numberOfSeasons=2, genres=[{'name': 'Sci-Fi'}], voteAverage=7.3,
                                       seasons=[{'seasonNumber': 1, 'name': 'Season 1'}, {'seasonNumber': 2, 'name': 'Season 2'}],
                                       mediaInfo={'status': 4, 'seasons': [{'seasonNumber': 1, 'status': 5}]}))
        if path == '/api/watched' and self.headers.get('Authorization') == 'fake-watcharr':
            return self.reply({'totalPages': 1, 'results': self.history})
        self.reply({}, 401)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path in ('/api/auth/', '/api/auth/jellyfin'):
            if body != {'username': 'example', 'password': 'secret'}:
                return self.reply({}, 401)
            self.signins.append(self.path)
            return self.reply({'token': 'fake-watcharr'})
        if (self.path == '/api/v1/auth/local' and self.headers.get('X-XSRF-TOKEN') == 'fake-xsrf'
                and '_csrf=secret' in self.headers.get('Cookie', '')):
            if body != {'email': 'example@example.com', 'password': 'secret'}:
                return self.reply({}, 401)
            self.signins.append(self.path)
            return self.reply({'id': 5}, headers=(('Set-Cookie', 'connect.sid=fake-seerr; Path=/'),))
        if (self.path == '/api/v1/request' and 'connect.sid=fake-seerr' in self.headers.get('Cookie', '')
                and self.headers.get('X-XSRF-TOKEN') == 'fake-xsrf'):
            self.writes.append(body)
            return self.reply({'id': 55, 'status': 1}, 201)
        if self.path == '/api/watched' and self.headers.get('Authorization') == 'fake-watcharr':
            self.writes.append(body)
            watched = {'id': 42, 'status': body['status'], 'rating': body.get('rating', 0)}
            self.history.append(dict(type='tmdb_movie', name=MOVIE['title'], ids={'tmdb': body['tmdbId']}, watched=watched))
            return self.reply(watched)
        self.reply({}, 401)

    def do_PUT(self):
        if self.path == '/api/watched/2' and self.headers.get('Authorization') == 'fake-watcharr':
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            self.writes.append(body)
            return self.reply({'newActivities': []})
        self.reply({}, 401)


def main():
    parser = argparse.ArgumentParser(description='Drive Discover in the simulator against fake Seerr and Watcharr servers.')
    parser.add_argument('binary', type=Path)
    parser.add_argument('regular_font', type=Path)
    parser.add_argument('bold_font', type=Path)
    parser.add_argument('--shot', type=Path, help='save the starter screenshot as a BMP')
    parser.add_argument('--detail-shot', type=Path, help='save a Discover title page as a BMP')
    parser.add_argument('--library-shot', type=Path, help='save a library title page as a BMP')
    parser.add_argument('--language-shot', type=Path, help='save the localized library title page as a BMP')
    parser.add_argument('--accounts-shot', type=Path, help='save the Media accounts screenshot as a BMP')
    args = parser.parse_args()
    fixture = runpy.run_path(str(HERE / 'demo-fixtures.py'))
    with (tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server,
          ThreadingHTTPServer(('127.0.0.1', 0), Handler) as image_server):
        root = Path(tmp)
        cert, key = root / 'cert.pem', root / 'key.pem'
        ssl_cfg = root / 'openssl.cnf'
        ssl_cfg.write_text('[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n'
                           '[dn]\nCN=image.tmdb.org\n[ext]\nsubjectAltName=DNS:image.tmdb.org\n')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-config', str(ssl_cfg), '-keyout', str(key), '-out', str(cert)],
                       capture_output=True, check=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        image_server.socket = tls.wrap_socket(image_server.socket, server_side=True)
        (root / '.curlrc').write_text(f'connect-to = "image.tmdb.org:443:127.0.0.1:{image_server.server_port}"\n'
                                      f'cacert = "{cert}"\nnoproxy = "image.tmdb.org"\n')
        for httpd in (server, image_server):
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            data = fixture['populate'](root, args.regular_font, args.bold_font)
            (data / 'iptv.json').unlink()
            cache = data / 'cache'
            movies = cache / 'lib-movies.json'
            entries = json.loads(movies.read_text())
            for t in entries:
                if t['name'] == 'The Martian':
                    t.update(key='tmdbm101', played=True)
            movies.write_text(json.dumps(entries))
            posters = cache / 'discover'
            posters.mkdir()
            (posters / 'legacy.img').write_bytes(b'old poster')
            (cache / 'discovery.json').write_text('["old recommendations"]')
            (cache / 'discovery.json.tmp').write_text('["interrupted write"]')
            font = fixture['ImageFont'].truetype(str(args.bold_font), 34)
            for name, title, color in [('test', 'THE NIGHT\nPROJECTION', '#3f2969'), ('show', 'SIGNAL ROOM', '#195951')]:
                art = Image.new('RGB', (320, 480), color)
                draw = ImageDraw.Draw(art)
                draw.ellipse((60, 90, 260, 290), fill='#eabc83')
                draw.multiline_text((26, 346), title, '#ffffff', font=font)
                jpeg = io.BytesIO()
                art.save(jpeg, 'JPEG')
                Handler.posters[f'/t/p/w342/{name}.jpg'] = jpeg.getvalue()
            url = f'http://127.0.0.1:{server.server_port}'
            cfg_file = data / 'discovery.json'

            def run(keys, shot=None):
                result = subprocess.run([str(args.binary.resolve()), '--shot', str(shot or (root / 'shot.bmp')), keys],
                                        env={**os.environ, 'LAUNCHER_ROOT': str(root), 'CURL_HOME': str(root)},
                                        capture_output=True, timeout=20)
                if result.returncode:
                    raise RuntimeError(result.stderr.decode())
                return result.stderr.decode()

            seerr = 'URRRROOODRDDDD'
            done = 'DDDDRRRRO'
            run(seerr + 'OO' + url + done + 'example@example.com' + done + 'wrong' + done)
            assert not cfg_file.exists(), 'failed sign-in changed the profile'
            run(seerr + 'OO' + url + done + 'example@example.com' + done + 'secret' + done)
            assert Handler.signins == ['/api/v1/auth/local'], 'Seerr account did not sign in'
            watcharr = seerr + 'D'  # same settings rows once Discover adds a tab
            log = run(watcharr + 'ODO' + url + done + 'example' + done + 'secret' + done, args.accounts_shot)
            assert Handler.signins[-1] == '/api/auth/jellyfin', 'Watcharr Jellyfin sign-in failed'
            cfg = json.loads(cfg_file.read_text())
            assert set(cfg) == {'seerr', 'watcharr'} and cfg_file.stat().st_mode & 0o777 == 0o600
            assert cfg['seerr']['cookie'] == 'connect.sid=fake-seerr; _csrf=secret' and cfg['watcharr']['token'] == 'fake-watcharr'
            assert 'password' not in str(cfg) and 'key sym=115 ' not in log, 'password input leaked'

            run('URRRD', args.shot)
            assert '/api/watched' in Handler.gets
            assert '/api/v1/movie/100/recommendations' in Handler.gets
            assert not Handler.writes, 'browsing wrote to a server'
            assert not list(cache.glob('discover*')) and movies.exists(), 'cleanup touched the wrong cache'
            run('URRRDO', args.detail_shot)
            assert '/api/v1/movie/201' in Handler.gets and not Handler.writes, 'OK did not open film details without writing'
            assert '/t/p/w342/test.jpg' in Handler.gets, 'poster did not download'
            with Image.open(args.detail_shot or (root / 'shot.bmp')) as shot:
                r, g, b = shot.convert('RGB').getpixel((415, 220))
                assert b > r > g and b > 80, 'poster was not drawn from memory'
            assert not list(cache.glob('discover*')), 'viewing an external title wrote to the cache'
            Handler.gets.clear()
            run('URRRDDOBO')
            assert Handler.gets.count('/api/v1/tv/202') == 2 and '/api/v1/movie/201' not in Handler.gets, 'Back did not restore the series poster'
            run('URRRDOOO')
            assert not Handler.writes, 'Cancel sent a request'
            run('URRRDOODO')
            assert Handler.writes == [{'mediaId': 201, 'mediaType': 'movie'}]
            run('URRRDDOOODO')
            assert Handler.writes[-1] == {'mediaId': 202, 'mediaType': 'tv', 'seasons': [2]}
            run('URRRDORROO')
            assert Handler.writes[-1] == {'status': 'FINISHED', 'rating': 8, 'tmdbId': 201, 'contentType': 'movie'}
            Handler.gets.clear()
            run('URRRDO')
            assert '/api/v1/tv/202' in Handler.gets and '/api/v1/movie/201' not in Handler.gets, 'watched film was not filtered'
            page = next(cache.glob('lib-d-movies*-page'))
            original = page.read_text()
            detail = json.loads(original)
            detail['item']['People'][1:] = [
                {'Name': name, 'Type': 'Actor'}
                for name in ('Maximilian Weatherfield', 'Wilhelmina Montgomery', 'Alexandria Westmoreland')
            ]
            page.write_text(json.dumps(detail))
            library_shot = args.library_shot or (root / 'library.bmp')
            run('URDRRRRRORRRR', library_shot)
            detail['item'].pop('People')
            page.write_text(json.dumps(detail))
            run('URDRRRRRORRRR')
            page.write_text(original)
            with Image.open(library_shot) as cast_on, Image.open(root / 'shot.bmp') as cast_off:
                diff = ImageChops.difference(cast_on.convert('RGB'), cast_off.convert('RGB'))
                assert diff.crop((1144, 690, 1810, 853)).getbbox(), 'cast was not shown above the actions'
                assert not diff.crop((0, 870, 1920, 942)).getbbox(), 'cast overlapped the action row'

            Handler.gets.clear()
            run('URDRRRRRORRRO')
            assert '/api/v1/movie/101/recommendations' in Handler.gets, 'More like this did not load'
            run('URDRRRRRORRRROODO')
            assert Handler.writes[-1] == {'rating': 7}, 'Watch history did not update the existing rating'
            Handler.offline = True
            Handler.gets.clear()
            run('URRRDO')
            assert '/api/v1/discover/trending' in Handler.gets and '/api/v1/tv/202' not in Handler.gets, 'a stale title survived restart'
            assert not list(cache.glob('discover*')), 'Discover created a disk cache'
            Handler.offline = False

            def area(shot, box):
                with Image.open(shot) as img:
                    return img.convert('RGB').crop(box).tobytes()

            movie = 'URDRRRRR'
            original_hero, localized_hero = root / 'server-text.bmp', root / 'danish.bmp'
            original_detail = root / 'server-title-page.bmp'
            localized_detail = args.language_shot or (root / 'translated-title-page.bmp')
            title_box, summary_box = (112, 170, 1100, 270), (112, 315, 1100, 390)
            run(movie, original_hero)
            run(movie + 'O', original_detail)
            assert not Handler.translations, "Server's choice queried Seerr for translations"
            prefs = data / 'state.json'
            run('URRRROOODDRDDDDDDO' + 'D' * 15 + 'O')
            assert json.loads(prefs.read_text())['libLang'] == 'dan', 'Library language setting did not save Danish'
            films = movies.read_bytes()
            writes = Handler.writes.copy()
            run(movie, localized_hero)
            run(movie + 'O', localized_detail)
            lookup = ('/api/v1/movie/101', 'da', 'connect.sid=fake-seerr')
            assert Handler.translations == [lookup, lookup], 'wrong language or duplicate lookup on opening the title page'
            for box in [title_box, summary_box]:
                assert area(original_hero, box) != area(localized_hero, box), 'translated library text was not drawn'
            for box in [(112, 424, 1100, 560), (112, 642, 1100, 808)]:
                assert area(original_detail, box) != area(localized_detail, box), 'translated title-page text was not drawn'

            shows = cache / 'lib-shows.json'
            shows_data = json.loads(shows.read_text())
            shows_data[0]['key'] = 'tmdbtv102'
            shows.write_text(json.dumps(shows_data))
            run('URRD')
            assert Handler.translations[-1] == ('/api/v1/tv/102', 'da', 'connect.sid=fake-seerr'), 'series used the wrong endpoint'
            Handler.offline = True
            run(movie)
            for box in [title_box, summary_box]:
                assert area(original_hero, box) == area(root / 'shot.bmp', box), 'offline translation lost the server text'
            Handler.offline = False
            assert movies.read_bytes() == films and Handler.writes == writes, 'translation modified library metadata'

            profiles = data / 'profiles.json'
            profiles.write_text(json.dumps([
                dict(name='Owner', role='Manager', pin='', apps=[]),
                dict(name='Guest', role='Adult', pin='', apps=[]),
            ]))
            guest = data / 'profiles/1/media/developer/tvlauncher'
            shutil.copytree(cache, guest / 'cache')
            shutil.copyfile(data / 'jellyfin.json', guest / 'jellyfin.json')
            (guest / 'state.json').write_text(json.dumps({'libLang': 'fre'}))
            (guest / 'discovery.json').write_text(json.dumps({'seerr': {'url': url, 'cookie': 'connect.sid=fake-adult'}}))
            Handler.translations.clear()
            run('O' + movie + 'ULLLORO' + movie)
            assert Handler.translations == [lookup, ('/api/v1/movie/101', 'fr', 'connect.sid=fake-adult')], 'profile switch mixed languages or sessions'
            assert area(root / 'shot.bmp', title_box) not in [area(original_hero, title_box), area(localized_hero, title_box)]
            assert area(root / 'shot.bmp', summary_box) == area(original_hero, summary_box), 'missing translated field did not fall back'
            profiles.unlink()

            run(watcharr + 'ODDO')
            assert set(json.loads(cfg_file.read_text())) == {'seerr'}, 'disconnect removed the wrong account'
            Handler.gets.clear()
            (data / 'profiles.json').write_text(json.dumps([
                dict(name='Owner', role='Manager', pin='', apps=[]),
                dict(name='Kid', role='Kid', pin='', apps=[]),
            ]))
            (guest / 'discovery.json').write_text(json.dumps(cfg))
            run('RO' + movie + 'O')
            assert not Handler.gets, 'Kid profile reached Discovery services'
            print('Discover: details, focus, accounts, filtering, requests, ratings, memory-only posters, library language, and Kid isolation passed')
        finally:
            for httpd in (server, image_server):
                httpd.shutdown()


if __name__ == '__main__':
    main()
