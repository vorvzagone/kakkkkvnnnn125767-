import http2 from 'node:http2';
import tls from 'node:tls';
import dns from 'node:dns/promises';

const SNI_HOST = 'a-v2.sndcdn.com';
const EDGE_FALLBACK = ['3.164.206.8', '3.164.206.33', '3.164.206.84', '3.164.206.34'];
export const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';

const DEFAULT_HEADERS = {  'user-agent': UA,
  accept: 'application/json, text/plain, */*',
  'accept-language': 'en-US,en;q=0.9',
};

const dnsCache = new Map();
const DNS_TTL = 10 * 60 * 1000;

let edgeRotation = 0;

export async function resolveIps(name) {
  const hit = dnsCache.get(name);
  if (hit && Date.now() - hit.at < DNS_TTL) return hit.ips;

  let ips = [];
  try {
    const r = await dns.resolve4(name);
    if (Array.isArray(r) && r.length) ips = r;
  } catch {}

  if (!ips.length) {
    for (const resolver of [
      `https://8.8.8.8/resolve?name=${name}&type=A`,
      `https://1.1.1.1/dns-query?name=${name}&type=A`,
    ]) {
      try {
        const res = await fetch(resolver, {
          headers: { Accept: 'application/dns-json' },
          signal: AbortSignal.timeout(12000),
        });
        const j = await res.json();
        const found = (j.Answer || []).filter((a) => a.type === 1).map((a) => a.data);
        if (found.length) {
          ips = found;
          break;
        }
      } catch {}
    }
  }
  if (ips.length) dnsCache.set(name, { ips, at: Date.now() });
  return ips;
}

function nextEdge(ips) {
  if (!ips || !ips.length) return EDGE_FALLBACK[edgeRotation % EDGE_FALLBACK.length];
  return ips[edgeRotation % ips.length];
}

function rotate() {
  edgeRotation++;
}

class FrontHost {
  constructor(authority) {
    this.authority = authority;
    this.session = null;
    this.connecting = null;
  }

  async ensure() {
    if (this.session && !this.session.closed && !this.session.destroyed) return;
    if (this.connecting) return this.connecting;

    this.connecting = (async () => {
      const ips = await resolveIps(SNI_HOST);
      const ip = nextEdge(ips);

      const sock = await new Promise((resolve, reject) => {
        const s = tls.connect({
          host: ip,
          port: 443,
          servername: SNI_HOST,
          ALPNProtocols: ['h2'],
          rejectUnauthorized: false,
          timeout: 15000,
        });
        const fail = (e) => { s.destroy(); reject(e); };
        s.once('secureConnect', () => resolve(s));
        s.once('error', fail);
        s.once('timeout', () => fail(new Error('TLS timeout')));
      });

      let proto = sock.alpnProtocol;
      if (proto !== 'h2') {
        sock.destroy();
        throw new Error('no h2 ALPN');
      }

      const session = http2.connect(`https://${this.authority}`, { createConnection: () => sock });
      session.on('error', () => {
        this.session = null;
        try { session.destroy(); } catch {}
      });
      session.on('close', () => {
        if (this.session === session) this.session = null;
      });
      this.session = session;
    })();

    try {
      await this.connecting;
    } finally {
      this.connecting = null;
    }
  }

  async send(path, headers = {}, timeoutMs = 25000) {
    let lastErr = null;
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        await this.ensure();
        const session = this.session;
        if (!session) throw new Error('no session');

        const req = session.request({
          ':method': 'GET',
          ':path': path,
          ':authority': this.authority,
          ...DEFAULT_HEADERS,
          ...headers,
        });

        const result = await new Promise((resolve, reject) => {
          const timer = setTimeout(() => {
            req.close(http2.constants.NGHTTP2_CANCEL);
            reject(new Error('request timeout'));
          }, timeoutMs);
          let status = 0;
          let respHeaders = {};
          let body = '';
          req.on('response', (h) => {
            status = h[':status'];
            respHeaders = h;
          });
          req.on('data', (d) => { body += d; });
          req.on('end', () => {
            clearTimeout(timer);
            resolve({ status, headers: respHeaders, body });
          });
          req.on('error', (e) => {
            clearTimeout(timer);
            reject(e);
          });
        });

        if (result.status >= 500) throw new Error(`upstream ${result.status}`);
        return result;
      } catch (e) {
        lastErr = e;
        if (this.session) { try { this.session.close(); } catch {} }
        this.session = null;
        rotate();
      }
    }
    throw new Error(`front transport failed (${this.authority}${path.split('?')[0]}): ${lastErr?.message}`);
  }
}

const hosts = new Map();

export function front(authority) {
  let h = hosts.get(authority);
  if (!h) {
    h = new FrontHost(authority);
    hosts.set(authority, h);
  }
  return h;
}

export async function frontJson(url, headers = {}, timeoutMs = 25000) {
  const u = new URL(url);
  const h = front(u.hostname);
  const r = await h.send(u.pathname + u.search, headers, timeoutMs);
  return r;
}
