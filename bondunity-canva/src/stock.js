/* Free-licensed image pool. Only archives with REAL keyless JSON APIs are
   wired — sites without a public API (or requiring personal keys) cannot be
   searched programmatically, so they are deliberately not listed.
   Sources: Wikimedia Commons, Openverse, NASA Image Library,
   Art Institute of Chicago, The Met Open Access. All CORS-enabled, no keys. */

const BLOCKLIST = [
  'porn', 'porno', 'xxx', 'sex', 'sexy', 'erotic', 'erotica', 'nude', 'naked',
  'fetish', 'bdsm', 'hentai', 'escort', 'brothel', 'genital', 'intercourse',
];
const BLOCK_RE = new RegExp(`\\b(${BLOCKLIST.join('|')})\\b`, 'i');

export function isBlocked(title) {
  return BLOCK_RE.test(String(title || ''));
}

async function getJSON(url, timeoutMs = 12000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(url, { signal: ctl.signal });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return await r.json();
  } finally {
    clearTimeout(t);
  }
}

const cleanTitle = (t) => String(t || 'Untitled')
  .replace(/^File:/, '').replace(/_/g, ' ').replace(/\.[a-z0-9]+$/i, '').slice(0, 80);

/* ---------- providers: search(q, { limit, page, key }) -> { items, hasMore } ---------- */

async function searchCommons(q, { limit, page }) {
  const per = Math.min(50, Math.max(1, limit));
  const offset = (Math.max(1, page) - 1) * per;
  const url =
    'https://commons.wikimedia.org/w/api.php?action=query&format=json&origin=*' +
    `&generator=search&gsrsearch=${encodeURIComponent(q + ' filetype:bitmap')}` +
    `&gsrnamespace=6&gsrlimit=${per}&sroffset=${offset}` +
    '&prop=imageinfo&iiprop=url|size&iiurlwidth=400';
  const d = await getJSON(url);
  const pages = d?.query?.pages ? Object.values(d.query.pages) : [];
  const items = [];
  for (const p of pages) {
    const info = p?.imageinfo?.[0];
    if (!info?.url) continue;
    const title = cleanTitle(p.title);
    if (isBlocked(title)) continue;
    items.push({
      id: 'commons:' + p.pageid, title,
      thumb: info.thumburl || info.url, full: info.url,
      w: info.width || 800, h: info.height || 600, credit: 'Wikimedia Commons',
    });
  }
  return { items, hasMore: !!(d?.continue || items.length >= per) };
}

async function searchOpenverse(q, { limit, page, key }) {
  const per = Math.min(50, Math.max(1, limit));
  const headers = key ? { Authorization: `Bearer ${key}` } : {};
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 12000);
  let r;
  try {
    r = await fetch(
      `https://api.openverse.org/v1/images/?q=${encodeURIComponent(q)}&page_size=${per}&page=${Math.max(1, page)}&filter_dead=false`,
      { headers, signal: ctl.signal }
    );
  } finally {
    clearTimeout(t);
  }
  if (r.status === 401 || r.status === 429) throw new Error('rate-limited');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const d = await r.json();
  const items = [];
  for (const it of d?.results || []) {
    const title = cleanTitle(it.title);
    if (!it.url || isBlocked(title)) continue;
    items.push({
      id: 'ov:' + it.id, title,
      thumb: it.thumbnail || it.url, full: it.url,
      w: it.width || 800, h: it.height || 600, credit: 'Openverse',
    });
  }
  return { items, hasMore: !!d?.next };
}

async function searchNasa(q, { limit, page }) {
  const per = Math.min(50, Math.max(1, limit));
  const d = await getJSON(
    `https://images-api.nasa.gov/search?q=${encodeURIComponent(q)}&media_type=image&page_size=${per}&page=${Math.max(1, page)}`
  );
  const hits = d?.collection?.items || [];
  const items = [];
  for (const it of hits) {
    const meta = it?.data?.[0];
    const link = it?.links?.[0]?.href;
    if (!link) continue;
    const title = cleanTitle(meta?.title);
    if (isBlocked(title)) continue;
    items.push({
      id: 'nasa:' + (it?.data?.[0]?.nasa_id || link), title,
      thumb: link, full: link,
      w: 1024, h: 768, credit: 'NASA',
    });
  }
  const total = d?.collection?.metadata?.total_hits || 0;
  return { items, hasMore: total > Math.max(1, page) * per };
}

async function searchAic(q, { limit, page }) {
  const per = Math.min(50, Math.max(1, limit));
  const d = await getJSON(
    'https://api.artic.edu/api/v1/artworks/search?' +
    `q=${encodeURIComponent(q)}&page=${Math.max(1, page)}&limit=${per}` +
    '&fields=id,title,image_id,is_public_domain,thumbnail&page%5Bsize%5D=' + per
  );
  const items = [];
  for (const a of d?.data || []) {
    if (!a?.is_public_domain || !a?.image_id) continue;
    const title = cleanTitle(a.title);
    if (isBlocked(title)) continue;
    items.push({
      id: 'aic:' + a.id, title,
      thumb: `https://www.artic.edu/iiif/2/${a.image_id}/full/300,/0/default.jpg`,
      full: `https://www.artic.edu/iiif/2/${a.image_id}/full/1200,/0/default.jpg`,
      w: 1200, h: 900, credit: 'Art Institute of Chicago',
    });
  }
  const totalPages = d?.pagination?.total_pages || 1;
  return { items, hasMore: Math.max(1, page) < totalPages };
}

async function searchMet(q, { limit, page }) {
  const d = await getJSON(
    'https://collectionapi.metmuseum.org/public/collection/v1/search' +
    `?isPublicDomain=true&q=${encodeURIComponent(q)}`
  );
  const ids = Array.isArray(d?.objectIDs) ? d.objectIDs : [];
  const per = Math.min(20, Math.max(1, limit));
  const slice = ids.slice((Math.max(1, page) - 1) * per, Math.max(1, page) * per);
  const settled = await Promise.allSettled(
    slice.map((id) => getJSON(`https://collectionapi.metmuseum.org/public/collection/v1/objects/${id}`, 10000))
  );
  const items = [];
  for (const s of settled) {
    if (s.status !== 'fulfilled') continue;
    const o = s.value;
    if (!o?.isPublicDomain || !o?.primaryImageSmall) continue;
    const title = cleanTitle(o.title);
    if (isBlocked(title)) continue;
    items.push({
      id: 'met:' + o.objectID, title,
      thumb: o.primaryImageSmall, full: o.primaryImage || o.primaryImageSmall,
      w: 1000, h: 1000, credit: 'The Met',
    });
  }
  return { items, hasMore: Math.max(1, page) * per < ids.length };
}

const PROVIDER_FNS = [searchCommons, searchOpenverse, searchNasa, searchAic, searchMet];

/**
 * Merged pool search. count = 20/50/100 results, page = 1-based.
 * Round-robins the archives so every page mixes sources; dedupes by URL.
 */
export async function searchPool(query, { count = 20, page = 1, key } = {}) {
  const q = String(query || '').trim();
  if (!q) return { items: [], hasMore: false };
  const want = Math.min(100, Math.max(1, count));
  const per = Math.max(2, Math.ceil(want / PROVIDER_FNS.length));
  const settled = await Promise.allSettled(
    PROVIDER_FNS.map((fn) => fn(q, { limit: per, page: Math.max(1, page), key }))
  );
  const buckets = settled.map((s) => (s.status === 'fulfilled' ? s.value : { items: [], hasMore: false }));
  const seen = new Set();
  const items = [];
  let progress = true;
  while (items.length < want && progress) {
    progress = false;
    for (const b of buckets) {
      const it = b.items.shift();
      if (!it) continue;
      progress = true;
      if (seen.has(it.full)) continue;
      seen.add(it.full);
      items.push(it);
      if (items.length >= want) break;
    }
  }
  return { items, hasMore: buckets.some((b) => b.hasMore || b.items.length > 0) };
}
