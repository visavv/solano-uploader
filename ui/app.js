const $ = (id) => document.getElementById(id);
const MUSIC = 'https://www.tiktok.com/legal/page/global/music-usage-confirmation/en';
const BRANDED = 'https://www.tiktok.com/legal/page/global/bc-policy/en';
const PRIVACY_LABELS = {
  PUBLIC_TO_EVERYONE: 'Everyone', MUTUAL_FOLLOW_FRIENDS: 'Friends',
  FOLLOWER_OF_CREATOR: 'Followers', SELF_ONLY: 'Only me',
};
let creator = null, selected = null;

async function j(url, opts) {
  const r = await fetch(url, opts);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}

async function init() {
  const err = new URLSearchParams(location.search).get('error');
  if (err) $('login-error').textContent = 'TikTok login failed: ' + err;
  let me;
  try { me = await j('/api/me'); } catch (e) { me = { connected: false }; $('login-error').textContent = e.message; }
  if (!me.connected) { $('connect').classList.remove('hidden'); return; }
  const u = me.user || {};
  creator = (me.creator && me.creator.data) || {};
  const name = creator.creator_nickname || u.display_name || 'TikTok account';
  const avatar = creator.creator_avatar_url || u.avatar_url || '';
  $('account').innerHTML = `<img src="${avatar}" alt=""><span><b>${esc(name)}</b>${creator.creator_username ? ' @' + esc(creator.creator_username) : ''}</span>
    <button class="btn small" id="disc">Disconnect</button>`;
  $('disc').onclick = async () => { await j('/api/disconnect', { method: 'POST' }); location.href = '/'; };
  $('pa-avatar').src = avatar; $('pa-name').textContent = name;
  const sel = $('privacy');
  for (const opt of creator.privacy_level_options || []) {
    const o = document.createElement('option');
    o.value = opt; o.textContent = PRIVACY_LABELS[opt] || opt;
    sel.appendChild(o);
  }
  // interaction settings the creator has turned off in TikTok cannot be enabled here
  for (const [box, flag] of [['c-comment', 'comment_disabled'], ['c-duet', 'duet_disabled'], ['c-stitch', 'stitch_disabled']]) {
    if (creator[flag]) { $(box).disabled = true; $(box).parentElement.title = 'Turned off in this account\'s TikTok settings'; }
  }
  if (me.creator && me.creator.error && me.creator.error.code !== 'ok') {
    $('form-error').textContent = 'TikTok says this account can\'t post right now: ' + me.creator.error.message;
  }
  $('folder').value = localStorage.folder || '';
  $('app').classList.remove('hidden');
  if ($('folder').value) loadFiles();
  refreshQueue(); setInterval(refreshQueue, 5000);
}

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

async function loadFiles() {
  localStorage.folder = $('folder').value;
  const list = $('filelist'); list.innerHTML = '';
  try {
    const files = await j('/api/files?folder=' + encodeURIComponent($('folder').value));
    for (const f of files) {
      const li = document.createElement('li');
      li.textContent = f.name;
      li.onclick = () => pick(f, li);
      list.appendChild(li);
    }
  } catch (e) { list.innerHTML = `<li class="error">${esc(e.message)}</li>`; }
}

function pick(f, li) {
  document.querySelectorAll('.filelist li').forEach((x) => x.classList.remove('sel'));
  li.classList.add('sel');
  selected = f;
  $('empty').classList.add('hidden'); $('post').classList.remove('hidden');
  const v = $('preview');
  v.src = '/media?path=' + encodeURIComponent(f.path);
  v.onloadedmetadata = () => {
    const max = creator.max_video_post_duration_sec;
    const w = $('dur-warn');
    if (max && v.duration > max) { w.textContent = `This video is ${Math.round(v.duration)} s; this account can post up to ${max} s.`; w.classList.remove('hidden'); }
    else w.classList.add('hidden');
    update();
  };
  $('caption').value = f.caption || f.name.replace(/\.\w+$/, '').replace(/^\d+\s+/, '');
  // every choice starts empty: the user sets them for each post
  $('privacy').value = ''; ['c-comment', 'c-duet', 'c-stitch', 'disclose', 'your-brand', 'branded'].forEach((id) => { $(id).checked = false; });
  $('form-error').textContent = '';
  update();
}

function mode() { return document.querySelector('input[name=mode]:checked').value; }

function update() {
  const draft = mode() === 'draft';
  $('direct-only').classList.toggle('hidden', draft);
  $('draft-note').classList.toggle('hidden', !draft);
  const disclose = $('disclose').checked, yb = $('your-brand').checked, bc = $('branded').checked;
  $('disclose-opts').classList.toggle('hidden', !disclose);
  // branded content can't be private
  const selfOnly = [...$('privacy').options].find((o) => o.value === 'SELF_ONLY');
  if (selfOnly) {
    selfOnly.disabled = disclose && bc;
    selfOnly.title = selfOnly.disabled ? 'Branded content visibility cannot be set to private.' : '';
    if (selfOnly.disabled && $('privacy').value === 'SELF_ONLY') $('privacy').value = '';
  }
  const ln = $('label-note');
  if (disclose && (yb || bc)) {
    ln.textContent = bc ? 'Your video will be labeled as "Paid partnership".' : 'Your video will be labeled as "Promotional content".';
    ln.classList.remove('hidden');
  } else if (disclose) {
    ln.textContent = 'You need to indicate if your content promotes yourself, a third party, or both.';
    ln.classList.remove('hidden');
  } else ln.classList.add('hidden');
  $('consent').innerHTML = draft ? '' : (disclose && bc)
    ? `By posting, you agree to TikTok's <a href="${BRANDED}" target="_blank">Branded Content Policy</a> and <a href="${MUSIC}" target="_blank">Music Usage Confirmation</a>.`
    : `By posting, you agree to TikTok's <a href="${MUSIC}" target="_blank">Music Usage Confirmation</a>.`;
  const later = document.querySelector('input[name=when]:checked').value === 'later';
  const tooLong = !$('dur-warn').classList.contains('hidden');
  const ok = selected && !tooLong && (draft || ($('privacy').value && (!disclose || yb || bc)))
    && (!later || $('at').value) && !(creator && creator.error);
  $('submit').disabled = !ok;
  $('submit').textContent = draft ? (later ? 'Schedule draft' : 'Send draft') : (later ? 'Schedule post' : 'Post');
}

async function submit(ev) {
  ev.preventDefault();
  const later = document.querySelector('input[name=when]:checked').value === 'later';
  const at = later ? new Date($('at').value).getTime() / 1000 : Date.now() / 1000;
  const body = {
    mode: mode(), path: selected.path, name: selected.name, caption: $('caption').value, privacy: $('privacy').value, at,
    allow_comment: $('c-comment').checked, allow_duet: $('c-duet').checked, allow_stitch: $('c-stitch').checked,
    disclose: $('disclose').checked, your_brand: $('disclose').checked && $('your-brand').checked,
    branded: $('disclose').checked && $('branded').checked, consent: true,
  };
  try {
    await j('/api/schedule', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    $('form-error').textContent = '';
    refreshQueue();
  } catch (e) { $('form-error').textContent = e.message; }
}

async function refreshQueue() {
  const q = await j('/api/queue');
  q.sort((a, b) => b.at - a.at);
  $('queue').innerHTML = q.map((it) => `<tr>
    <td>${new Date(it.at * 1000).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })}</td>
    <td>${esc(it.name || '')}<br><span class="muted small">${it.mode === 'draft' ? 'Draft' : esc(PRIVACY_LABELS[it.privacy] || '')}</span></td>
    <td class="st-${it.state}">${esc(it.state)}<br><span class="muted small">${esc(it.log || '')}</span></td>
    <td>${it.state === 'scheduled' ? `<button class="btn small" data-id="${it.id}">Cancel</button>` : ''}</td></tr>`).join('');
  document.querySelectorAll('#queue button').forEach((b) => {
    b.onclick = async () => { await j('/api/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: b.dataset.id }) }); refreshQueue(); };
  });
}

document.addEventListener('change', update);
document.addEventListener('input', update);
$('load').onclick = loadFiles;
$('post').onsubmit = submit;
init();
