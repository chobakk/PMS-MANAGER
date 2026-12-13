'use strict';
/* About (version, developer, releases and notes from the server), "What is new" after an update, update offer */

const md = t => esc(t || '').replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/^[-•] (.*)$/gm, '<li>$1</li>').replace(/(<li>.*<\/li>\n?)+/g, m => `<ul>${m}</ul>`).replace(/\n/g, '<br>').replace(/<\/li><br>/g, '</li>').replace(/<ul><br>/g, '<ul>');

async function showAbout(tab = 'about') {
  const el = modal(`<div class="dlg about"><div id="abBody">${loading()}</div></div>`);
  let a;
  try { a = await api('about', {}, { nocache: true }); } catch (e) { $('#abBody', el).innerHTML = errBox(e); return; }
  const rel = rows(a.releases).slice(0, 10);
  const draw = t => {
    $('#abBody', el).innerHTML = `<div class="ab-head"><img src="/img/logo_full.png" alt=""><div><h2>${esc(a.name)}</h2><div class="mut">Version <b>${esc(a.version)}</b>${a.pending ? ` · <span class="pill g">version ${esc(a.pending)} is ready</span>` : ''}</div>
        <div class="mut small">Read-only daily view of the PMS MANAGER database - no internet needed.</div></div></div>
      <div class="tabs" id="abTabs">${[['about', 'About'], ['new', 'Changes &amp; latest updates']].map(([k, l]) => `<button data-k="${k}" class="${k === t ? 'on' : ''}">${l}${k === 'new' && rel.length ? `<span class="n">${rel.length}</span>` : ''}</button>`).join('')}</div>
      <div class="ab-body">${t === 'about' ? `
        <div class="ab-tag"><div class="pd">Developer: ${esc(a.developer)}</div><div class="po">ODCC - Oil Design and Construction Co. | Planning &amp; Project Control</div>
        <div>Email: ${esc(a.email)}</div><div>Phone: <span dir="ltr">${esc(a.phone)}</span></div></div>
        <div class="kv2">        <span>App version</span><b>${esc(a.version)}</b><span>Update checker version</span><b>${esc(a.checker)}</b><span>Database</span><span>${esc(a.server)} · PPC_Soleh (read only)</span>
        <span>Updates</span><span>${a.host ? 'with PMS MANAGER, checked at every start' : 'checked at every start and every 20 minutes'}${a.lastCheck ? ` · last check ${esc(a.lastCheck)}` : ''}${a.updError ? ` · <span class="down">${esc(a.updError)}</span>` : ''}</span>
        <span>This file</span><span class="small" style="word-break:break-all">${esc(a.exe)}</span></div>
        <div class="btns" style="justify-content:flex-start"><button class="btn" id="abCheck">↻ Check for updates</button>${a.pending ? `<button class="btn pri" id="abUpd">Install version ${esc(a.pending)} and restart</button>` : ''}<span id="abMsg" class="mut small"></span></div>`
      : (rel.length ? rel.map(r => `<div class="rel"><div class="rh"><b>${r.v ? 'Version ' + esc(r.v) : ''}</b>${r.v && r.v === a.version ? ' <span class="pill b">this one</span>' : ''}<span class="mut small">${esc(r.at)}</span></div><div class="rn">${md(r.notes)}</div></div>`).join('') : '<div class="empty">no releases on the server yet</div>')}</div>
      <div class="btns"><button class="btn pri" id="abClose">Close</button></div>`;
    $('#abTabs', el).onclick = e => { const b = e.target.closest('button'); if (b) draw(b.dataset.k); };
    $('#abClose', el).onclick = closeModal;
    const ck = $('#abCheck', el);
    if (ck) ck.onclick = async () => {
      $('#abMsg', el).textContent = 'checking the server ...';
      try { const r = await api('checkupdate', {}, { nocache: true }); if (r.host) $('#abMsg', el).textContent = 'Checking GitHub - a window tells you the result.'; else if (r.pending) { a.pending = r.pending; draw('about'); } else $('#abMsg', el).textContent = 'This is the newest version.'; }
      catch (e) { $('#abMsg', el).innerHTML = `<span class="down">${esc(e.message)}</span>`; }
    };
    const up = $('#abUpd', el);
    if (up) up.onclick = () => installUpdate(a.pending);
  };
  draw(tab);
}

async function installUpdate(v) {
  modal(`<div class="dlg" style="text-align:center"><h2>Updating to version ${esc(v)}</h2>${loading('Downloading from the server and restarting ...')}</div>`);
  try { await api('applyupdate', {}, { nocache: true }); } catch (e) { closeModal(); toast(esc(e.message), 8000); }
}

/* after an update: the notes of every version since the old one */
async function whatsNew() {
  let a;
  try { a = await api('about', {}, { nocache: true }); } catch (e) { return; }
  if (!a.updatedFrom) return;
  const cmp = (x, y) => { const p = String(x).split('.').map(Number), q = String(y).split('.').map(Number); for (let i = 0; i < 3; i++) { if ((p[i] || 0) !== (q[i] || 0)) return (p[i] || 0) - (q[i] || 0); } return 0; };
  const rel = rows(a.releases).filter(r => cmp(r.v, a.updatedFrom) > 0 && cmp(r.v, a.version) <= 0);
  api('newsseen', {}, { nocache: true });
  const el = modal(`<div class="dlg about"><div class="ab-head"><img src="/img/logo_full.png" alt=""><div><h2>What is new</h2><div class="mut">Updated from ${esc(a.updatedFrom)} to <b>${esc(a.version)}</b></div></div></div>
    <div class="ab-body">${rel.map(r => `<div class="rel"><div class="rh"><b>Version ${esc(r.v)}</b><span class="mut small">${esc(r.at)}</span></div><div class="rn">${md(r.notes)}</div></div>`).join('') || '<div class="empty">no notes for this version</div>'}</div>
    <div class="btns"><button class="btn pri" onclick="closeModal()">OK</button></div></div>`);
}

/* the server has a newer version while the app is open */
let _updShown = '';
function offerUpdate(v) {
  if (!v || _updShown === v) return;
  _updShown = v;
  const m = document.createElement('div');
  m.className = 'm';
  m.innerHTML = `<b>Version ${esc(v)}</b> of PMS MANAGER Site Monitor is ready. <button class="btn pri" style="margin-left:8px">Update now</button> <button class="btn" data-x>Later</button>`;
  $('#toast').appendChild(m);
  m.onclick = e => { const b = e.target.closest('button'); if (!b) return; m.remove(); if (!b.hasAttribute('data-x')) installUpdate(v); };
}
