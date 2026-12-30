import express from 'express';
import * as sc from './api.js';
import { resolveIps, UA } from './front.js';
import tls from 'node:tls';

const app = express();
const port = Number(process.env.PORT) || 3001;

app.get('/api/search', async (req, res) => {
  try {
    const q = String(req.query.q || '').trim();
    if (!q) return res.json({ collection: [], total: 0 });
    const r = await sc.search({
      q,
      type: 'tracks',
      limit: 20,
      offset: 0,
    });
    res.json(r);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

app.get('/api/tracks/:id/stream', async (req, res) => {
  try {
    const r = await sc.trackStream(parseInt(req.params.id, 10));
    res.json(r);
  } catch (e) {
    res.status(500).json({ error: e.message });
  }
});

app.get('/api/audio/:id', async (req, res) => {
  try {
    const stream = await sc.trackStream(parseInt(req.params.id, 10));
    const data = await fetchBinary(stream.playbackUrl);
    res.set('Content-Type', stream.mimeType || 'audio/mpeg');
    res.set('Content-Length', String(data.length));
    res.set('Accept-Ranges', 'bytes');
    res.send(data);
  } catch (e) {
    res.status(502).json({ error: e.message });
  }
});

async function fetchBinary(url) {
  const u = new URL(url);
  const ips = await resolveIps(u.hostname);
  const ip = (ips && ips[0]) || '3.164.206.8';

  const sock = await new Promise((resolve, reject) => {
    const s = tls.connect({
      host: ip,
      port: 443,
      servername: u.hostname,
      rejectUnauthorized: false,
    });
    s.once('secureConnect', () => resolve(s));
    s.once('error', reject);
  });

  const path = u.pathname || '/';
  const search = u.search || '';
  sock.write(
    `GET ${path}${search} HTTP/1.1\r\nHost: ${u.hostname}\r\nConnection: close\r\nUser-Agent: ${UA}\r\nAccept: */*\r\n\r\n`
  );

  return new Promise((resolve, reject) => {
    const chunks = [];
    let gotHeaders = false;
    let headerEnd = -1;

    sock.on('data', (chunk) => {
      if (!gotHeaders) {
        const str = chunk.toString('latin1');
        const idx = str.indexOf('\r\n\r\n');
        if (idx !== -1) {
          gotHeaders = true;
          const bodyStart = idx + 4;
          const body = chunk.slice(bodyStart);
          if (body.length) chunks.push(body);
        }
      } else {
        chunks.push(chunk);
      }
    });

    sock.on('end', () => resolve(Buffer.concat(chunks)));
    sock.on('error', reject);
    sock.setTimeout(60000, () => {
      sock.destroy();
      reject(new Error('audio fetch timeout'));
    });
  });
}

app.listen(port, () => {
  console.log(`[sc_server] SoundCloud DNS proxy: http://localhost:${port}`);
});
