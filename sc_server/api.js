import { frontJson } from './front.js';

const API = 'https://api-v2.soundcloud.com';

class ScError extends Error {
  constructor(message, status, extra = {}) {
    super(message);
    this.status = status;
    Object.assign(this, extra);
  }
}

async function scGet(pathAndParams, { ttl = 5 * 60 * 1000 } = {}) {
  const { getClientId } = await import('./clientId.js');
  const cid = await getClientId();
  const url = `${API}${pathAndParams}${pathAndParams.includes('?') ? '&' : '?'}client_id=${encodeURIComponent(cid)}`;
  const r = await frontJson(url, { accept: 'application/json, text/plain, */*' });
  if (r.status < 200 || r.status >= 300) {
    throw new ScError(r.body.slice(0, 180) || `HTTP ${r.status}`, r.status);
  }
  try {
    return JSON.parse(r.body || 'null');
  } catch {
    return r.body;
  }
}

export const search = ({ q, type = 'tracks', limit = 20, offset = 0 }) =>
  scGet(`/search/${type}?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`);

export const track = (id) => scGet(`/tracks/${id}`, { ttl: 10 * 60 * 1000 });

export const related = (id, limit = 12) =>
  scGet(`/tracks/${id}/related?limit=${limit}`);

export const user = (id) => scGet(`/users/${id}`);

export const userPlaylists = (id, limit = 50) =>
  scGet(`/users/${id}/playlists?limit=${limit}&representation=full`);

export async function userTracks(id, limit = 50, maxPages = 12) {  const collection = [];
  let href = `/users/${id}/tracks?limit=${limit}&linked_partitioning=1`;
  for (let p = 0; p < maxPages && href; p++) {
    const page = await scGet(href, { ttl: 0 });
    if (Array.isArray(page?.collection)) collection.push(...page.collection);
    else if (Array.isArray(page)) { collection.push(...page); break; }
    else break;
    const next = page?.next_href || null;
    if (!next) break;
    try {
      const u = new URL(next);
      u.searchParams.delete('client_id');
      href = `${u.pathname}?${u.searchParams.toString()}`;
    } catch { break; }
  }
  return { collection: await enrichTracks(collection) };
}

export async function playlist(id) {
  const pl = await scGet(`/playlists/${id}`, { ttl: 10 * 60 * 1000 });
  if (pl && Array.isArray(pl.tracks)) pl.tracks = await enrichTracks(pl.tracks);
  return pl;
}

async function fetchTrackFull(tid) {
  try { return await track(tid); } catch { return null; }
}

async function fetchTrackBatches(ids, size = 12) {
  const out = [];
  for (let i = 0; i < ids.length; i += size) {
    const part = await Promise.all(ids.slice(i, i + size).map(fetchTrackFull));
    out.push(...part);
  }
  return out;
}

async function enrichTracks(list) {
  const stubIds = [...new Set((list || []).filter((t) => t && t.kind === 'track' && !t.title).map((t) => t.id))];
  if (!stubIds.length) return list || [];
  const full = await fetchTrackBatches(stubIds);
  const byId = new Map(full.filter(Boolean).map((t) => [t.id, t]));
  return (list || [])
    .map((t) => (t && t.kind === 'track' && !t.title ? byId.get(t.id) : t))
    .filter(Boolean);
}

export const resolveUrl = (url) => scGet(`/resolve?url=${encodeURIComponent(url)}`);

function pickTranscoding(trackData) {
  const trans = trackData?.media?.transcodings || [];
  if (!trans.length) return { pick: null, preview: false };
  const fullDur = trackData.full_duration || trackData.duration || 0;
  const nonSnippet = trans.filter(
    (tr) => !/^snippet/i.test(tr.preset || '')
      && !/encrypted/i.test(tr.format?.protocol || '')
      && Math.abs((tr.duration || 0) - fullDur) <= 5000
  );
  const candidates = nonSnippet.length ? nonSnippet : trans.filter((tr) => !/encrypted/i.test(tr.format?.protocol || ''));
  const rank = (tr) => {
    const { protocol = '', mime_type = '' } = tr.format || {};
    if (protocol === 'hls' && /mpegurl|mp4/.test(mime_type)) return 0;
    if (protocol === 'progressive' && /mpeg/.test(mime_type)) return 1;
    if (protocol === 'hls') return 2;
    return 3;
  };
  const pick = [...candidates].sort((a, b) => rank(a) - rank(b))[0];
  const preview = nonSnippet.length === 0;
  return { pick, preview };
}

export async function trackStream(id) {
  const t = await track(id);
  if (!t || t.kind !== 'track') throw new ScError('Трек не найден', 404);

  const { pick, preview } = pickTranscoding(t);
  if (!pick) {
    throw new ScError('NO_STREAM', 404, { policy: t.policy, title: t.title });
  }

  const { getClientId } = await import('./clientId.js');
  const cid = await getClientId();
  const mediaUrl = `${pick.url}${pick.url.includes('?') ? '&' : '?'}client_id=${encodeURIComponent(
    cid
  )}&track_authorization=${encodeURIComponent(t.track_authorization || '')}`;

  const r = await frontJson(mediaUrl);
  if (r.status < 200 || r.status >= 300) throw new ScError('NO_STREAM', r.status, { title: t.title });
  let media = null;
  try {
    media = JSON.parse(r.body || 'null');
  } catch {
    throw new ScError('NO_STREAM', r.status, { title: t.title });
  }
  if (!media?.url) throw new ScError('NO_STREAM', 404, { title: t.title });

  return {
    playbackUrl: media.url,
    protocol: pick.format?.protocol || 'hls',
    mimeType: pick.format?.mime_type || 'application/vnd.apple.mpegurl',
    quality: pick.quality,
    preview,
    duration: t.duration,
    fullDuration: t.full_duration || t.duration,
    policy: t.policy,
  };
}

export async function trackWaveform() {
  return null;
}

export async function statusSummary() {
  const { status } = await import('./clientId.js');
  return status();
}
