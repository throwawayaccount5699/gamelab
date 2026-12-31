// The browser half of scripts/web_look.py, which starts it: open each page at each width and measure it.
// Reads {urls, widths, chrome, profile, cdp, script} as JSON on stdin, writes one JSON line a page and width.
// A failure is one line on stderr and exit 1. No package: Node 22 has WebSocket and fetch.
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { readFileSync } from 'node:fs';

const PAGE_MS = 60_000, LOAD_MS = 30_000, IDLE_MS = 5_000;

// Resolves to true, or to false after ms.
const within = (promise, ms) => {
  let timer;
  return Promise.race([promise.then(() => true), new Promise(r => { timer = setTimeout(r, ms, false); })]).finally(() => clearTimeout(timer));
};

async function start(chrome, profile) {
  const child = spawn(chrome, ['--headless', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run',
    '--disable-background-networking', '--disable-gpu', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  let said = '';
  const port = new Promise((res, rej) => {
    child.on('error', e => rej(new Error(`the browser did not start: ${e.message}`)));
    child.on('close', () => rej(new Error(`the browser ended: ${said.trim().split('\n').pop()}`)));
    child.stderr.on('data', d => {
      said = (said + d).slice(-4000);
      const m = said.match(/DevTools listening on ws:\/\/[^/]*:(\d+)\//);
      if (m) res(+m[1]);
    });
  });
  const stop = async () => {
    if (child.pid === undefined || child.exitCode !== null || child.signalCode !== null) return;
    const gone = once(child, 'exit');
    child.kill();
    if (!await within(gone, 5_000)) { child.kill('SIGKILL'); await gone; }
  };
  try {
    if (!await within(port, LOAD_MS)) throw new Error('the browser named no port in 30 s');
  } catch (e) { await stop(); throw e; }
  return { port: await port, stop };
}

// Runs in the page: resolves when nothing has changed in it for 300 ms, or after 5 s.
const QUIET = `new Promise(done => {
  const end = () => { seen.disconnect(); clearTimeout(still); clearTimeout(cap); document.fonts.ready.then(() => requestAnimationFrame(() => done())); };
  let still = setTimeout(end, 300);
  const cap = setTimeout(end, 5000);
  const seen = new MutationObserver(() => { clearTimeout(still); still = setTimeout(end, 300); });
  seen.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
})`;

// Runs in the page. It knows elements and roles, and no class name of the site.
async function measure(width, height, quiet) {
  const box = e => e.getBoundingClientRect();
  const seen = e => { const r = box(e); return r.width > 1 && r.height > 1 && r.right > 0 && r.bottom > 0 && e.checkVisibility({ visibilityProperty: true }); };
  const name = e => (e.tagName.toLowerCase() + (e.id && '#' + e.id) + [...e.classList].map(c => '.' + c).join('')).slice(0, 60);
  const all = (query, root = document) => [...root.querySelectorAll(query)].filter(seen);
  const NAV = 'nav, [role=navigation]';
  scrollTo({ top: 0, behavior: 'instant' });

  // a link is as large as what is in it, a field as large as its label
  const small = e => {
    const parts = [e, ...e.querySelectorAll('*'), ...(e.labels || [])].map(box);
    return Math.max(...parts.map(r => r.height)) < 43.5 || Math.max(...parts.map(r => r.width)) < 23.5;
  };
  const targets = all('a[href], button, summary, input, select, textarea, [role=button], [role=link], [role=tab], [role=checkbox], [role=switch], [role=combobox]');
  const smalls = targets.filter(small);

  const scale = e => { const m = e instanceof SVGGraphicsElement && e.getScreenCTM(); return m ? Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)) : 1; };
  const tiny = all('body *').filter(e => !e.matches('script, style, noscript') && [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())
    && parseFloat(getComputedStyle(e).fontSize) * scale(e) < 11.95);

  const nav = all(NAV)[0];
  let lines = 0, bottom = -Infinity;
  for (const r of nav ? targets.filter(e => nav.contains(e)).map(box).sort((a, b) => a.top - b.top) : []) {
    if (r.top >= bottom - 1) { lines++; bottom = r.bottom; } else bottom = Math.max(bottom, r.bottom);
  }

  const pinned = (e, end) => { for (; e && e !== end; e = e.parentElement) if (['sticky', 'fixed'].includes(getComputedStyle(e).position)) return true; return false; };
  const atTop = () => nav && pinned(nav) && box(nav).top < height / 2; // a bar at the foot of a phone covers no head
  const navEnd = () => atTop() ? Math.max(0, box(nav).bottom) : 0;
  const TABLE = 'table, [role=table], [role=grid]';
  const heads = all(TABLE).flatMap(table => {
    const own = q => all(q, table).filter(e => e.closest(TABLE) === table);
    const rows = own('tr, [role=row]');
    let cells = own('thead th, thead td, [role=columnheader]');
    if (!cells.length && rows[0] && [...rows[0].children].every(c => c.tagName === 'TH')) cells = [...rows[0].children];
    const row = rows.find(r => !cells.some(c => r.contains(c)));
    return cells.length && row ? [{ table, cells, row, sticky: cells.some(c => pinned(c, table)) }] : [];
  });
  const head = h => { const rs = h.cells.map(box); return { top: Math.min(...rs.map(r => r.top)), bottom: Math.max(...rs.map(r => r.bottom)) }; };
  const underNav = h => { const r = head(h), n = atTop() && box(nav); return !!n && r.top < n.bottom - 1 && r.bottom > n.top + 1; };
  // the part of a table that the boxes around it let through
  const shown = table => {
    let { top, bottom } = box(table);
    for (let e = table.parentElement; e && e !== document.body; e = e.parentElement) {
      if (getComputedStyle(e).overflowY !== 'visible') { const r = box(e); top = Math.max(top, r.top); bottom = Math.min(bottom, r.bottom); }
    }
    return { top, bottom };
  };
  // a sticky head stays in the nearest box that scrolls, and leaves the window with that box
  const boxed = table => { for (let e = table.parentElement; e && e !== document.body; e = e.parentElement) if (!['visible', 'clip'].includes(getComputedStyle(e).overflowY)) return true; return false; };
  for (const h of heads) { h.covered = underNav(h); h.over = head(h).bottom > box(h.row).top + 1; }

  const root = document.documentElement;
  const found = {
    address: location.href,
    status: performance.getEntriesByType('navigation')[0]?.responseStatus ?? 0,
    // on a phone the page can grow the window, so the width that was asked for counts
    sideScroll: Math.max(0, root.scrollWidth - Math.min(width, root.clientWidth)),
    targets: targets.length, small: smalls.map(name), smallInNav: smalls.filter(e => e.closest(NAV)).map(name),
    tiny: tiny.map(name), navHeight: nav ? Math.round(box(nav).height) : 0, navLines: lines,
    current: document.querySelectorAll(':is(nav, [role=navigation]) [aria-current]:not([aria-current=false])').length,
  };

  // shortcut: one scroll of the window, so a table that is not on the screen at 900 px is left out of `kept`; scroll to each table when a page needs it
  scrollTo({ top: 900, behavior: 'instant' });
  await quiet();
  found.scrolled = Math.round(scrollY);
  found.heads = heads.map(h => {
    const r = head(h), t = shown(h.table), end = navEnd();
    const visible = r.bottom > end + 1 && r.top < height;
    const inView = t.top < height && t.bottom > end + (r.bottom - r.top) + 1;
    return {
      name: name(h.table), sticky: h.sticky, over: h.over, covered: h.covered || (h.sticky && inView && underNav(h)),
      kept: inView && (visible || !h.sticky || !boxed(h.table)) ? visible : null,
    };
  });
  return found;
}

async function look(port, url, width, script) {
  const tab = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  const pending = new Map(), reached = new Set(), waiting = new Map();
  const violations = [];
  let id = 0;
  const send = (method, params = {}) => new Promise((res, rej) => { pending.set(++id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  const until = key => reached.has(key) ? Promise.resolve() : new Promise(r => waiting.set(key, r));
  const run = async expression => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description?.split('\n')[0] || r.exceptionDetails.text);
    return r.result.value;
  };
  const work = async () => {
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error('the browser closed the tab')); });
    ws.onclose = () => { for (const p of pending.values()) p.rej(new Error('the browser closed the tab')); };
    ws.onmessage = m => {
      const d = JSON.parse(m.data);
      if (d.method === 'Page.lifecycleEvent') { const key = `${d.params.loaderId} ${d.params.name}`; reached.add(key); waiting.get(key)?.(); }
      // the page's own securitypolicyviolation event misses some of the attributes in the markup
      const csp = d.method === 'Audits.issueAdded' && d.params.issue.details.contentSecurityPolicyIssueDetails;
      if (csp) violations.push(`${csp.violatedDirective} ${csp.blockedURL || 'inline'}`);
      if (!d.id) return;
      const p = pending.get(d.id); pending.delete(d.id);
      d.error ? p.rej(new Error(d.error.message)) : p.res(d.result);
    };
    const mobile = width < 640, height = mobile ? 844 : 800;
    await send('Page.enable');
    await send('Audits.enable');
    await send('Page.setLifecycleEventsEnabled', { enabled: true });
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
    await send('Emulation.setTouchEmulationEnabled', { enabled: mobile });
    const { loaderId, errorText } = await send('Page.navigate', { url });
    if (errorText) throw new Error(errorText);
    if (!await within(until(`${loaderId} load`), LOAD_MS)) throw new Error('not loaded in 30 s');
    const settled = await within(until(`${loaderId} networkIdle`), IDLE_MS);
    await run(QUIET);
    const extra = script ? await run(script) : null;
    return { url, width, settled, extra, violations, ...await run(`(${measure})(${width}, ${height}, () => ${QUIET})`) };
  };
  let found;
  const job = work().then(r => { found = r; });
  try {
    if (!await within(job, PAGE_MS)) throw new Error('not measured in 60 s');
  } catch (e) { throw new Error(`${url} at ${width}: ${e.message}`); } finally {
    job.catch(() => {});
    await fetch(`http://127.0.0.1:${port}/json/close/${tab.id}`).catch(() => {});
    ws.close();
  }
  return found;
}

const ask = JSON.parse(readFileSync(0, 'utf8'));
let browser;
try {
  browser = ask.cdp ? { port: ask.cdp, stop() {} } : await start(ask.chrome, ask.profile);
  for (const url of ask.urls) for (const width of ask.widths) console.log(JSON.stringify(await look(browser.port, url, width, ask.script)));
} catch (e) {
  console.error(e.message.replace(/\s+/g, ' '));
  process.exitCode = 1;
} finally { await browser?.stop(); }
