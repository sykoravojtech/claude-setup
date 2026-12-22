// review-changes overlay. Change bars on the left, one card per change or comment on the right.
// Cards hold Accept / Reject and a thread. Select text or Alt-click a block to pin a new comment.
// Every write is one operation (POST /api/op); the page polls /api/state for Claude's replies.
(() => {
  const D = JSON.parse(document.getElementById('rv-data').textContent);
  const body = document.body;
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
  const I = {
    next: icon('<path d="M12 5v14M5 12l7 7 7-7"/>'),
    msg: icon('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
    sun: icon('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
    moon: icon('<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>'),
    help: icon('<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>'),
    pin: icon('<path d="M12 17v5M9 3h6l-1 7 4 3H6l4-3z"/>'),
  };

  // ---- page frame: the document moves into #rv-doc, the cards get the right column ----
  const doc = document.createElement('div');
  doc.id = 'rv-doc';
  for (const n of [...body.childNodes]) if (!(n.id === 'rv-data' || (n.tagName === 'SCRIPT' && /overlay\.js$/.test(n.src || '')))) doc.appendChild(n);
  const bar = document.createElement('header');
  bar.id = 'rv-bar';
  bar.innerHTML = `
    <div class="rv-brand"><span class="rv-app">Review</span><span class="rv-sep"></span><span class="rv-title" title="${esc(D.file)}">${esc(D.title)}</span></div>
    <div class="rv-mid">
      <div class="rv-meter" title="Decided changes"><div class="rv-meter-track"><div class="rv-meter-fill"></div></div><span class="rv-meter-text"></span></div>
      <span class="rv-chip rv-wait" hidden></span>
      <span class="rv-chip rv-claude" title=""></span>
      <button class="rv-chip rv-update" hidden>Updated · Reload</button>
    </div>
    <div class="rv-tools">
      <div class="rv-seg" role="tablist"><button data-view="changes" class="on">Changes</button><button data-view="result">Result</button></div>
      <button class="rv-btn" id="rv-next" title="Next undecided change">${I.next}<span>Next</span></button>
      <button class="rv-btn" id="rv-gen-btn" title="Comment on the whole page">${I.msg}<span>General</span><b class="rv-badge" hidden></b></button>
      <button class="rv-icon" id="rv-theme" title="Light or dark"></button>
      <div class="rv-pop-wrap"><button class="rv-icon" id="rv-help-btn" title="Help">${I.help}</button>
        <div class="rv-pop" id="rv-help">
          <b>Review changes</b>
          <div class="rv-key"><i style="background:var(--rv-add)"></i>Added</div>
          <div class="rv-key"><i style="background:var(--rv-edit)"></i>Edited (text removed or replaced)</div>
          <div class="rv-key"><i style="background:var(--rv-ok)"></i>Accepted</div>
          <div class="rv-key"><i style="background:var(--rv-no)"></i>Rejected</div>
          <div class="rv-key"><i style="background:var(--rv-pin)"></i>Your comment on the page</div>
          <hr><div>Select text, then click <b>Comment</b>. Or Alt-click any block.</div>
          <div><kbd>⌘</kbd> <kbd>Enter</kbd> sends a message.</div>
          <div class="rv-file">${esc(D.file)}</div>
        </div></div>
      <span class="rv-save" id="rv-save" title="Saved to decisions.json"><i></i><span>Saved</span></span>
    </div>
    <div id="rv-general" class="rv-popover" role="dialog" aria-label="General comment">
      <div class="rv-pop-h"><div><b>General comment</b><span>About the whole page, for Claude</span></div><button class="rv-x" title="Close (Esc)">${icon('<path d="M18 6 6 18M6 6l12 12"/>')}</button></div>
      <div class="rv-empty">Nothing yet. Write what should change across the whole page.</div>
    </div>`;
  const layer = document.createElement('div');
  layer.id = 'rv-layer';
  const fab = document.createElement('button');
  fab.id = 'rv-fab';
  fab.innerHTML = `${I.pin}<span>Comment</span>`;
  fab.hidden = true;
  body.prepend(bar);
  bar.after(doc);
  body.append(layer, fab);

  // ---- state and server ----
  let st = { changes: {}, notes: [], general: { thread: [] } };
  let lastJson = '';
  const saveEl = document.getElementById('rv-save');
  const setSave = (ok, text) => { saveEl.classList.toggle('bad', !ok); saveEl.querySelector('span').textContent = text; };
  async function op(o) {
    setSave(true, 'Saving…');
    try {
      const r = await fetch('/api/op', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(o) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      setState(j);
      setSave(true, 'Saved');
      return j.made;
    } catch (e) {
      setSave(false, String(e.message || e).includes('Failed to fetch') ? 'Not saved: start review.py serve' : 'Not saved: ' + e.message);
      throw e;
    }
  }
  const busy = () => !!draft || [...document.querySelectorAll('.rv-say textarea')].some((t) => t.value.trim());
  function reloadNow() {
    try { sessionStorage.setItem('rv:scroll', String(scrollY)); } catch (_) {}
    location.reload();
  }
  function setState(j) {
    delete j.made;
    const claude = { listening: ['Claude is listening', 'Your messages reach Claude a few seconds after you stop typing.'], working: ['Claude is working…', 'Claude is answering. The page refreshes when a new version is built.'], away: ['Claude is away', 'Messages are saved. Ask Claude to listen (review.py wait) to get live answers.'] }[j.claude || 'away'];
    const cc = bar.querySelector('.rv-claude');
    cc.textContent = claude[0];
    cc.title = claude[1];
    cc.dataset.state = j.claude || 'away';
    if (j.build && D.build && j.build !== D.build) {
      if (busy()) bar.querySelector('.rv-update').hidden = false;
      else return reloadNow();
    }
    delete j.build;
    delete j.claude;
    const s = JSON.stringify(j);
    if (s === lastJson) return;
    lastJson = s;
    st = j;
    render();
  }
  async function poll() {
    if (document.hidden) return;
    try {
      const r = await fetch('/api/state', { cache: 'no-store' });
      if (r.ok) { setState(await r.json()); if (saveEl.classList.contains('bad')) setSave(true, 'Saved'); }
    } catch (_) { setSave(false, 'Not saved: start review.py serve'); }
  }

  // ---- threads ----
  function thread(target, getThread) {
    const box = document.createElement('div');
    box.className = 'rv-thread';
    box.innerHTML = '<div class="rv-msgs"></div><div class="rv-say"><textarea rows="1" placeholder="Comment for Claude"></textarea><button>Send</button></div>';
    const ta = box.querySelector('textarea');
    const send = async () => {
      const text = ta.value.trim();
      if (!text) return;
      try { await op({ op: 'say', target, text }); ta.value = ''; } catch (_) {}
    };
    box.querySelector('button').onclick = send;
    ta.onkeydown = (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } };
    ta.oninput = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 160) + 'px'; layout(); };
    box.update = () => {
      const th = getThread() || [];
      const list = box.querySelector('.rv-msgs');
      const html = th.map((m) => `<div class="rv-msg ${m.who === 'claude' ? 'claude' : 'you'}"><div class="rv-msg-h"><b>${m.who === 'claude' ? 'Claude' : 'You'}</b><span>${esc(m.at)}</span></div><div class="rv-msg-t">${md(m.text)}</div></div>`).join('');
      if (list.innerHTML !== html) { list.innerHTML = html; list.scrollTop = list.scrollHeight; } // the newest message stays in view
      return th;
    };
    return box;
  }
  // Small, safe Markdown for messages: escape first, then lists, paragraphs, **bold** and `code`.
  function md(t) {
    const inline = (x) => x.replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    let out = '', para = [], list = null;
    const flushP = () => { if (para.length) out += '<p>' + para.map(inline).join('<br>') + '</p>'; para = []; };
    const flushL = () => { if (list) out += `<${list.t}>` + list.items.map((i) => '<li>' + inline(i) + '</li>').join('') + `</${list.t}>`; list = null; };
    for (const line of esc(t).split('\n')) {
      const m = line.match(/^\s*([-*•]|\d+[.)])\s+(.*)$/);
      if (m) {
        flushP();
        const tag = /\d/.test(m[1]) ? 'ol' : 'ul';
        if (!list || list.t !== tag) { flushL(); list = { t: tag, items: [] }; }
        list.items.push(m[2]);
      } else if (!line.trim()) { flushP(); flushL(); } else { flushL(); para.push(line); }
    }
    flushP(); flushL();
    return out;
  }
  const waiting = (th) => th.length > 0 && th[th.length - 1].who !== 'claude';

  // ---- text index: anchors match on the text with all whitespace removed, so layout whitespace never breaks them ----
  function textIndex() {
    const w = document.createTreeWalker(doc, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.parentElement.closest('script, style, noscript, textarea') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
    let s = '';
    const map = [];
    for (let n; (n = w.nextNode());) for (let i = 0; i < n.data.length; i++) if (!/\s/.test(n.data[i])) { s += n.data[i]; map.push([n, i]); }
    return { s, map };
  }
  const squash = (t) => t.replace(/\s+/g, '');
  function anchorFromRange(range) {
    const idx = textIndex();
    let k0 = -1, k1 = -1;
    for (let k = 0; k < idx.map.length; k++) {
      const [n, o] = idx.map[k];
      if (!range.intersectsNode(n)) continue;
      const p = range.comparePoint(n, o);
      if (p === 0) { if (k0 < 0) k0 = k; k1 = k; } else if (p > 0 && k0 >= 0) break;
    }
    if (k0 < 0) return null;
    return { kind: 'text', quote: range.toString().replace(/\s+/g, ' ').trim().slice(0, 600), q: idx.s.slice(k0, k1 + 1), pre: idx.s.slice(Math.max(0, k0 - 32), k0), post: idx.s.slice(k1 + 1, k1 + 33) };
  }
  function cssPath(el) {
    const parts = [];
    for (; el && el !== doc; el = el.parentElement) {
      let i = 1;
      for (let s = el.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === el.tagName) i++;
      parts.unshift(`${el.tagName.toLowerCase()}:nth-of-type(${i})`);
    }
    return '#rv-doc > ' + parts.join(' > ');
  }
  function anchorFromElement(el) {
    const text = el.textContent.replace(/\s+/g, ' ').trim();
    return { kind: 'element', quote: text.slice(0, 600) || `<${el.tagName.toLowerCase()}>`, q: squash(text).slice(0, 400), css: cssPath(el) };
  }
  function locate(a, idx) {
    if (a.css && a.kind === 'element') {
      const el = document.querySelector(a.css);
      if (el && (!a.q || squash(el.textContent).startsWith(a.q.slice(0, 40)))) return { el };
    }
    if (!a.q) return null;
    for (const [s, off] of [[(a.pre || '') + a.q + (a.post || ''), (a.pre || '').length], [(a.pre || '') + a.q, (a.pre || '').length], [a.q + (a.post || ''), 0], [a.q, 0]]) {
      const at = idx.s.indexOf(s);
      if (at >= 0) {
        const start = at + off, end = start + a.q.length - 1;
        if (a.kind === 'element') return { el: idx.map[start][0].parentElement.closest('p, li, tr, td, th, h1, h2, h3, h4, h5, h6, pre, blockquote, figure, img, div') };
        return { range: [start, end] };
      }
    }
    return null;
  }
  function wrapRange(idx, start, end, id) {
    const byNode = new Map();
    for (let k = start; k <= end; k++) {
      const [n, o] = idx.map[k];
      const r = byNode.get(n) || [o, o];
      byNode.set(n, [Math.min(r[0], o), Math.max(r[1], o)]);
    }
    const marks = [];
    for (const [n, [a, b]] of [...byNode].reverse()) {
      const mid = n.splitText(a);
      mid.splitText(b - a + 1);
      const m = document.createElement('mark');
      m.className = 'rv-pin';
      m.dataset.n = id;
      mid.replaceWith(m);
      m.appendChild(mid);
      marks.unshift(m);
    }
    return marks;
  }
  function unwrap(marks) {
    for (const m of marks) { const p = m.parentNode; if (!p) continue; while (m.firstChild) p.insertBefore(m.firstChild, m); m.remove(); p.normalize(); }
  }

  // ---- change cards ----
  const items = D.changes.map((c) => {
    const els = [...document.querySelectorAll(`[data-c="${CSS.escape(c.id)}"]`)];
    const blocks = [...new Set(els.map((e) => e.closest('tr, li, p, h1, h2, h3, h4, h5, h6, blockquote, pre, dd, dt, .rv-add, .rv-cut') || e))].filter((b) => !b.parentElement.closest('.rv-add, .rv-cut'));
    const edit = els.some((e) => e.tagName === 'DEL' || e.classList.contains('rv-cut') || e.classList.contains('rv-delrow'));
    const card = document.createElement('div');
    card.className = 'rv-card';
    card.innerHTML = `<div class="rv-h"><span class="rv-num">${c.n}</span><span class="rv-t">${esc(c.title)}</span><span class="rv-pill"></span><button class="rv-undo" title="Undo the decision">Undo</button></div>
      ${c.why ? `<div class="rv-why">${c.why}</div>` : ''}${els.length ? '' : c.silent ? '<div class="rv-silent">Page style change: no visible mark. See it in the result.</div>' : '<div class="rv-stale">No mark found in the page for this change.</div>'}
      <div class="rv-acts"><button data-a="accept">Accept</button><button data-a="reject">Reject</button><span class="rv-stale" hidden>Claude changed this edit after your decision.</span></div>`;
    const it = { kind: 'change', id: c.id, c, els, blocks, edit, card, first: els[0] };
    it.box = thread(c.id, () => (st.changes[c.id] || {}).thread);
    card.appendChild(it.box);
    for (const b of card.querySelectorAll('button[data-a]')) b.onclick = () => op({ op: 'decide', id: c.id, decision: live(it) === b.dataset.a ? null : b.dataset.a }).catch(() => {});
    card.querySelector('.rv-undo').onclick = (e) => { e.stopPropagation(); card.classList.remove('open'); op({ op: 'decide', id: c.id, decision: null }).catch(() => {}); };
    hookHot(it);
    return it;
  });
  const live = (it) => { const s = st.changes[it.c.id]; return s && s.h === it.c.h ? s.decision || null : null; };
  function hookHot(it) {
    const targets = () => it.blocks || it.marks || [];
    it.hot = (on) => { it.card.classList.toggle('hot', on); for (const b of targets()) b.classList.toggle('rv-hot', on); };
    it.card.addEventListener('mouseenter', () => it.hot(true));
    it.card.addEventListener('mouseleave', () => it.hot(false));
    it.card.querySelector('.rv-h').onclick = () => {
      if (it.card.classList.contains('faded') || it.card.classList.contains('open')) { it.card.classList.toggle('open'); render(); }
      if (it.first) it.first.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
  }

  // ---- comment cards (pins) ----
  const notes = new Map();
  function noteItem(n) {
    let it = notes.get(n.id);
    if (!it) {
      const card = document.createElement('div');
      card.className = 'rv-card rv-note-card';
      card.innerHTML = `<div class="rv-h"><span class="rv-num rv-pin-num">${esc(n.id.toUpperCase())}</span><span class="rv-t">Comment</span><button class="rv-resolve"></button></div><div class="rv-quote"></div>`;
      it = { kind: 'note', id: n.id, card, marks: [], blocks: null };
      it.box = thread(n.id, () => (st.notes.find((x) => x.id === n.id) || {}).thread);
      card.appendChild(it.box);
      card.querySelector('.rv-resolve').onclick = () => { const cur = st.notes.find((x) => x.id === n.id); op({ op: 'resolve', id: n.id, status: cur.status === 'done' ? 'open' : 'done' }).catch(() => {}); };
      hookHot(it);
      const idx = textIndex();
      const at = locate(n.anchor, idx);
      if (at && at.range) it.marks = wrapRange(idx, at.range[0], at.range[1], n.id);
      else if (at && at.el) { at.el.classList.add('rv-pinned'); at.el.dataset.n = n.id; it.marks = [at.el]; }
      it.first = it.marks[0];
      for (const m of it.marks) { m.addEventListener('mouseenter', () => it.hot(true)); m.addEventListener('mouseleave', () => it.hot(false)); m.addEventListener('click', (e) => { if (!e.altKey) it.card.querySelector('textarea').focus(); }); }
      card.querySelector('.rv-quote').innerHTML = (it.first ? '' : '<span class="rv-stale">Not found in the page any more. </span>') + '“' + esc(n.anchor.quote.slice(0, 140)) + (n.anchor.quote.length > 140 ? '…' : '') + '”';
      notes.set(n.id, it);
    }
    return it;
  }

  // ---- drafts: a new comment before it is saved ----
  let draft = null;
  function openDraft(anchor, marks) {
    closeDraft();
    const card = document.createElement('div');
    card.className = 'rv-card rv-note-card rv-draft';
    card.innerHTML = `<div class="rv-h"><span class="rv-num rv-pin-num">${I.pin}</span><span class="rv-t">New comment</span></div><div class="rv-quote">“${esc(anchor.quote.slice(0, 140))}${anchor.quote.length > 140 ? '…' : ''}”</div>
      <div class="rv-say"><textarea rows="2" placeholder="What should change here?"></textarea></div><div class="rv-acts"><button class="rv-primary">Save comment</button><button class="rv-cancel">Cancel</button></div>`;
    draft = { kind: 'draft', card, marks, first: marks[0], anchor };
    const ta = card.querySelector('textarea');
    const save = async () => {
      const text = ta.value.trim();
      if (!text) return ta.focus();
      const d = draft;
      try { unwrap(d.marks.filter((m) => m.tagName === 'MARK')); for (const m of d.marks) m.classList?.remove('rv-pinned'); d.card.remove(); draft = null; await op({ op: 'note', anchor: d.anchor, text }); } catch (_) { draft = d; layer.appendChild(d.card); }
      layout();
    };
    card.querySelector('.rv-primary').onclick = save;
    card.querySelector('.rv-cancel').onclick = () => { closeDraft(); layout(); };
    ta.onkeydown = (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); } if (e.key === 'Escape') { closeDraft(); layout(); } };
    layout();
    ta.focus();
  }
  function closeDraft() {
    if (!draft) return;
    unwrap(draft.marks.filter((m) => m.tagName === 'MARK'));
    for (const m of draft.marks) m.classList?.remove('rv-pinned');
    draft.card.remove();
    draft = null;
  }
  const inDoc = (n) => n && doc.contains(n.nodeType === 1 ? n : n.parentNode) && !(n.nodeType === 1 ? n : n.parentNode).closest('.rv-card, #rv-bar');
  document.addEventListener('mouseup', (e) => {
    if (e.target.closest && e.target.closest('#rv-fab, .rv-card, #rv-bar')) return;
    setTimeout(() => {
      const sel = getSelection();
      if (!sel.rangeCount || sel.isCollapsed || !inDoc(sel.anchorNode) || !sel.toString().trim()) { fab.hidden = true; return; }
      const r = sel.getRangeAt(0).getBoundingClientRect();
      fab.style.top = r.bottom + scrollY + 6 + 'px';
      fab.style.left = Math.min(r.right + scrollX - 40, innerWidth - 140) + 'px';
      fab.hidden = false;
    });
  });
  fab.onmousedown = (e) => e.preventDefault();
  fab.onclick = () => {
    const sel = getSelection();
    if (!sel.rangeCount) return;
    const range = sel.getRangeAt(0);
    const a = anchorFromRange(range);
    fab.hidden = true;
    if (!a) return;
    const idx = textIndex();
    const at = locate(a, idx);
    sel.removeAllRanges();
    openDraft(a, at && at.range ? wrapRange(idx, at.range[0], at.range[1], 'draft') : []);
  };
  doc.addEventListener('click', (e) => {
    if (!e.altKey) return;
    e.preventDefault();
    const el = e.target.closest('p, li, tr, td, th, h1, h2, h3, h4, h5, h6, pre, blockquote, figure, img, table, section, div');
    if (!el || !doc.contains(el)) return;
    el.classList.add('rv-pinned');
    openDraft(anchorFromElement(el), [el]);
  }, true);

  // A click outside an opened card closes it (the card's own title toggles it).
  document.addEventListener('click', (e) => {
    if (e.altKey || !(e.target instanceof Element) || e.target.closest('.rv-card, #rv-bar, #rv-fab')) return;
    let changed = false;
    for (const it of items) if (it.card.classList.contains('open')) { it.card.classList.remove('open'); changed = true; }
    if (changed) render();
  });

  // ---- render and layout ----
  const gen = document.getElementById('rv-general');
  const genBox = thread('general', () => st.general.thread);
  gen.appendChild(genBox);
  genBox.querySelector('textarea').placeholder = 'Comment for Claude (⌘ Enter sends)';
  genBox.querySelector('textarea').rows = 3;
  function render() {
    let done = 0, wait = 0;
    for (const it of items) {
      const d = live(it);
      if (d) done++;
      it.card.dataset.state = d || '';
      const opened = it.card.classList.contains('open') ? '1' : '';
      for (const e of it.els) { e.dataset.state = d || ''; e.dataset.open = opened; }
      for (const b of it.card.querySelectorAll('button[data-a]')) b.classList.toggle('on', b.dataset.a === d);
      const s = st.changes[it.c.id];
      it.card.querySelector('.rv-acts .rv-stale').hidden = !(s && s.decision && s.h !== it.c.h);
      const w = waiting(it.box.update());
      if (w) wait++;
      it.card.classList.toggle('faded', !!d && !w && !it.card.classList.contains('open'));
      it.card.querySelector('.rv-pill').textContent = d === 'accept' ? 'Accepted' : d === 'reject' ? 'Rejected' : '';
    }
    for (const n of st.notes) {
      const it = noteItem(n);
      it.card.dataset.state = n.status === 'done' ? 'done' : '';
      it.card.querySelector('.rv-resolve').textContent = n.status === 'done' ? 'Reopen' : 'Resolve';
      for (const m of it.marks) m.classList.toggle('rv-done', n.status === 'done');
      if (waiting(it.box.update()) && n.status !== 'done') wait++;
    }
    const g = genBox.update();
    if (waiting(g)) wait++;
    gen.querySelector('.rv-empty').hidden = g.length > 0;
    const badge = bar.querySelector('.rv-badge');
    badge.hidden = !g.length;
    badge.textContent = g.length;
    const total = items.length;
    bar.querySelector('.rv-meter-fill').style.width = total ? (100 * done) / total + '%' : '0';
    bar.querySelector('.rv-meter-text').textContent = total ? `${done} / ${total} decided` : 'No proposed changes';
    const w = bar.querySelector('.rv-wait');
    w.hidden = !wait;
    w.textContent = `${wait} waiting for Claude`;
    layout();
  }
  function layout() {
    for (const el of layer.querySelectorAll('.rv-bar-mark')) el.remove();
    if (body.classList.contains('rv-result')) return;
    for (const it of items) for (const b of it.blocks) {
      const r = b.getBoundingClientRect();
      if (!r.height) continue;
      const m = document.createElement('div');
      m.className = 'rv-bar-mark ' + (live(it) || (it.edit ? 'edit' : ''));
      m.style.cssText = `top:${r.top + scrollY}px;height:${r.height}px;left:${Math.max(r.left + scrollX - 12, 2)}px`;
      layer.appendChild(m);
    }
    const col = (doc.querySelector('main, article, [role=main]') || doc).getBoundingClientRect();
    const all = [...items, ...notes.values(), ...(draft ? [draft] : [])];
    const keep = new Set(all.map((it) => it.card));
    for (const c of [...layer.querySelectorAll('.rv-card')]) if (!keep.has(c)) c.remove(); // no card outlives its item
    const top = (it) => { // the first VISIBLE part: a decided change hides its old or its new text
      for (const e of [...(it.els || []), ...(it.marks || []), ...(it.blocks || []), it.first]) {
        if (e && e.isConnected) { const r = e.getBoundingClientRect(); if (r.height) return r.top + scrollY; }
      }
      return 0;
    };
    const width = Math.max(300, Math.min(330, innerWidth - col.right - 14 - 24)) + 'px'; // 330: overlay.css centers page + cards
    // a change with no visible mark sits right after the change before it; nothing sits under the sticky bar
    let y = bar.offsetHeight + 8, prev = y;
    const key = new Map();
    for (const it of items) { const t = top(it); prev = t ? t : prev + 0.5; key.set(it, prev); }
    const at = (it) => key.has(it) ? key.get(it) : top(it);
    for (const it of all.sort((a, b) => at(a) - at(b))) {
      if (it.card.parentNode !== layer) layer.appendChild(it.card);
      it.card.style.width = width;
      const t = Math.max(at(it) - 4, y);
      it.card.style.top = t + 'px';
      it.card.style.left = col.right + scrollX + 14 + 'px';
      y = t + it.card.offsetHeight + 8;
    }
  }

  // ---- top bar controls ----
  for (const b of bar.querySelectorAll('.rv-seg button')) b.onclick = () => {
    for (const x of bar.querySelectorAll('.rv-seg button')) x.classList.toggle('on', x === b);
    body.classList.toggle('rv-result', b.dataset.view === 'result');
    layout();
  };
  document.getElementById('rv-next').onclick = () => {
    const it = items.find((i) => !live(i) && i.first);
    if (!it) return;
    it.first.scrollIntoView({ behavior: 'smooth', block: 'center' });
    it.hot(true);
    setTimeout(() => it.hot(false), 1500);
  };
  const genBtn = document.getElementById('rv-gen-btn');
  const setGen = (on) => {
    gen.classList.toggle('open', on);
    genBtn.classList.toggle('active', on);
    if (on) { const l = gen.querySelector('.rv-msgs'); l.scrollTop = l.scrollHeight; gen.querySelector('textarea').focus(); }
  };
  genBtn.onclick = (e) => { e.stopPropagation(); setGen(!gen.classList.contains('open')); };
  gen.querySelector('.rv-x').onclick = () => setGen(false);
  document.addEventListener('click', (e) => { if (gen.classList.contains('open') && !e.target.closest('#rv-general, #rv-gen-btn')) setGen(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && gen.classList.contains('open')) setGen(false); });
  const help = document.getElementById('rv-help');
  document.getElementById('rv-help-btn').onclick = (e) => { e.stopPropagation(); help.classList.toggle('open'); };
  document.addEventListener('click', (e) => { if (!e.target.closest('#rv-help')) help.classList.remove('open'); });

  // Light: switch off every dark-mode media rule (the page's and ours). Light is the default.
  const darkRules = [];
  for (const sh of document.styleSheets) {
    let rules;
    try { rules = sh.cssRules; } catch (_) { continue; }
    for (const r of rules) if (r.media && /prefers-color-scheme:\s*dark/.test(r.media.mediaText)) darkRules.push([r]);
  }
  const themeBtn = document.getElementById('rv-theme');
  const setLight = (on) => {
    for (const [r] of darkRules) r.media.mediaText = on ? 'not all' : 'all'; // force the choice, whatever the system says
    document.documentElement.style.colorScheme = on ? 'light' : 'dark';
    document.documentElement.dataset.rvTheme = on ? 'light' : 'dark';
    themeBtn.innerHTML = on ? I.moon : I.sun;
    themeBtn.title = on ? 'Switch to dark' : 'Switch to light';
    try { localStorage.setItem('rv:light', on ? '1' : '0'); } catch (_) {}
    layout();
  };
  let lightOn = true;
  try { lightOn = (localStorage.getItem('rv:light') ?? '1') === '1'; } catch (_) {}
  themeBtn.onclick = () => setLight((lightOn = !lightOn));
  setLight(lightOn);

  addEventListener('resize', layout);
  new ResizeObserver(layout).observe(doc);
  document.fonts && document.fonts.ready.then(layout);
  // One-time import: the first version of this page kept unsaved work in localStorage ('rv:' + file) when the server was down.
  async function importLocal() {
    let old;
    try { old = JSON.parse(localStorage.getItem('rv:' + D.file) || 'null'); } catch (_) { return; }
    if (!old) return;
    const said = (th) => new Set((th || []).filter((m) => m.who !== 'claude').map((m) => m.text.trim()));
    try {
      for (const it of items) {
        const o = (old.changes || {})[it.c.id];
        if (!o) continue;
        if ('decision' in o && o.h === it.c.h && (o.decision || null) !== live(it)) await op({ op: 'decide', id: it.c.id, decision: o.decision || null });
        const text = (o.comment || '').trim();
        if (text && !said((st.changes[it.c.id] || {}).thread).has(text)) await op({ op: 'say', target: it.c.id, text });
      }
      const g = typeof old.general === 'string' ? old.general.trim() : '';
      if (g && !said(st.general.thread).has(g)) await op({ op: 'say', target: 'general', text: g });
      localStorage.removeItem('rv:' + D.file);
    } catch (_) { /* keep the local copy; the next load tries again */ }
  }
  bar.querySelector('.rv-update').onclick = reloadNow;
  poll().then(importLocal).then(render).then(() => {
    let y = null;
    try { y = sessionStorage.getItem('rv:scroll'); sessionStorage.removeItem('rv:scroll'); } catch (_) {}
    if (y !== null) requestAnimationFrame(() => scrollTo(0, Number(y)));
  });
  setInterval(poll, 4000);
})();
