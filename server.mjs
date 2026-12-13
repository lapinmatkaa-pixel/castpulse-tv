import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = path.join(__dirname, 'public');
const SYNC_FILE = path.join(__dirname, 'sync_state.json');
const PORT = 8095;
const UA = 'Mozilla/5.0 (Linux; Android 15; Pixel 9 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';

function readSync() {
  try { return JSON.parse(fs.readFileSync(SYNC_FILE, 'utf8')); }
  catch { return { updatedAt: Date.now(), devices: {}, playlists: [], activeCast: null }; }
}

const MIME = { '.html': 'text/html; charset=utf-8', '.json': 'application/json; charset=utf-8', '.m3u': 'audio/x-mpegurl; charset=utf-8', '.m3u8': 'application/vnd.apple.mpegurl; charset=utf-8' };

http.createServer(async (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Range');
  if (req.method === 'OPTIONS') { res.writeHead(204); return res.end(); }
  const u = new URL(req.url, `http://${req.headers.host}`);

  // pierre-emmanuelJ/iptv-proxy Tarzı Xtream Codes Emülasyonu (/get.php & /player_api.php)
  if (u.pathname === '/get.php') {
    const fastFile = path.join(PUBLIC_DIR, 'verified_fast.m3u');
    const trFile = path.join(PUBLIC_DIR, 'turkiye_aktif.m3u');
    let out = '#EXTM3U\n';
    if (fs.existsSync(trFile)) out += fs.readFileSync(trFile, 'utf8').replace('#EXTM3U', '').trim() + '\n';
    if (fs.existsSync(fastFile)) out += fs.readFileSync(fastFile, 'utf8').replace('#EXTM3U', '').trim() + '\n';
    res.writeHead(200, { 'Content-Type': 'audio/x-mpegurl; charset=utf-8' });
    return res.end(out);
  }

  if (u.pathname === '/player_api.php') {
    const action = u.searchParams.get('action') || '';
    const host = req.headers.host || '127.0.0.1:8095';
    const [hName, hPort] = host.split(':');
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
    if (!action) {
      return res.end(JSON.stringify({
        user_info: { username: u.searchParams.get('username') || 'castpulse', status: 'Active', exp_date: '1893456000', is_trial: '0', active_cons: String(global._activeStreams || 0), max_connections: '10' },
        server_info: { url: hName, port: hPort || '8095', server_protocol: 'http', timezone: 'Europe/Helsinki' }
      }));
    }
    if (action === 'get_live_categories') {
      return res.end(JSON.stringify([{ category_id: '1', category_name: 'CastPulse Birleşik Havuz', parent_id: 0 }]));
    }
    if (action === 'get_live_streams') {
      const trFile = path.join(PUBLIC_DIR, 'turkiye_aktif.m3u');
      const items = [];
      if (fs.existsSync(trFile)) {
        const lines = fs.readFileSync(trFile, 'utf8').split(/\r?\n/);
        let curName = '', curLogo = '';
        lines.forEach((l, idx) => {
          if (l.startsWith('#EXTINF:')) {
            curName = l.split(',').pop().trim();
            const m = l.match(/tvg-logo="([^"]+)"/i);
            curLogo = m ? m[1] : '';
          } else if (l.startsWith('http') && curName) {
            items.push({ num: items.length + 1, name: curName, stream_type: 'live', stream_id: idx, stream_icon: curLogo, category_id: '1', direct_source: l });
            curName = '';
          }
        });
      }
      return res.end(JSON.stringify(items));
    }
    return res.end('[]');
  }

  if (u.pathname === '/output/unified.m3u') {
    const fastFile = path.join(PUBLIC_DIR, 'verified_fast.m3u');
    const trFile = path.join(PUBLIC_DIR, 'turkiye_aktif.m3u');
    let out = '#EXTM3U\n';
    if (fs.existsSync(trFile)) out += fs.readFileSync(trFile, 'utf8').replace('#EXTM3U', '').trim() + '\n';
    if (fs.existsSync(fastFile)) out += fs.readFileSync(fastFile, 'utf8').replace('#EXTM3U', '').trim() + '\n';
    res.writeHead(200, { 'Content-Type': 'audio/x-mpegurl; charset=utf-8', 'Content-Disposition': 'inline; filename="castpulse_unified.m3u"' });
    return res.end(out);
  }

  // Aktif Proxy Akış İstatistikleri (/api/streams)
  if (u.pathname === '/api/streams') {
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
    return res.end(JSON.stringify({ activeStreams: global._activeStreams || 0, unifiedUrl: `http://${req.headers.host}/output/unified.m3u` }));
  }

  if (u.pathname === '/api/logos') {
    const lf = path.join(__dirname, 'logos_cache.json');
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
    return res.end(fs.existsSync(lf) ? fs.readFileSync(lf, 'utf8') : '{}');
  }

  if (u.pathname === '/api/epg') {
    const epgFile = path.join(__dirname, 'epg_cache.json');
    if (fs.existsSync(epgFile)) {
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      return res.end(fs.readFileSync(epgFile, 'utf8'));
    }
    res.writeHead(200, { 'Content-Type': 'application/json' });
    return res.end('{}');
  }

  if (u.pathname === '/api/sync') {
    if (req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      return res.end(JSON.stringify(readSync()));
    }
    if (req.method === 'POST') {
      let b = '';
      req.on('data', c => b += c);
      req.on('end', () => {
        try {
          const p = JSON.parse(b), cur = readSync();
          if (p.deviceName) cur.devices[p.deviceName] = { lastSeen: Date.now() };
          if (Array.isArray(p.playlists)) cur.playlists = p.playlists;
          if (p.activeCast !== undefined) cur.activeCast = p.activeCast;
          cur.updatedAt = Date.now();
          fs.writeFileSync(SYNC_FILE, JSON.stringify(cur, null, 2));
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ ok: true, updatedAt: cur.updatedAt }));
        } catch (e) { res.writeHead(400); res.end(e.message); }
      });
      return;
    }
  }

  if (u.pathname === '/proxy') {
    global._activeStreams = (global._activeStreams || 0) + 1;
    req.on('close', () => { global._activeStreams = Math.max(0, (global._activeStreams || 1) - 1); });
    const target = u.searchParams.get('url');
    if (!target) { res.writeHead(400); return res.end('Missing url'); }
    try {
      const customUa = u.searchParams.get('ua') || UA;
      const customRef = u.searchParams.get('ref');
      const headers = { 'User-Agent': customUa, 'Accept': '*/*' };
      if (customRef) { headers['Referer'] = customRef; headers['Origin'] = new URL(customRef).origin; }
      if (req.headers.range) headers['Range'] = req.headers.range;
      const up = await fetch(target, { headers, redirect: 'follow' });
      const fUrl = up.url || target, cType = up.headers.get('content-type') || '';
      if (fUrl.includes('.m3u8') || cType.includes('mpegurl')) {
        const txt = await up.text();
        const rw = txt.split(/\r?\n/).map(ln => {
          const t = ln.trim();
          if (!t || t.startsWith('#')) return ln.replace(/URI="([^"]+)"/g, (_, uri) => `URI="/proxy?url=${encodeURIComponent(new URL(uri, fUrl).href)}"`);
          return `/proxy?url=${encodeURIComponent(new URL(t, fUrl).href)}${customRef?'&ref='+encodeURIComponent(customRef):''}${u.searchParams.get('ua')?'&ua='+encodeURIComponent(customUa):''}`;
        }).join('\n');
        res.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl; charset=utf-8', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-cache' });
        return res.end(rw);
      }
      res.writeHead(up.status, { 'Content-Type': cType || 'application/octet-stream', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-cache' });
      if (!up.body) return res.end();
      const rd = up.body.getReader();
      req.on('close', () => rd.cancel().catch(() => {}));
      while (true) { const { done, value } = await rd.read(); if (done) break; res.write(value); }
      return res.end();
    } catch (err) { if (!res.headersSent) res.writeHead(502); return res.end('Proxy: ' + err.message); }
  }

  const fp = path.join(PUBLIC_DIR, path.normalize(u.pathname === '/' ? '/index.html' : u.pathname));
  if (fp.startsWith(PUBLIC_DIR) && fs.existsSync(fp) && fs.statSync(fp).isFile()) {
    res.writeHead(200, { 'Content-Type': MIME[path.extname(fp).toLowerCase()] || 'application/octet-stream' });
    return fs.createReadStream(fp).pipe(res);
  }
  res.writeHead(404); res.end('Not Found');
}).listen(PORT, '0.0.0.0', () => console.log(`\n🚀 CastPulse TV Hazır: http://127.0.0.1:${PORT}\n`));
