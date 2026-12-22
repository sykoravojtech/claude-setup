// Browser test: headless Chrome over DevTools (no npm packages). Run: node tests/e2e.mjs
// Checks a text comment, an Alt-click comment, Accept, a Claude reply shown by polling, and pins that re-anchor on reload.
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const tool = join(dirname(fileURLToPath(import.meta.url)), '..', 'scripts', 'review.py');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const assert = (ok, msg) => { if (!ok) throw new Error('FAIL: ' + msg); };
const t = mkdtempSync(join(tmpdir(), 'rv-e2e-'));
writeFileSync(join(t, 'page.html'), `<!doctype html><html><head><title>e2e</title><style>main{max-width:700px;margin:0 auto}</style></head><body><main>
<h1>Plan</h1>
<p id="target">The copper kettle is not named anywhere in this paragraph.</p>
<p>The tea is cold today.</p>
<table><tr><td id="cell">Row one cell</td><td>two</td></tr></table>
</main></body></html>`);
writeFileSync(join(t, 'edits.json'), JSON.stringify({ title: 'e2e', edits: [{ id: 'live', old: 'is cold today.', new: 'boils now.', why: 'Stale.' }, { id: 'style', old: 'max-width:700px', new: 'max-width:720px' }] }));
const dir = join(t, 'rv');
execFileSync('python3', ['-I', tool, 'build', join(t, 'page.html'), join(t, 'edits.json'), '--dir', dir]);

const srv = spawn('python3', ['-I', tool, 'serve', dir, '--port', '0']);
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0', `--user-data-dir=${t}/prof`, '--window-size=1600,1200', 'about:blank']);
try {
  const url = await new Promise((res) => srv.stdout.on('data', (d) => res(String(d).trim().split(' ').pop())));
  const wsUrl = await new Promise((res) => chrome.stderr.on('data', (d) => { const m = String(d).match(/ws:\/\/\S+/); if (m) res(m[0]); }));
  const port = new URL(wsUrl).port;
  const page = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find((x) => x.type === 'page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0;
  const pending = new Map();
  ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
  const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result.result.value;
  };
  const state = async () => (await fetch(url + 'api/state')).json();
  await send('Page.enable');
  await send('Page.navigate', { url });
  await sleep(1500);

  // 0. unsaved work from the first page version (localStorage) is imported on load, then the local copy is removed
  const meta = JSON.parse(readFileSync(join(dir, 'meta.json'), 'utf8'));
  const old = { changes: { live: { decision: 'reject', h: meta.changes[0].h, comment: 'old note' } }, general: 'old general' };
  await ev(`localStorage.setItem(${JSON.stringify('rv:' + meta.source)}, ${JSON.stringify(JSON.stringify(old))})`);
  await send('Page.reload');
  await sleep(1800);
  let st0 = await (await fetch(url + 'api/state')).json();
  assert(st0.changes.live?.decision === 'reject' && st0.changes.live.thread.some((m) => m.text === 'old note'), 'the old decision and comment are imported: ' + JSON.stringify(st0.changes));
  assert(st0.general.thread.some((m) => m.text === 'old general'), 'the old general comment is imported');
  assert(await ev(`localStorage.getItem(${JSON.stringify('rv:' + meta.source)}) === null`), 'the local copy is removed after the import');

  // 0b. a change inside <style> has no mark: its card says so plainly and sits below the sticky bar, after change 1
  const sc = await ev(`(() => { const c = [...document.querySelectorAll('.rv-card')].find((c) => c.querySelector('.rv-num')?.textContent === '2');
    const one = [...document.querySelectorAll('.rv-card')].find((c) => c.querySelector('.rv-num')?.textContent === '1');
    return { label: !!c.querySelector('.rv-silent'), warn: !!c.querySelector(':scope > .rv-stale'), top: c.getBoundingClientRect().top + scrollY,
      bar: document.querySelector('header').getBoundingClientRect().bottom, after: c.offsetTop >= one.offsetTop + one.offsetHeight,
      css: getComputedStyle(document.querySelector('main')).maxWidth }; })()`);
  assert(sc.label && !sc.warn, 'a style change gets the plain label, not the warning: ' + JSON.stringify(sc));
  assert(sc.top >= sc.bar && sc.after, 'the style card sits below the bar and after card 1: ' + JSON.stringify(sc));
  assert(sc.css === '720px', 'the edited CSS still applies in the review: ' + sc.css);

  // 1. select "copper kettle" and comment on it
  await ev(`(() => { const tn = document.getElementById('target').firstChild; const r = document.createRange(); r.setStart(tn, 4); r.setEnd(tn, 17);
    const s = getSelection(); s.removeAllRanges(); s.addRange(r); document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true })); })()`);
  await sleep(200);
  assert(await ev(`!document.getElementById('rv-fab').hidden`), 'the Comment button shows for a selection');
  await ev(`document.getElementById('rv-fab').click()`);
  await ev(`(() => { document.querySelector('.rv-draft textarea').value = 'Say how big it is.'; document.querySelector('.rv-draft .rv-primary').click(); })()`);
  await sleep(600);
  let st = await state();
  assert(st.notes[0]?.anchor.quote === 'copper kettle', 'the text comment saves its quote: ' + JSON.stringify(st.notes[0]));
  assert(await ev(`[...document.querySelectorAll('mark.rv-pin[data-n="c1"]')].map((m) => m.textContent).join('') === 'copper kettle'`), 'the text comment is pinned on the page');

  // 2. Alt-click a table cell and comment on it
  await ev(`document.getElementById('cell').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, altKey: true }))`);
  await ev(`(() => { document.querySelector('.rv-draft textarea').value = 'Split this cell.'; document.querySelector('.rv-draft .rv-primary').click(); })()`);
  await sleep(600);
  assert(await ev(`document.querySelectorAll('.rv-draft').length === 0`), 'no draft card is left after Save');
  // Cancel removes the draft card and the outline
  await ev(`document.querySelector('h1').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, altKey: true }))`);
  await ev(`document.querySelector('.rv-draft .rv-cancel').click()`);
  await sleep(200);
  assert(await ev(`document.querySelectorAll('.rv-draft').length === 0 && !document.querySelector('h1').classList.contains('rv-pinned')`), 'Cancel removes the draft card and the outline');
  st = await state();
  assert(st.notes.length === 2, 'Cancel saves nothing');
  assert(st.notes[1]?.anchor.kind === 'element' && st.notes[1].anchor.quote === 'Row one cell', 'the element comment saves: ' + JSON.stringify(st.notes[1]));

  // 3. accept the proposed change
  await ev(`document.querySelector('.rv-card button[data-a=accept]').click()`);
  await sleep(500);
  st = await state();
  assert(st.changes.live?.decision === 'accept', 'Accept saves');

  // 4. Claude replies from the CLI; the page shows it without a reload
  execFileSync('python3', ['-I', tool, 'reply', dir, 'c1', 'Done: added the size.']);
  let seen = false;
  for (let i = 0; i < 14 && !seen; i++) { await sleep(500); seen = await ev(`[...document.querySelectorAll('.rv-msg.claude')].some((m) => m.textContent.includes('Done: added the size.'))`); }
  assert(seen, "Claude's reply appears by polling");
  assert(await ev(`document.querySelector('.rv-wait').hidden === false && document.querySelector('.rv-wait').textContent.startsWith('3 ')`), 'three threads wait for Claude: c2, the imported note and the imported general comment');

  // 4b. once Claude answers the change's thread, the accepted card fades to one line; Undo clears the decision
  execFileSync('python3', ['-I', tool, 'reply', dir, 'live', 'Noted.']);
  execFileSync('python3', ['-I', tool, 'reply', dir, 'general', 'Noted.']);
  let faded = false;
  for (let i = 0; i < 24 && !faded; i++) { await sleep(500); faded = await ev(`document.querySelector('.rv-card:not(.rv-note-card)').classList.contains('faded')`); }
  if (!faded) console.error('card:', await ev(`document.querySelector('.rv-card:not(.rv-note-card)').className`), 'state:', JSON.stringify((await state()).changes.live));
  assert(faded, 'an accepted card with no open thread fades');
  await ev(`document.querySelector('.rv-card:not(.rv-note-card) .rv-undo').click()`);
  await sleep(500);
  assert((await state()).changes.live.decision === null, 'Undo clears the decision');
  await ev(`document.querySelector('.rv-card button[data-a=accept]').click()`);
  await sleep(500);
  // an accepted change shows only its result; opening its card shows the marks again, closing hides them
  const delShown = () => ev(`getComputedStyle(document.querySelector('del.rv[data-c="live"]')).display !== 'none'`);
  assert(!(await delShown()), 'an accepted change hides its removed text');
  await ev(`document.querySelector('.rv-card:not(.rv-note-card) .rv-h').click()`);
  await sleep(200);
  assert(await delShown(), 'opening the accepted card shows the marks again');
  await ev(`document.querySelector('h1').click()`);
  await sleep(200);
  assert(!(await delShown()), 'a click outside the opened card closes it and shows the result only again');

  // 4c. a rebuild reloads the page by itself and keeps the scroll position
  const edits2 = JSON.parse(readFileSync(join(t, 'edits.json'), 'utf8'));
  edits2.edits[0].why = 'New why.';
  writeFileSync(join(t, 'edits.json'), JSON.stringify(edits2));
  execFileSync('python3', ['-I', tool, 'build', join(t, 'page.html'), join(t, 'edits.json'), '--dir', dir]);
  let fresh = false;
  for (let i = 0; i < 16 && !fresh; i++) { await sleep(500); try { fresh = await ev(`JSON.parse(document.getElementById('rv-data').textContent).changes[0].why === 'New why.'`); } catch (_) {} }
  assert(fresh, 'the page reloads itself after a rebuild');
  await sleep(800);
  assert(await ev(`document.querySelector('.rv-claude').dataset.state`) === 'away', 'Claude shows as away when nothing listens');

  // 5. reload: both pins re-anchor and the decision is kept
  await send('Page.reload');
  await sleep(1500);
  assert(await ev(`[...document.querySelectorAll('mark.rv-pin[data-n="c1"]')].map((m) => m.textContent).join('') === 'copper kettle'`), 'the text pin re-anchors after reload');
  assert(await ev(`document.getElementById('cell').classList.contains('rv-pinned')`), 'the element pin re-anchors after reload');
  assert(await ev(`document.querySelector('.rv-card button[data-a=accept]').classList.contains('on')`), 'the decision shows after reload');
  const shot = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(t, 'e2e.png'), Buffer.from(shot.result.data, 'base64'));
  console.log('ok', join(t, 'e2e.png'));
  ws.close();
} finally {
  chrome.kill();
  srv.kill();
}
