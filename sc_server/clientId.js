import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { front, frontJson, UA } from './front.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const cacheFile = path.join(here, '..', '.client-id.cache.json');

const startPages = [
  'https://soundcloud.com/',
  'https://soundcloud.com/discover',
  'https://m.soundcloud.com/',
];

const clientIdRe = /client_id["']?\s*[:=]\s*["']([a-zA-Z0-9_-]{23,40})["']/g;
const assetRe = /https:\/\/a-v2\.sndcdn\.com\/assets\/[a-zA-Z0-9._/-]+\.js/g;

let cached = null;
let pendingPromise = null;

async function fetchText(url, extraHeaders = {}) {
  if (url.startsWith('https://a-v2.sndcdn.com/')) {
    const res = await fetch(url, {
      headers: { 'User-Agent': UA, Accept: '*/*', ...extraHeaders },
      signal: AbortSignal.timeout(20000),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status} ${url}`);
    return res.text();
  }
  const r = await frontJson(url, { accept: 'text/html,*/*', ...extraHeaders }, 30000);
  if (r.status < 200 || r.status >= 300) throw new Error(`HTTP ${r.status} ${url}`);
  return r.body;
}

function frontDefaultUA() {
  return undefined;
}

async function checkId(id) {
  const url = `https://api-v2.soundcloud.com/search?limit=1&offset=0&q=hi&client_id=${encodeURIComponent(id)}`;
  try {
    const r = await frontJson(url, { accept: 'application/json' }, 15000);
    return r.status === 200 && Array.isArray(JSON.parse(r.body || '{}').collection);
  } catch {
    return false;
  }
}

function collectIds(text, into) {
  clientIdRe.lastIndex = 0;
  let m;
  while ((m = clientIdRe.exec(text))) into.add(m[1]);
}

async function extractFromSite() {
  const found = new Set();
  let lastErr = null;
  for (const page of startPages) {
    try {
      const html = await fetchText(page, { Accept: 'text/html,*/*' });
      collectIds(html, found);
      const assets = [...new Set(html.match(assetRe) || [])];
      for (let i = 0; i < assets.length && found.size < 8; i += 8) {
        const batch = assets.slice(i, i + 8);
        const texts = await Promise.allSettled(batch.map((u) => fetchText(u, { Accept: '*/*' })));
        for (const t of texts) {
          if (t.status === 'fulfilled') collectIds(t.value, found);
        }
      }
      if (found.size >= 3) break;
    } catch (e) {
      lastErr = e;
    }
  }
  if (!found.size && lastErr) throw lastErr;
  return [...found];
}

async function discover() {
  let lastErr = null;
  let candidates = [];
  try {
    candidates = await extractFromSite();
  } catch (e) {
    lastErr = e;
  }
  candidates.push('39AVoiZVrdvJEMFLH8T0c5WGshQaAPRJ', 'a3e059563d7fd3372b49b37f00a00bcf');

  const uniq = [...new Set(candidates)].slice(0, 20);
  const results = await Promise.all(uniq.map((id) => checkId(id)));
  const idx = results.findIndex(Boolean);
  if (idx !== -1) {
    const ok = uniq[idx];
    cached = { id: ok, at: Date.now() };
    await fs.writeFile(cacheFile, JSON.stringify(cached)).catch(() => {});
    return ok;
  }
  throw new Error(
    `Не удалось получить рабочий client_id от SoundCloud${lastErr ? ` (${lastErr.message})` : ''}`
  );
}

export async function getClientId(force = false) {
  if (!force && cached) return cached.id;
  if (pendingPromise) return pendingPromise;

  if (!force) {
    try {
      const saved = JSON.parse(await fs.readFile(cacheFile, 'utf8'));
      if (saved?.id && (await checkId(saved.id))) {
        cached = { id: saved.id, at: Date.now() };
        return cached.id;
      }
    } catch {}
  }

  pendingPromise = discover().finally(() => {
    pendingPromise = null;
  });
  return pendingPromise;
}

export async function invalidate(oldId) {
  if (!oldId || !cached || cached.id === oldId) {
    cached = null;
    await fs.rm(cacheFile, { force: true }).catch(() => {});
  }
  return getClientId(true);
}

export async function status() {
  const id = cached?.id || (await getClientId());
  return { id, fresh: !!cached };
}
