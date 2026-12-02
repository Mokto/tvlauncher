// A small Jellyfin for `sh tools/film-sim.sh` and `sh tools/tv-test.sh`: films with the user's views, byte ranges for
// the file, a subtitle track and the playback reports (printed). Item `m1` is `<dir>/film.mkv`; any other id `x` is
// `<dir>/x.mkv`. With FAKE_SERIES=1, `m1` and `m2` (the same file) are episodes 1 and 2 of series `s1`. Runs on the
// TV's Node 8 too. Usage: node fake-media.js <media dir> <port>
const http = require('http'), fs = require('fs'), path = require('path');
const dir = process.argv[2] || '.', port = +process.argv[3] || 8780;
const fileOf = (id) => {
  if (id === 'm1' || (id === 'm2' && process.env.FAKE_SERIES) || (process.env.FAKE_TRAILERS && /^(trailer[12]|recap)$/.test(id))) return path.join(dir, 'film.mkv');
  const mkv = path.join(dir, id + '.mkv');
  return fs.existsSync(mkv) ? mkv : path.join(dir, id + '.mp4');
};
// `<id>.item.json` (from tools/tv-catalog.py) replaces the item's length, chapters and streams.
const over = (id) => { try { return JSON.parse(fs.readFileSync(path.join(dir, id + '.item.json'), 'utf8')); } catch (e) { return {}; } };
const item = (id, name) => ({
  Id: id, Name: name, Type: 'Movie', ProductionYear: 2001, RunTimeTicks: 300000000,
  UserData: { PlaybackPositionTicks: +process.env.RESUME_TICKS || 0 },
  Chapters: [{ Name: 'Opening', StartPositionTicks: 0 }, { Name: 'The harbour', StartPositionTicks: 100000000 }, { Name: '', StartPositionTicks: 200000000 }],
  Trickplay: { src1: { 320: { Width: 320, Height: 180, TileWidth: 10, TileHeight: 3, ThumbnailCount: 30, Interval: 1000, Bandwidth: 1 } } },
  MediaSources: [{ Id: 'src1', DefaultAudioStreamIndex: 1, DefaultSubtitleStreamIndex: -1, MediaStreams: [
    { Type: 'Video', Index: 0 },
    { Type: 'Audio', Index: 1, DisplayTitle: 'English - AC3' },
    { Type: 'Audio', Index: 2, DisplayTitle: 'French - FLAC' },
    { Type: 'Subtitle', Index: 3, DisplayTitle: 'Danish - SRT', Language: 'dan', Codec: 'srt', IsTextSubtitleStream: true },
    { Type: 'Subtitle', Index: 4, DisplayTitle: 'English - embedded', Language: 'eng', Codec: process.env.FILM_SIM ? 'srt' : 'ass', IsTextSubtitleStream: true },
    { Type: 'Subtitle', Index: 5, DisplayTitle: 'English - Sidecar', Language: 'eng', Codec: 'srt', IsHearingImpaired: true, IsTextSubtitleStream: true, IsExternal: true },
  ] }],
});
http.createServer((req, res) => {
  const u = req.url.split('?')[0];
  const json = (o) => { const b = JSON.stringify(o); res.writeHead(200, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(b) }); res.end(b); };
  let m;
  const ep = (id) => {
    if (!process.env.FAKE_SERIES || !/^m[12]$/.test(id)) return {};
    const season = process.env.FAKE_TRAILERS && id === 'm2' ? 2 : 1;
    return { Type: 'Episode', SeriesId: 's1', SeriesName: 'Test Show', SeasonId: 'season' + season,
      ParentIndexNumber: season, IndexNumber: season === 2 ? 1 : +id.slice(1) };
  };
  const video = (id) => Object.assign(item(id, id === 'm1' ? 'The Test Film' : 'Test ' + id), ep(id), over(id));
  if (process.env.FAKE_TRAILERS && /\/SpecialFeatures$/.test(u)) {
    const recap = { Id: 'recap', Name: 'Recap of Season 1', MediaType: 'Video', Type: 'Video' };
    return json(u === '/Items/season2/SpecialFeatures' && process.env.FAKE_RECAP ? [recap] : []);
  }
  if (process.env.FAKE_TRAILERS && (m = /^\/Items\/([\w-]+)\/LocalTrailers$/.exec(u))) {
    const id = { m1: 'trailer1', season2: 'trailer2' }[m[1]];
    return json(id ? [Object.assign(video(id), { Type: 'Trailer' })] : []);
  }
  if ((m = /^\/Users\/u1\/Items\/([\w-]+)$/.exec(u)) && fs.existsSync(fileOf(m[1]))) return json(video(m[1]));
  if (process.env.FAKE_SERIES && u === '/Users/u1/Items/s1') return json({ Id: 's1', Name: 'Test Show', Type: 'Series' });
  if (u === '/Shows/s1/Episodes') return json({ Items: (/startItemId=m2/.test(req.url) ? ['m2'] : ['m1', 'm2']).map(video) });
  if (/^\/MediaSegments\/\w+$/.test(u)) return json({ Items: [{ Type: 'Intro', StartTicks: 20000000, EndTicks: 80000000 }, { Type: 'Outro', StartTicks: 270000000, EndTicks: 300000000 }] });
  if (/^\/Videos\/[\w-]+\/Trickplay\/320\/0\.jpg$/.test(u)) {
    const b = fs.readFileSync(path.join(dir, 'tile.jpg')); console.log('TILE', u);
    res.writeHead(200, { 'Content-Type': 'image/jpeg', 'Content-Length': b.length }); return res.end(b);
  }
  if (u.startsWith('/Sessions/Playing')) {
    let b = ''; req.on('data', (c) => b += c); req.on('end', () => { console.log('REPORT', u, b); res.writeHead(204); res.end(); }); return;
  }
  if (u.includes('/Subtitles/5/')) {
    const b = '1\n00:00:08,000 --> 00:00:12,000\nSidecar subtitle\n\n2\n00:00:20,000 --> 00:00:24,000\nA later subtitle\n';
    res.writeHead(200, { 'Content-Length': b.length }); return res.end(b);
  }
  if ((m = /^\/Videos\/([\w-]+)\/stream$/.exec(u)) && fs.existsSync(fileOf(m[1]))) {
    const file = fileOf(m[1]);
    const st = fs.statSync(file); const rg = /bytes=(\d+)-(\d*)/.exec(req.headers.range || '');
    if (!rg) { res.writeHead(200, { 'Content-Length': st.size, 'Accept-Ranges': 'bytes' }); return fs.createReadStream(file).pipe(res); }
    const a = +rg[1], b = rg[2] ? Math.min(+rg[2], st.size - 1) : st.size - 1;
    console.log('RANGE', a, b);
    res.writeHead(206, { 'Content-Range': `bytes ${a}-${b}/${st.size}`, 'Content-Length': b - a + 1 });
    return fs.createReadStream(file, { start: a, end: b }).pipe(res);
  }
  console.log('404', req.method, req.url); res.writeHead(404); res.end();
}).listen(port, '127.0.0.1');
