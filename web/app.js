// Musester 5 — front mobile-first, vanilla JS.
const API = ['localhost', '127.0.0.1'].includes(location.hostname) ? '' : 'https://musester.onrender.com'
const TOKEN_KEY = 'musester_token'
const CAT_FR = { familiar: 'Valeur sûre', wave: 'Like récent', rediscovery: 'Redécouverte', heard: 'Déjà écouté', deep_cut: 'Artiste connu, titre nouveau', new_artist: 'Nouvel artiste' }
const CAT_ORDER = ['familiar', 'wave', 'rediscovery', 'heard', 'deep_cut', 'new_artist']
const VERSION = '5.9.0'
// Du plus négatif (en haut) au plus positif (en bas)
const STATUS_ORDER = ['avoid', 'normal', 'deepen', 'favorite', 'must']
const STATUS_WORD = { avoid: 'Pas pour moi', normal: 'Normal', deepen: 'À explorer', favorite: "J'adore", must: 'Indispensable' }
const STATUS_ICON = { avoid: 'ban', normal: 'dot', deepen: 'compass', favorite: 'heart', must: 'star' }
const CTX_FR = { focus: 'Travail', drive: 'Route / trajets', workout: 'Sport', chill: 'Détente', social: 'Fond sonore', party: 'Fête', commute: 'Route / trajets', morning: 'Matin' }

const S = { status: null, questions: null, answers: {}, qIndex: 0, prepJob: null, genJob: null, vocab: null, screen: 'today',
  lib: { tab: 'track', filter: 'all', q: '', items: [], total: 0 }, statusOf: {} }

// ── icônes (dessinées pour l'app, trait 1.8, couleur du texte) ───────────
const P = {
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M2.5 12h2M19.5 12h2M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  bookmark: '<path d="M6.5 3.5h11v17l-5.5-3.8-5.5 3.8z"/>',
  heart: '<path d="M12 20s-7.2-4.5-9.1-8.9C1.6 8 3.3 4.8 6.6 4.8c2 0 3.3 1.1 4.4 2.6 1.1-1.5 2.4-2.6 4.4-2.6 3.3 0 5 3.2 3.7 6.3C19.2 15.5 12 20 12 20z"/>',
  star: '<path d="M12 3.3l2.6 5.4 5.9.8-4.3 4.1 1.1 5.8L12 16.6l-5.3 2.8 1.1-5.8-4.3-4.1 5.9-.8z"/>',
  ban: '<circle cx="12" cy="12" r="8.5"/><path d="M6 6l12 12"/>',
  compass: '<circle cx="12" cy="12" r="8.5"/><path d="M15.6 8.4l-2.1 5.1-5.1 2.1 2.1-5.1z"/>',
  dot: '<circle cx="12" cy="12" r="2.2" fill="currentColor"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  badge: '<path d="M12 2.8l2.3 1.7 2.8-.1.9 2.7 2.3 1.6-.9 2.7.9 2.7-2.3 1.6-.9 2.7-2.8-.1L12 21.2l-2.3-1.7-2.8.1-.9-2.7-2.3-1.6.9-2.7-.9-2.7 2.3-1.6.9-2.7 2.8.1z"/><path d="M8.6 12.2l2.3 2.3 4.5-4.7"/>',
  sparkle: '<path d="M12 3.5l1.7 5 5 1.7-5 1.7-1.7 5-1.7-5-5-1.7 5-1.7z"/><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M7.5 5.5h3.2v13H7.5zM13.3 5.5h3.2v13h-3.2z" fill="currentColor" stroke="none"/>',
  refresh: '<path d="M19.5 10.5A7.7 7.7 0 0 0 5.7 7.3L4.5 9"/><path d="M4.5 4.5V9H9"/><path d="M4.5 13.5a7.7 7.7 0 0 0 13.8 3.2l1.2-1.7"/><path d="M19.5 19.5V15H15"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="17" r="2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  chev: '<path d="M9.5 5.5L16 12l-6.5 6.5"/>',
  back: '<path d="M14.5 5.5L8 12l6.5 6.5"/>',
  search: '<circle cx="11" cy="11" r="6.2"/><path d="M15.7 15.7l4.3 4.3"/>',
  shield: '<path d="M12 3l7 2.8v5.4c0 4.4-3 7.8-7 9.3-4-1.5-7-4.9-7-9.3V5.8z"/><path d="M8.8 12l2.2 2.2 4.2-4.4"/>',
  note: '<path d="M9 17.5V5.8l10-2.3v11.7"/><circle cx="6.6" cy="17.6" r="2.4"/><circle cx="16.6" cy="15.3" r="2.4"/>',
  trash: '<path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l.9 12.5h9.2L17.5 7M9 7V4.5h6V7"/>',
  pencil: '<path d="M4.5 19.5h4l10.3-10.3-4-4L4.5 15.5z"/><path d="M13.3 6.7l4 4"/>',
  user: '<circle cx="12" cy="8.3" r="3.6"/><path d="M5 20c.4-3.8 3.4-6.4 7-6.4s6.6 2.6 7 6.4"/>',
  flame: '<path d="M12 20.8c-3.7 0-6.6-2.6-6.6-6.3 0-2.9 1.9-4.6 3.2-6.9.4 1.7 1.3 2.7 2.4 3.2.6-3 2-5.3 3.9-6.8.2 3.1 4.3 5.3 4.3 10.5 0 3.7-3.5 6.3-7.2 6.3z"/>',
  headphones: '<path d="M4.5 15v-3a7.5 7.5 0 0 1 15 0v3"/><rect x="3.5" y="13.5" width="4" height="6.5" rx="1.6"/><rect x="16.5" y="13.5" width="4" height="6.5" rx="1.6"/>',
  shuffle: '<path d="M4 7.5h2.8c4.6 0 5.8 9 10.4 9H20M4 16.5h2.8c1.6 0 2.8-1.2 3.7-2.8M13.4 10.2c.9-1.5 2.1-2.7 3.8-2.7H20"/><path d="M17.8 5.2l2.4 2.3-2.4 2.3M17.8 14.2l2.4 2.3-2.4 2.3"/>',
  calendar: '<rect x="3.8" y="5.2" width="16.4" height="15" rx="2.4"/><path d="M3.8 10h16.4M8.3 3.3v3.6M15.7 3.3v3.6"/>',
  chat: '<path d="M4.5 5h15v10.5H10l-5.5 4z"/>',
  wand: '<path d="M4.5 19.5l10-10"/><path d="M13 8l3 3"/><path d="M17.5 3.5v2.4M20.5 6.5h-2.4M19.6 4.4l-1.4 1.4M14.5 3.5l.9.9"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><circle cx="12" cy="8" r=".6" fill="currentColor"/>',
  list: '<path d="M8.5 7h11M8.5 12h11M8.5 17h11"/><circle cx="4.7" cy="7" r=".9" fill="currentColor"/><circle cx="4.7" cy="12" r=".9" fill="currentColor"/><circle cx="4.7" cy="17" r=".9" fill="currentColor"/>',
  disc: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.4"/>',
  radio: '<rect x="3.5" y="8.5" width="17" height="11.5" rx="2.4"/><path d="M7 8.5l10-4.5"/><circle cx="15.5" cy="14.2" r="2.6"/><path d="M6.8 12.5h3.4M6.8 15.8h3.4"/>',
  more: '<circle cx="5.5" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="18.5" cy="12" r="1.3" fill="currentColor"/>',
}
const ic = (name, cls = '') => `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name] || ''}</svg>`

// Raisons « humaines » renvoyées par le moteur → icône
const REASON_ICON = {
  'Indispensable': 'star', 'Tu adores': 'heart', 'À explorer': 'compass', 'Hors des cases': 'shuffle',
  'Liké récemment': 'heart', 'Pas écouté depuis longtemps': 'clock', 'Un artiste que tu connais': 'user',
  'Nouvel artiste': 'sparkle', 'Déjà écouté, pas liké': 'headphones', 'Retour en grâce': 'refresh', 'Dans tes titres du moment': 'flame', "Tu l'écoutes souvent": 'headphones', 'Dans tes likes': 'heart', 'Ton point de départ': 'wand',
}
const reasonChip = (w) => { w = String(w).replace(/^[^\p{L}\p{N}]+/u, ''); return `<span class="reason">${ic(REASON_ICON[w] || 'sparkle')}${esc(w)}</span>` }
const statusPill = (st) => st && st !== 'normal' ? `<span class="status-pill ${st}">${ic(STATUS_ICON[st])}${STATUS_WORD[st]}</span>` : ''

// ── utils ────────────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id)
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
const mins = (ms) => Math.round((ms || 0) / 60000)
const sleep = (ms) => new Promise(r => setTimeout(r, ms))
const jsAttr = (s) => esc(JSON.stringify(String(s ?? '')))

;(function captureToken() {
  const m = location.hash.match(/token=([^&]+)/)
  if (m) { localStorage.setItem(TOKEN_KEY, decodeURIComponent(m[1])); history.replaceState({}, '', location.pathname) }
})()

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY) || ''}` }
  const res = await fetch(API + path, { cache: 'no-store', ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined })
  let data = {}
  try { data = await res.json() } catch {}
  if (res.status === 401) { localStorage.removeItem(TOKEN_KEY); showLogin(); throw new Error('Session expirée') }
  if (!res.ok || data.error) throw new Error(data.error || `Erreur ${res.status}`)
  return data.data
}

function toast(msg, err = false) {
  const el = document.createElement('div')
  el.className = 'toast' + (err ? ' err' : '')
  el.textContent = msg
  $('toasts').appendChild(el)
  setTimeout(() => el.remove(), 4000)
}

// Tiroir : la page derrière ne défile plus (astuce position:fixed, fiable sur iOS)
let _lockY = null
function lockScroll() {
  if (_lockY !== null) return
  _lockY = window.scrollY
  document.body.style.top = `-${_lockY}px`
  document.body.classList.add('locked')
}
function unlockScroll() {
  if (_lockY === null) return
  document.body.classList.remove('locked')
  document.body.style.top = ''
  window.scrollTo(0, _lockY)
  _lockY = null
}
function openSheet(html) { $('sheet').dataset.radio = ''; $('sheet-body').innerHTML = html; $('sheet').classList.remove('hidden'); $('sheet-backdrop').classList.remove('hidden'); $('sheet').scrollTop = 0; lockScroll() }
function closeSheet() { $('sheet').classList.add('hidden'); $('sheet-backdrop').classList.add('hidden'); unlockScroll(); S.track = null; S.radioOpen = false; $('sheet').dataset.radio = '' }

function mosaic(covers, size = '') {
  const c = (covers || []).filter(Boolean)
  if (!c.length) return `<div class="mosaic ${size} empty">${ic('note')}</div>`
  if (c.length < 4) return `<div class="mosaic one ${size}"><img src="${esc(c[0])}" alt="" loading="lazy"></div>`
  return `<div class="mosaic ${size}">${c.slice(0, 4).map(u => `<img src="${esc(u)}" alt="" loading="lazy">`).join('')}</div>`
}
const cover = (url, round = false) => url ? `<img class="cover${round ? ' round' : ''}" src="${esc(url)}" alt="" loading="lazy">` : `<div class="cover${round ? ' round' : ''}">${ic(round ? 'user' : 'note')}</div>`
const sw = (on, onclick, label = '') => `<button class="switch ${on ? 'on' : ''}" onclick="${onclick}" aria-label="${esc(label)}" role="switch" aria-checked="${on}"><i></i></button>`

function dateFr(iso, opts = { day: 'numeric', month: 'long', year: 'numeric' }) {
  if (!iso) return ''
  return new Date(iso.length === 10 ? iso + 'T12:00' : iso).toLocaleDateString('fr-FR', opts)
}

// ── boot ─────────────────────────────────────────────────────────────────
function showLogin() { $('view-loading').classList.add('hidden'); $('app').classList.add('hidden'); $('view-login').classList.remove('hidden') }
function login() { location.href = `${API}/auth/login` }

async function boot() {
  document.querySelectorAll('.bottom-nav button').forEach(b => { b.querySelector('span').innerHTML = ic(b.dataset.icon) })
  if (!localStorage.getItem(TOKEN_KEY)) return showLogin()
  const slow = setTimeout(() => { $('loading-text').textContent = 'Le serveur se réveille (jusqu\'à 1 min)…' }, 3500)
  try {
    await api('/auth/me')
    $('view-loading').classList.add('hidden')
    $('app').classList.remove('hidden')
    await refreshStatus()
    renderToday()
    maybeStartPrep()
    loadQuestions()
    api('/api/radio').then(r => { S.radio = r; updateRadioPill(); if (r.on) { radioLoop(); radioTick() } }).catch(() => {})
  } catch (e) {
    if (localStorage.getItem(TOKEN_KEY)) { $('loading-text').textContent = 'Serveur injoignable — réessaie dans un instant.'; setTimeout(boot, 4000) }
  } finally { clearTimeout(slow) }
}

async function refreshStatus() {
  S.status = await api(`/api/status?day=${today()}`)
  return S.status
}

function go(name) {
  S.screen = name
  document.querySelectorAll('.screen').forEach(s => s.classList.add('hidden'))
  $(`screen-${name}`).classList.remove('hidden')
  document.querySelectorAll('.bottom-nav button').forEach(b => b.classList.toggle('active', b.dataset.screen === name))
  window.scrollTo(0, 0)
  if (name === 'today') renderToday()
  if (name === 'perm') renderPermanents()
  if (name === 'library') renderLibrary()
  if (name === 'history') renderHistory()
  if (name === 'settings') renderSettings()
}

// ── jobs ─────────────────────────────────────────────────────────────────
async function pollJob(id, onUpdate) {
  for (;;) {
    let j
    try { j = await api(`/api/jobs/${id}`) } catch (e) { await sleep(3000); continue }
    onUpdate && onUpdate(j)
    if (j.status !== 'running') return j
    if (j.stale) return { ...j, status: 'error', error: 'Tâche interrompue (redémarrage serveur) — relance-la.' }
    await sleep(1500)
  }
}

function isLibraryReady() {
  const c = S.status?.counts
  return c && c.liked > 0 && c.classified_liked / c.liked >= 0.9
}

async function maybeStartPrep(force = false) {
  const last = S.status?.last_prep ? new Date(S.status.last_prep) : null
  const fresh = last && (Date.now() - last.getTime()) < 45 * 60 * 1000
  if (!force && fresh && isLibraryReady() && !S.status.prep_job) return
  try {
    const { job_id } = await api('/api/prep', { method: 'POST', body: { force } })
    S.prepJob = { id: job_id, message: 'Préparation…' }
    updatePrepPill()
    const j = await pollJob(job_id, (j) => { S.prepJob = j; updatePrepPill(); if (!isLibraryReady() && S.screen === 'today' && !S.genJob) renderPrepCard() })
    S.prepJob = null
    updatePrepPill()
    if (j.status === 'error') toast('Préparation : ' + (j.error || 'erreur'), true)
    await refreshStatus()
    if (S.screen === 'today' && !S.genJob && !S.inQuestions) renderToday()
  } catch (e) { toast(e.message, true) }
}

function updatePrepPill() {
  const p = $('prep-pill')
  if (!S.prepJob) { p.classList.add('hidden'); return }
  p.classList.remove('hidden')
  p.innerHTML = `<span class="spinner"></span>${isLibraryReady() ? 'mise à jour' : 'analyse'}`
}

// ── Aujourd'hui ──────────────────────────────────────────────────────────
async function loadQuestions() {
  try {
    S.questions = await api(`/api/today?day=${today()}&hour=${new Date().getHours()}`)
    const d = S.questions.defaults || {}
    S.answers = { contexts: [...(d.contexts || [])], vibe: d.vibe || 'auto', discovery: d.discovery || 'balanced', universes: [...(d.universes || [])], free_text: '',
      energy: d.energy || 'normal', time: d.time || 'medium', discovery_by_ctx: { ...(d.discovery_by_ctx || {}) }, avoid: [...(d.avoid || [])], seed: d.seed || null }
    if (S.screen === 'today' && !S.inQuestions && !S.genJob) renderToday()
  } catch (e) { console.warn(e) }
}

function renderPrepCard() {
  const el = $('screen-today')
  const c = S.status?.counts || {}
  const j = S.prepJob || {}
  const p = j.progress || {}
  const pct = p.total ? Math.round(100 * (p.done || 0) / p.total) : (c.liked ? Math.round(100 * c.classified_liked / c.liked) : 5)
  el.innerHTML = `
    <h2>On fait connaissance</h2>
    <p class="muted">Première analyse de ta bibliothèque : likes, albums, écoutes, puis chaque morceau est classé (ambiance, énergie, contextes…). Ça prend quelques minutes, une seule fois — tu peux fermer l'app, ça reprendra où ça s'est arrêté.</p>
    <div class="card">
      <div class="row"><span class="spinner"></span><span class="grow small">${esc(j.message || 'Préparation…')}</span></div>
      <div class="progress"><div style="width:${pct}%"></div></div>
      <div class="small muted mono">${c.classified_liked || 0} / ${c.liked || '?'} likes classés</div>
    </div>
    ${c.classified_liked >= 30 ? `<button class="btn block" onclick="forceToday()">Générer quand même avec ce qui est prêt</button>` : ''}`
}

function forceToday() { S.forceReady = true; renderToday() }

function renderToday() {
  const el = $('screen-today')
  if (S.genJob) return renderGenerating()
  if (S.inQuestions) return renderQuestion()
  const st = S.status
  if (!st) return
  if (st.missing_scopes?.length && !isLibraryReady()) { renderPrepCard(); el.insertAdjacentHTML('afterbegin', `<div class="card accent stack"><b>Reconnexion Spotify nécessaire</b><div class="small">Nouvelles autorisations : écoutes récentes, tops, artistes suivis.</div><button class="btn primary block" onclick="login()">Reconnecter Spotify</button></div>`); return }
  if (!isLibraryReady() && !S.forceReady && !(st.generation)) return renderPrepCard()
  const scopeBanner = st.missing_scopes?.length ? `
    <div class="card accent stack"><b>Une reconnexion Spotify est nécessaire</b><div class="small">Musester a besoin de nouvelles autorisations (écoutes récentes, tops, artistes suivis) pour apprendre de ce que tu écoutes vraiment.</div><button class="btn primary block" onclick="login()">Reconnecter Spotify</button></div>` : ''
  const gen = st.generation
  const q = S.questions
  const greet = q?.greeting || 'Salut !'
  const dateStr = new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })
  if (gen && gen.summary) {
    el.innerHTML = `${scopeBanner}<div class="hero"><div class="hero-ic">${ic('sun')}</div><h2>${esc(greet)}</h2><div class="date">${dateStr}</div><div class="small" style="margin-top:6px;color:#cfe3d5">Tes playlists du jour sont prêtes.</div></div><div id="today-playlists"><div class="row"><span class="spinner"></span></div></div><div id="home"></div>`
    renderTodayPlaylists()
    loadHome(true)
    $('home').insertAdjacentHTML('beforebegin', radioCard())
    return
  }
  const d = q?.defaults || {}
  const autoCtx = (d.contexts || []).map(c => CTX_FR[c] || c).join(' · ')
  el.innerHTML = `${scopeBanner}
    <div class="hero"><div class="hero-ic">${ic('sun')}</div><h2>${esc(greet)}</h2><div class="date">${dateStr}</div></div>
    <div class="big-choice">
      <button class="primary" onclick="startQuestions()">${ic('chat')}<span class="t">Quelques questions</span><span class="s">${q ? q.questions.length + 1 : '…'} petites questions, déjà préremplies · ~1 min</span></button>
      <button onclick="generate('auto')">${ic('wand')}<span class="t">Fais-moi confiance</span><span class="s">${autoCtx ? esc(autoCtx) : 'D\'après tes habitudes'}</span></button>
    </div>
    ${radioCard()}
    ${!isLibraryReady() ? `<p class="warn">Analyse encore en cours : ${st.counts.classified_liked}/${st.counts.liked} likes classés.</p>` : ''}
    <div id="home"></div>`
  loadHome(false)
}

// Étagères défilantes de l'accueil
function shelf(title, icon, tiles, more = '') {
  if (!tiles.length) return ''
  return `<div class="section-title"><h3>${ic(icon)}${title}</h3>${more}</div><div class="shelf">${tiles.join('')}</div>`
}
const trackTile = (t, sub) => `<button class="tile" onclick="showTrack('${t.id}')">${t.cover ? `<img src="${esc(t.cover)}" alt="" loading="lazy">` : `<div class="ph">${ic('note')}</div>`}<span class="t">${esc(t.name)}</span><span class="s">${esc(sub ?? (t.artists || []).join(', '))}</span></button>`

async function loadHome(generated) {
  const box = $('home')
  if (!box) return
  let h
  try { h = await api(`/api/home?day=${today()}`) } catch (e) { return }
  if (!$('home')) return
  const ago = (iso) => { const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000); return d <= 0 ? "aujourd'hui" : d === 1 ? 'hier' : `il y a ${d} j` }
  const parts = []
  if (generated) parts.push(shelf('Tes découvertes du jour', 'sparkle', h.discoveries.map(t => trackTile(t, t.playlist))))
  parts.push(shelf('Tes playlists permanentes', 'bookmark',
    [...h.permanents.map(p => `<button class="tile" onclick="go('perm');setTimeout(()=>showPermanent('${p.id}'),50)">${mosaic(p.covers, 'tile-m')}<span class="t">${esc(p.name)}</span><span class="s">${p.count} titres</span></button>`),
      `<button class="tile new" onclick="go('perm')"><div class="ph">${ic('plus')}</div><span class="t">Nouvelle</span><span class="s">à partir d'une envie</span></button>`]))
  parts.push(shelf('Tu écoutes en ce moment', 'headphones', h.recent_plays.map(t => trackTile(t))))
  parts.push(shelf('Tes derniers likes', 'heart', h.recent_likes.map(t => trackTile(t, ago(t.at)))))
  box.innerHTML = parts.join('')
}

// ── mode radio ───────────────────────────────────────────────────────────
// Musester choisit le titre suivant pendant que tu écoutes. L'app ouverte
// relance le serveur toutes les 20 s (il peut dormir) ; Spotify ne permet
// que d'AJOUTER à la file, d'où une petite avance de 2-3 titres.
const RADIO_CTX = ['chill', 'focus', 'drive', 'workout', 'social', 'party', 'morning']
function radioCard() {
  const r = S.radio
  return `<button class="card radio-card row" onclick="openRadio()">${ic('radio')}<span class="grow"><b>Mode radio</b><span class="small muted" style="display:block">${r?.on ? `En cours · ${esc(r.theme_label || '')}${r.current ? ' · ' + esc(r.current.name) : ''}` : 'Je choisis le titre suivant pendant que tu écoutes'}</span></span><span class="chev">${ic('chev')}</span></button>`
}

async function openRadio(seed = null) {
  if (!S.radio) { try { S.radio = await api('/api/radio') } catch (e) { toast(e.message, true); return } }
  S.radioSeed = seed
  S.radioOpen = true
  drawRadio()
}

function drawRadio() {
  const r = S.radio || {}
  if (!S.radioOpen) return
  const tr = (t) => t ? `<div class="track" onclick="showTrack('${t.id}')">${cover(t.cover)}<div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}</div></div></div>` : ''
  let body
  if (r.missing_scopes?.length) {
    body = `<p class="small">Le mode radio a besoin de deux nouvelles autorisations Spotify (voir ce qui joue, ajouter à la file d'attente) et d'un compte <b>Premium</b>.</p>
      <button class="btn primary block" onclick="login()">Reconnecter Spotify</button>`
  } else if (!r.on) {
    const g = S.status?.generation?.summary?.intent?.contexts?.[0]
    S.radioCtx = S.radioCtx || (RADIO_CTX.includes(g) ? g : 'chill')
    body = `<p class="small muted">Lance la lecture, je choisis la suite au fil de l'eau : si tu passes deux titres d'affilée, je change de direction (genre voisin ou autre énergie). Les titres passés comptent comme des skips.</p>
      ${S.radioSeed ? `<div class="info">${ic('wand')} À partir de « ${esc(S.radioSeed.label)} »</div>` : ''}
      <div class="small muted" style="margin:12px 0 6px">Pour quel moment ?</div>
      <div class="chips">${RADIO_CTX.map(c => `<button class="chip ${S.radioCtx === c ? 'on' : ''}" onclick="S.radioCtx='${c}';drawRadio()">${esc(CTX_FR[c] || c)}</button>`).join('')}</div>
      <p class="small muted" style="margin-top:12px">Spotify doit être ouvert sur un de tes appareils (Premium).</p>
      <button class="btn primary block" id="radio-go" onclick="radioStart()">${ic('play')}Démarrer la radio</button>`
  } else {
    body = `${r.idle ? `<div class="warn">Autre chose joue sur Spotify : la radio attend (elle reprend dès qu'un de ses titres joue).</div>` : ''}
      <div class="small muted">${esc(r.context_label || '')} · ${esc(r.theme_label || '')}${r.energy_shift ? (r.energy_shift > 0 ? ' · plus d\'énergie' : ' · plus calme') : ''} · ${r.played} écouté${r.played > 1 ? 's' : ''}, ${r.skipped} passé${r.skipped > 1 ? 's' : ''}</div>
      <div class="section-title"><h3>${ic('play')}En ce moment</h3></div>${tr(r.current) || '<p class="muted small">—</p>'}
      <div class="section-title"><h3>${ic('list')}À suivre</h3><span class="n">${(r.ahead || []).length}</span></div>${(r.ahead || []).map(tr).join('') || '<p class="muted small">Je choisis la suite…</p>'}
      ${(r.turns || []).length ? `<div class="small muted" style="margin-top:10px">${ic('shuffle')} Changements de direction : ${r.turns.map(t => esc(t.to)).join(', ')}</div>` : ''}
      ${r.streak ? `<div class="small muted">${r.streak} titre passé : encore un et je change de direction.</div>` : ''}
      <div class="row" style="margin-top:14px"><a class="btn grow spotify" href="https://open.spotify.com/playlist/${r.playlist}" target="_blank" rel="noopener">${ic('play')}Spotify</a><button class="btn grow danger" onclick="radioStop()">Arrêter la radio</button></div>
      <p class="small muted" style="margin-top:10px">Garde l'app ouverte (même en arrière-plan quelques minutes) : c'est elle qui me réveille pour choisir la suite. Arrêter la radio ne coupe pas la musique.</p>`
  }
  openSheet(`<div class="sheet-head"><div class="cover">${ic('radio')}</div><div class="grow"><h3>Mode radio</h3><div class="small muted">${r.on ? 'Allumée' : 'Éteinte'}</div></div></div>${body}`)
  $('sheet').dataset.radio = '1'
}

async function radioStart() {
  const go = $('radio-go'); if (go) { go.disabled = true; go.innerHTML = '<span class="spinner"></span>Je lance…' }
  try {
    S.radio = await api('/api/radio/start', { method: 'POST', body: { context: S.radioCtx, seed: S.radioSeed?.id } })
    S.radioSeed = null
    radioLoop(); updateRadioPill(); drawRadio()
    if (S.screen === 'today' && !S.inQuestions && !S.genJob) renderToday()
  } catch (e) { toast(e.message, true); if ($('radio-go')) { $('radio-go').disabled = false; $('radio-go').innerHTML = `${ic('play')}Démarrer la radio` } }
}

async function radioStop() {
  try { S.radio = await api('/api/radio/stop', { method: 'POST' }); updateRadioPill(); drawRadio(); if (S.screen === 'today') renderToday() } catch (e) { toast(e.message, true) }
}

let _radioTimer = null
function radioLoop() {
  clearInterval(_radioTimer)
  _radioTimer = setInterval(radioTick, 20000)
}
async function radioTick() {
  if (!S.radio?.on) { clearInterval(_radioTimer); return }
  if (document.visibilityState !== 'visible' && Date.now() - (S.radioHidden || Date.now()) > 10 * 60000) return
  try {
    S.radio = await api('/api/radio/tick', { method: 'POST' })
    if (S.radio.error) toast(S.radio.error, true)
    updateRadioPill()
    if (S.radioOpen && $('sheet').dataset.radio === '1' && !$('sheet').classList.contains('hidden')) drawRadio()
  } catch (e) { console.warn(e) }
}
function updateRadioPill() {
  const p = $('radio-pill')
  if (!p) return
  p.classList.toggle('hidden', !S.radio?.on)
  p.innerHTML = `${ic('radio')}radio`
}

// ── questions ────────────────────────────────────────────────────────────
function startQuestions() {
  if (!S.questions) { toast('Questions en cours de préparation…'); loadQuestions(); return }
  S.inQuestions = true; S.qIndex = 0; renderQuestion()
}

function renderQuestion() {
  const el = $('screen-today')
  const qs = S.questions.questions
  const total = qs.length + 1
  const dots = Array.from({ length: total }, (_, i) => `<i class="${i <= S.qIndex ? 'on' : ''}"></i>`).join('')
  if (S.qIndex >= qs.length) {
    el.innerHTML = `<div class="qcard"><div class="dots">${dots}</div>
      <div class="q">Autre chose à me dire ?</div>
      <textarea id="free" placeholder="Facultatif — ex. « pas de rap aujourd'hui », « 2 h de route », « soirée jeux avec des potes »…">${esc(S.answers.free_text || '')}</textarea>
      <div class="foot"><button class="btn" onclick="S.qIndex--;renderQuestion()">${ic('back')}</button>
      <button class="btn primary grow" onclick="S.answers.free_text=$('free').value;S.inQuestions=false;generate('guided')">Générer mes playlists</button></div></div>`
    return
  }
  const q = qs[S.qIndex]
  const cur = S.answers[q.dimension]
  const isOn = (v) => q.multi ? (cur || []).includes(v) : cur === v
  let body
  if (q.dimension === 'avoid') {
    body = `<div class="chips">${(S.questions.families || []).map(o => `<button class="chip ${(cur || []).includes(o.value) ? 'on' : ''}" onclick="pick('avoid','${o.value}',true)">${esc(o.label)}</button>`).join('')}</div>
      <p class="muted small" style="margin-top:12px">Aucun = rien à éviter. Seulement pour aujourd'hui.</p>`
  } else if (q.dimension === 'seed') {
    const sd = S.answers.seed
    body = `${sd ? `<div class="chips"><button class="chip on" onclick="S.answers.seed=null;renderQuestion()">${ic(sd.kind === 'artist' ? 'user' : 'note')}${esc(sd.label)} ${ic('x')}</button></div>` : ''}
      <div class="search" style="margin-top:10px">${ic('search')}<input type="search" id="seed-q" placeholder="Un titre ou un artiste…" oninput="seedSearch()"></div>
      <div id="seed-res"></div>
      <p class="muted small" style="margin-top:12px">Facultatif : la playlist qui lui va le mieux part de ce titre (ou de cet artiste), avec des morceaux qui lui ressemblent.</p>`
  } else if (q.dimension === 'discovery' && (S.answers.contexts || []).length > 1) {
    const byc = S.answers.discovery_by_ctx || {}
    body = (S.answers.contexts || []).map(c => `<div class="small muted" style="margin:10px 0 4px">${esc(CTX_FR[c] || c)}</div>
      <div class="chips">${q.options.map(o => `<button class="chip ${(byc[c] || S.answers.discovery) === o.value ? 'on' : ''}" onclick="pickDisc('${c}','${o.value}')">${esc(o.label)}</button>`).join('')}</div>`).join('')
  } else {
    body = `<div class="chips">${q.options.map(o => `<button class="chip ${isOn(o.value) ? 'on' : ''}" onclick="pick('${q.dimension}','${o.value}',${q.multi})">${esc(o.label)}</button>`).join('')}</div>`
  }
  el.innerHTML = `<div class="qcard"><div class="dots">${dots}</div>
    <div class="q">${esc(q.text)}</div>
    ${body}
    ${q.dimension === 'contexts' ? '<p class="muted small" style="margin-top:12px">Une playlist par moment (4 max) — les moments proches sont regroupés.</p>' : ''}
    ${q.dimension === 'universes' ? '<p class="muted small" style="margin-top:12px">Aucun = laisse faire. Simple préférence : le contexte passe avant.</p>' : ''}
    <div class="foot">
      ${S.qIndex > 0 ? `<button class="btn" onclick="S.qIndex--;renderQuestion()">${ic('back')}</button>` : `<button class="btn" onclick="S.inQuestions=false;renderToday()">${ic('x')}</button>`}
      <button class="btn primary grow" onclick="nextQ()">Suivant</button>
    </div></div>`
}

function pick(dim, val, multi) {
  if (multi) {
    const arr = S.answers[dim] || []
    S.answers[dim] = arr.includes(val) ? arr.filter(x => x !== val) : [...arr, val]
    if (dim === 'contexts' && S.answers[dim].length > 4) { S.answers[dim].shift(); toast('4 playlists maximum') }
  } else S.answers[dim] = val
  renderQuestion()
}

function pickDisc(ctx, val) {
  S.answers.discovery_by_ctx = { ...(S.answers.discovery_by_ctx || {}), [ctx]: val }
  renderQuestion()
}

let _st
function seedSearch() {
  clearTimeout(_st)
  _st = setTimeout(async () => {
    const q = $('seed-q')?.value.trim() || ''
    const box = $('seed-res')
    if (!box) return
    if (q.length < 2) { box.innerHTML = ''; return }
    try {
      const [tr, ar] = await Promise.all([api(`/api/search?kind=track&q=${encodeURIComponent(q)}`), api(`/api/search?kind=artist&q=${encodeURIComponent(q)}`)])
      S.seedRes = [...ar.slice(0, 3).map(a => ({ kind: 'artist', id: a.id, label: a.name, sub: 'Artiste', cover: a.image })),
        ...tr.slice(0, 8).map(t => ({ kind: 'track', id: t.id, label: `${t.name} — ${(t.artists || [])[0] || ''}`, sub: t.album || '', cover: t.cover }))]
      if (!$('seed-res')) return
      $('seed-res').innerHTML = S.seedRes.map((r, i) => `<div class="track" onclick="pickSeed(${i})">${cover(r.cover, r.kind === 'artist')}<div class="grow"><div class="tt">${esc(r.label)}</div><div class="ta">${esc(r.sub)}</div></div></div>`).join('') || '<p class="muted small">Rien trouvé dans ta bibliothèque.</p>'
    } catch (e) { toast(e.message, true) }
  }, 250)
}
function pickSeed(i) { const r = S.seedRes[i]; S.answers.seed = { kind: r.kind, id: r.id, label: r.label }; renderQuestion() }

function nextQ() {
  const q = S.questions.questions[S.qIndex]
  if (q.dimension === 'contexts' && !(S.answers.contexts || []).length) { toast('Choisis au moins un contexte'); return }
  S.qIndex++; renderQuestion()
}

// ── génération ───────────────────────────────────────────────────────────
async function generate(mode, context = null, seed = null) {
  try {
    const body = { day: today(), mode, context }
    if (seed) body.seed = seed
    if (mode === 'guided') body.answers = S.answers
    const { job_id } = await api('/api/generate', { method: 'POST', body })
    S.genJob = { id: job_id, message: 'C\'est parti…' }
    if (S.screen !== 'today') go('today'); else renderGenerating()
    const j = await pollJob(job_id, (j) => { S.genJob = j; if (S.screen === 'today') renderGenerating() })
    S.genJob = null
    if (j.status === 'error') toast(j.error || 'Erreur de génération', true)
    else if (j.result?.errors?.length) j.result.errors.forEach(e => toast(e, true))
    await refreshStatus()
    renderToday()
  } catch (e) { S.genJob = null; toast(e.message, true); renderToday() }
}

function renderGenerating() {
  $('screen-today').innerHTML = `<h2>Je compose…</h2>
    <div class="card"><div class="row"><span class="spinner"></span><span class="grow">${esc(S.genJob?.message || '…')}</span></div></div>
    <p class="muted small">Ça prend un peu plus longtemps quand je pars chercher des découvertes pour une playlist, ou quand je vérifie tes règles.</p>`
}

function mixBar(mix) {
  const tot = Object.values(mix || {}).reduce((a, b) => a + b, 0) || 1
  return `<div class="mixbar">${CAT_ORDER.filter(c => mix?.[c]).map(c => `<span style="width:${100 * mix[c] / tot}%;background:var(--c-${c})"></span>`).join('')}</div>
    <div class="legend">${CAT_ORDER.filter(c => mix?.[c]).map(c => `<span><i style="background:var(--c-${c})"></i>${CAT_FR[c]} ${mix[c]}</span>`).join('')}</div>`
}

// Genres réellement présents (part de la durée)
function famLine(fams) {
  if (!fams?.length) return ''
  return `<div class="small muted fam-line">${ic('note')}${fams.map(f => `${esc(f.label)} ${Math.round(100 * f.share)} %`).join(' · ')}</div>`
}

function rulesLine(r) {
  if (!r || !r.rules) return ''
  const n = (r.removed || []).length
  return `<div class="rules-ok">${ic('shield')}${n ? `Règles vérifiées · ${n} titre${n > 1 ? 's' : ''} remplacé${n > 1 ? 's' : ''}` : 'Tes règles sont respectées'}</div>`
}

async function renderTodayPlaylists() {
  const box = $('today-playlists')
  const gen = S.status.generation
  const sum = gen.summary || {}
  let pls = []
  try { pls = await api(`/api/playlists?day=${today()}`) } catch (e) { toast(e.message, true) }
  if (!$('today-playlists')) return
  const extra = []
  if (sum.free_summary) extra.push(`<div class="small row">${ic('chat')}<span>J'ai compris : « ${esc(sum.free_summary)} »</span></div>`)
  ;(sum.unplaced_musts || []).forEach(m => extra.push(`<div class="small muted row">${ic('star')}<span>${esc(m.label)} n'allait avec aucune playlist du jour — il reviendra dans un contexte qui lui correspond.</span></div>`))
  ;(sum.errors || []).forEach(e => extra.push(`<div class="err">${esc(e)}</div>`))
  box.innerHTML = pls.map(p => `
    <div class="card pl">
      <div class="head" onclick="showPlaylist('${p.spotify_id}')">
        ${mosaic(p.covers)}
        <div class="grow"><div class="name">${esc(p.name.split(' — ')[0])}</div>
          <div class="meta">${mins(p.duration_ms)} min · ${p.count} titres${p.theme_label ? ' · ' + esc(p.theme_label) : ''}</div></div>
      </div>
      ${p.from ? `<div class="small row" style="margin-top:6px">${ic('wand')}<span>À partir de « ${esc(p.from.label)} »</span></div>` : ''}
      ${mixBar(p.mix)}
      ${famLine(p.families)}
      ${rulesLine(p.rules)}
      ${(p.warnings || []).map(w => `<div class="warn">${esc(w)}</div>`).join('')}
      ${(p.musts || []).length ? `<div class="small muted row" style="margin-top:6px">${ic('star')}<span>${p.musts.map(m => esc(m.label)).join(', ')}</span></div>` : ''}
      <div class="actions">
        <a class="btn small spotify" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">${ic('play')}Écouter</a>
        <button class="btn small" onclick="showPlaylist('${p.spotify_id}')">Voir les titres</button>
        <button class="btn small ghost" onclick="regen('${p.context}')" aria-label="Refaire cette playlist">${ic('refresh')}</button>
      </div>
    </div>`).join('') + (extra.length ? `<div class="card stack">${extra.join('')}</div>` : '') + `
    <div class="row" style="margin-top:6px">
      <button class="btn small grow" onclick="startQuestions()">${ic('chat')}Mes réponses</button>
      <button class="btn small grow" onclick="regenAll()">${ic('refresh')}Tout refaire</button>
    </div>`
}

function regen(ctx) { if (confirm('Refaire cette playlist ? Son contenu sera remplacé.')) generate('again', ctx) }
function regenAll() { if (confirm('Refaire toutes les playlists du jour avec les mêmes réponses ?')) generate('again') }

async function showPlaylist(id) {
  openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>')
  try {
    const all = await api(`/api/playlists?day=${today()}&detail=1`)
    const p = all.find(x => x.spotify_id === id)
    if (!p) return closeSheet()
    const removed = p.rules?.removed || []
    openSheet(`<div class="sheet-head">${mosaic(p.covers, 'big')}
        <div class="grow"><h3>${esc(p.name.split(' — ')[0])}</h3>
        <div class="small muted">${mins(p.duration_ms)} min · ${p.count} titres${p.theme_label ? ' · ' + esc(p.theme_label) : ''}</div></div></div>
      ${mixBar(p.mix)}
      ${famLine(p.families)}
      ${rulesLine(p.rules)}
      ${removed.length ? `<div class="info">Retirés car contraires à tes règles : ${removed.map(r => `<b>${esc(r.name)}</b> (${esc(r.artist)}) — ${esc(r.why)}`).join(' · ')}</div>` : ''}
      <a class="btn block spotify" style="margin:12px 0 6px" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">${ic('play')}Écouter sur Spotify</a>
      <p class="small muted" style="margin:10px 0 0">${ic('more')} sur un titre : le retirer d'ici, pour aujourd'hui ou pour de bon — il est remplacé aussitôt.</p>
      <div class="search" style="margin-top:10px">${ic('search')}<input type="search" id="pl-q" placeholder="Chercher dans la playlist…" oninput="plFilter()"></div>
      <div id="pl-tracks">${p.tracks.map(t => trackRow(t, true)).join('')}</div>`)
    S.pl = { id, context: p.context }
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

function trackRow(t, editable = false) {
  const why = t.why || []
  return `<div class="track-wrap" data-id="${t.id}"><div class="track" onclick="showTrack('${t.id}')">
    ${cover(t.cover)}
    <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}</div>
    ${why.length ? `<div class="reasons">${why.map(reasonChip).join('')}</div>` : ''}</div>
    ${editable ? `<button class="btn small ghost" onclick="event.stopPropagation();plActions('${t.id}')" aria-label="Retirer ce titre">${ic('more')}</button>` : `<span class="chev">${ic('chev')}</span>`}
  </div><div class="pl-actions hidden"></div></div>`
}

// Retirer un titre depuis la playlist (remplacé aussitôt par le suivant)
const PL_ACTIONS = [
  ['here_possible', 'Pas idéal ici', 'Il pourra revenir dans ce type de playlist, mais rarement.'],
  ['here_excluded', 'Jamais dans ce type de playlist', 'Il reste proposé ailleurs.'],
  ['today', "Pas aujourd'hui", "Écarté pour la journée, rien d'autre ne change."],
  ['never', 'Plus jamais', 'Passe en « Pas pour moi ».'],
]
function plActions(tid) {
  const box = document.querySelector(`#pl-tracks .track-wrap[data-id="${tid}"] .pl-actions`)
  if (!box) return
  document.querySelectorAll('#pl-tracks .pl-actions').forEach(b => { if (b !== box) b.classList.add('hidden') })
  box.innerHTML = PL_ACTIONS.map(([m, l, d]) => `<button class="pl-act" onclick="plRemove('${tid}','${m}',this)"><b>${l}</b><span>${d}</span></button>`).join('')
  box.classList.toggle('hidden')
}
// Recherche dans la playlist ouverte (côté app, sans appel serveur)
function plFilter() {
  const q = norm($('pl-q')?.value || '')
  document.querySelectorAll('#pl-tracks > .track-wrap').forEach(el => {
    const txt = `${el.querySelector('.tt')?.textContent || ''} ${el.querySelector('.ta')?.textContent || ''}`
    el.classList.toggle('hidden', !!q && !norm(txt).includes(q))
  })
}
const norm = (x) => String(x).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()

async function plRemove(tid, mode, btn) {
  const wrap = btn.closest('.track-wrap')
  wrap.classList.add('busy')
  wrap.querySelector('.pl-actions').innerHTML = '<div class="row small"><span class="spinner"></span>Je cherche un remplaçant…</div>'
  try {
    const r = await api(`/api/playlists/${S.pl.id}/track/${tid}/remove`, { method: 'POST', body: { mode } })
    if (r.track) wrap.outerHTML = trackRow(r.track, true); else wrap.remove()
    toast(r.track ? `Remplacé par « ${r.track.name} »` : 'Retiré (aucun remplaçant compatible)')
    if (S.screen === 'today' && $('today-playlists')) renderTodayPlaylists()
  } catch (e) { wrap.classList.remove('busy'); wrap.querySelector('.pl-actions').classList.add('hidden'); toast(e.message, true) }
}

// ── fiche morceau ────────────────────────────────────────────────────────
async function getVocab() { if (!S.vocab) S.vocab = await api('/api/vocab'); return S.vocab }

// Caractéristiques en mots simples (valeurs internes → libellés humains)
const TRAITS = [
  { k: 'energy', label: 'Énergie', vals: [1, 2, 3, 4, 5], words: ['Très calme', 'Calme', 'Modérée', 'Énergique', 'À fond'], scale: true },
  { k: 'valence', label: 'Humeur', vals: [1, 2, 3, 4, 5], words: ['Sombre', 'Plutôt triste', 'Neutre', 'Plutôt gaie', 'Rayonnante'], scale: true },
  { k: 'heaviness', label: 'Son', vals: [1, 2, 3, 4, 5], words: ['Doux', 'Léger', 'Musclé', 'Puissant', 'Saturé'], scale: true },
  { k: 'danceability', label: 'Ça danse ?', vals: [1, 2, 3, 4, 5], words: ['Pas du tout', 'Un peu', 'Moyennement', 'Oui', 'Carrément'], scale: true },
  { k: 'tempo', label: 'Rythme', vals: ['slow', 'mid', 'fast'], words: ['Lent', 'Modéré', 'Rapide'] },
  { k: 'vocals', label: 'Voix', vals: ['instrumental', 'sparse', 'vocal'], words: ['Instrumental', 'Quelques voix', 'Chanté'] },
  { k: 'lyrics_focus', label: 'Paroles', vals: [0, 1, 2], words: ['Accessoires', 'Comptent un peu', 'Au premier plan'] },
  { k: 'texture', label: 'Couleur sonore', vals: ['acoustic', 'electric', 'electronic', 'orchestral', 'mixed'], words: ['Acoustique', 'Guitares électriques', 'Électronique', 'Orchestral', 'Mélangé'] },
]
// Ambiances : ce que chacune veut dire (l'« Humeur » au-dessus, elle, mesure
// seulement si c'est sombre ou lumineux — une ambiance dit QUELLE émotion)
const MOODS = {
  euphoric: ['euphorique', 'Explosion de joie, on lève les bras.'],
  uplifting: ['inspirant', "Donne de l'élan et de l'espoir, même sur un tempo lent."],
  playful: ['léger', 'Joueur, malicieux, ne se prend pas au sérieux.'],
  festive: ['festif', 'Fait pour faire la fête ensemble.'],
  groovy: ['groovy', 'Le rythme qui fait bouger la tête.'],
  triumphant: ['triomphant', 'La victoire, le héros qui revient.'],
  epic: ['épique', 'Grand, ample, cinématographique.'],
  warm: ['chaleureux', 'Réconfortant, comme un plaid.'],
  romantic: ['romantique', 'Tendre, amoureux.'],
  peaceful: ['apaisant', 'Calme intérieur, repos.'],
  dreamy: ['rêveur', 'Flottant, la tête dans les nuages.'],
  nostalgic: ['nostalgique', 'Le doux-amer des souvenirs.'],
  melancholic: ['mélancolique', 'Tristesse douce, contemplative.'],
  introspective: ['introspectif', 'Tourné vers soi, pensif.'],
  mysterious: ['mystérieux', 'Intrigant, énigmatique.'],
  tense: ['tendu', 'Suspense, quelque chose se prépare.'],
  dark: ['sombre', 'Noir, inquiétant.'],
  aggressive: ['rageur', 'Colère, défouloir.'],
}
const SCOPE_FR = { track: 'Ce titre', album: "L'album", artist: "L'artiste" }

function historyLine(t) {
  const n = t.plays.length
  const parts = []
  if (n) {
    const d = Math.round((Date.now() - new Date(t.plays[0]).getTime()) / 86400000)
    parts.push(`Écouté ${n === 1 ? 'une fois' : n + ' fois'} ces derniers temps, la dernière fois ${d <= 0 ? "aujourd'hui" : d === 1 ? 'hier' : `il y a ${d} jours`}.`)
  } else parts.push('Aucune écoute récente remontée par Spotify.')
  const p = t.proposals.length
  parts.push(p ? `Proposé ${p === 1 ? 'une fois' : p + ' fois'} par Musester, la dernière dans « ${esc((t.proposals[0].name || '').split(' — ')[0] || t.proposals[0].day)} ».` : 'Jamais encore proposé par Musester.')
  const L = t.listening || {}
  const extra = []
  if (L.phase) extra.push(`En ce moment : <b>${esc(L.phase)}</b>.`)
  if (L.loops) extra.push(`Écouté ${L.loops} fois d'affilée.`)
  if (L.musester) extra.push(`${L.musester} écoute${L.musester > 1 ? 's' : ''} depuis une playlist Musester.`)
  if (L.skips_21d) extra.push(`Passé ${L.skips_21d} fois ces 3 dernières semaines.`)
  if (L.mostly?.length) extra.push(`Tu l'écoutes surtout ${esc(L.mostly.join(', '))}.`)
  if (L.skipped_when?.length) extra.push(`Tu le passes surtout ${esc(L.skipped_when.join(' et '))} : je l'évite seulement dans ces moments-là.`)
  if (L.tired) extra.push('Je le mets un peu de côté pour ne pas te lasser : il reviendra tout seul.')
  return parts.concat(extra).join(' ')
}

const CTX_LEVEL = { ideal: 'idéal', ok: 'possible', no: '' }
const LEVEL_OF = { 3: 'ideal', 2: 'ok', 1: 'ok', 0: 'no' }

// Après une correction : la proposer pour le reste de l'album / de l'artiste
function propBar(t) {
  const e = S.lastEdit
  if (!e || !t.liked) return ''
  return `<div class="prop-bar">${ic('wand')}<div class="grow"><div class="small">Appliquer « ${esc(e.label)} » aussi à…</div>
    <div class="row" style="margin-top:6px"><button class="btn small" onclick="propLoad('album')">l'album</button><button class="btn small" onclick="propLoad('artist')">l'artiste</button><button class="linkish" onclick="S.lastEdit=null;drawTrack()">non merci</button></div>
    <div id="prop-box"></div></div></div>`
}
async function propLoad(scope) {
  const box = $('prop-box'), id = S.track.id
  box.innerHTML = '<span class="spinner"></span>'
  try {
    const list = await api(`/api/track/${id}/siblings?scope=${scope}`)
    if (!list.length) { box.innerHTML = `<p class="small muted">Aucun autre titre liké ${scope === 'album' ? 'de cet album' : 'de cet artiste'}.</p>`; return }
    box.innerHTML = `<div class="prop-list">${list.map(x => `<label class="row"><input type="checkbox" value="${x.id}" checked><span class="grow small">${esc(x.name)}${scope === 'artist' && x.album ? ` <span class="muted">· ${esc(x.album)}</span>` : ''}</span></label>`).join('')}</div>
      <button class="btn primary block" style="margin-top:8px" onclick="propApply()">Appliquer aux titres cochés</button>`
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>` }
}
async function propApply() {
  const ids = [...document.querySelectorAll('#prop-box input:checked')].map(i => i.value)
  if (!ids.length) return
  const e = S.lastEdit
  try {
    const r = await api(`/api/track/${S.track.id}/propagate`, { method: 'POST', body: { feature: e.feature, value: e.value, track_ids: ids } })
    toast(`Appliqué à ${r.applied} titre${r.applied > 1 ? 's' : ''}`)
    S.lastEdit = null; drawTrack()
  } catch (err) { toast(err.message, true) }
}

async function showTrack(id, keepScroll = false) {
  if (!keepScroll) { openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>'); S.lastEdit = null; S.ctxOpen = null }
  try {
    const [t, v] = await Promise.all([api(`/api/track/${id}`), getVocab()])
    // Fiche fermée ou autre titre ouvert entre-temps : on n'écrase rien
    if (keepScroll && (S.track?.id !== id || $('sheet').classList.contains('hidden'))) return
    S.track = t
    drawTrack(keepScroll)
  } catch (e) { if (!keepScroll) openSheet(`<p class="err">${esc(e.message)}</p>`); else toast(e.message, true) }
}

// Relit la fiche sans spinner (après une modification déjà affichée)
const quietTrack = (id) => showTrack(id, true)

function drawTrack(keepScroll = true) {
  const prevScroll = $('sheet').scrollTop
  const t = S.track, v = S.vocab, id = t.id
  {
    const f = t.features || {}
    const st = t.statuses || {}
    const origin = t.liked ? `${ic('heart')}<span>Dans tes likes depuis le ${dateFr(t.added_at)}</span>` : t.discovery ? `${ic('sparkle')}<span>Découverte${t.discovery.reason ? ' — ' + esc(t.discovery.reason) : ''}</span>` : `${ic('info')}<span>Hors de ta bibliothèque</span>`
    const scopes = [['track', id, t.name], ['album', t.album_id, t.album], ['artist', t.artist_ids?.[0], t.artists?.[0]]]
    const prioRows = scopes.filter(([, iid]) => iid).map(([sc, iid, lbl]) => `
      <div class="list-item" onclick="pickStatus('${sc}','${iid}',${jsAttr(lbl)},'${id}')">
        <div class="grow"><div class="type">${SCOPE_FR[sc]}</div><div class="lbl">${esc(lbl || '')}</div></div>
        <span class="status-pill ${st[sc] || 'normal'}">${ic(STATUS_ICON[st[sc] || 'normal'])}${STATUS_WORD[st[sc] || 'normal']}</span><span class="chev">${ic('chev')}</span></div>`).join('')
    const ctxs = t.contexts || []
    const ctxChips = ctxs.map(c => `<button class="chip ctx ${c.level}${c.human ? ' mine-chip' : ''}${S.ctxOpen === c.id ? ' open' : ''}" onclick="S.ctxOpen=S.ctxOpen==='${c.id}'?null:'${c.id}';drawTrack()">${c.level !== 'no' ? ic('check') : ''}${esc(CTX_FR[c.id] || c.label)}${CTX_LEVEL[c.level] ? `<small>${CTX_LEVEL[c.level]}</small>` : ''}</button>`).join('')
    const oc = ctxs.find(c => c.id === S.ctxOpen)
    const ctxChooser = oc ? `<div class="ctx-choose"><div class="small"><b>${esc(CTX_FR[oc.id] || oc.label)}</b> — ${oc.human ? 'réglé par toi' : "avis de l'IA"}</div>
      <div class="seg">${[[3, 'Idéal'], [2, 'Possible'], [0, 'Exclu']].map(([v, l]) => `<button class="${oc.human && LEVEL_OF[v] === oc.level ? 'on' : ''}" onclick="setCtx('${id}','${oc.id}',${v})">${l}</button>`).join('')}</div>
      ${oc.human ? `<button class="linkish" onclick="setCtx('${id}','${oc.id}',null)">Laisser l'IA décider</button>` : ''}</div>` : ''
    const humanCtx = ctxs.filter(c => c.human)
    const fam = f.family
    const traitRows = TRAITS.filter(tr => f[tr.k] && f[tr.k].value !== null && f[tr.k].value !== undefined).map(tr => {
      const m = f[tr.k]
      const i = tr.vals.findIndex(x => String(x) === String(m.value))
      const mine = m.source !== 'ai' && m.source !== 'audio'
      const word = (x) => { const j = tr.vals.findIndex(y => String(y) === String(x)); return tr.words[j] ?? x }
      const heard = m.audio_value !== undefined && m.audio_value !== null
      const both = heard ? `<div class="small muted both">IA : ${esc(word(m.ai_value))} · écoute : ${esc(word(m.audio_value))}</div>` : ''
      return `<div class="trait" id="trait-${tr.k}">
        <div class="top" onclick="toggleTrait('${tr.k}')"><span class="k">${tr.label}</span>
          <span class="v">${esc(tr.words[i] ?? m.value)}${mine ? '<span class="mine">modifié par toi</span>' : m.source === 'audio' ? '<span class="mine audio">entendu</span>' : ''} <span class="chev">${ic('chev')}</span></span></div>
        ${tr.scale ? `<div class="scale">${tr.vals.map((_, j) => `<i class="${j <= i ? 'on' : ''}"></i>`).join('')}</div>` : ''}
        <div class="choices hidden">${both}${tr.vals.map((x, j) => `<button class="chip ${j === i ? 'on' : ''}" onclick="setFeature('${id}','${tr.k}',${JSON.stringify(x).replace(/"/g, '&quot;')})">${tr.words[j]}</button>`).join('')}
          ${mine ? `<button class="linkish" onclick="resetFeature('${id}','${tr.k}')">revenir à l'avis de l'IA</button>` : ''}</div>
      </div>`
    }).join('')
    const famRow = fam ? `<div class="trait" id="trait-family">
        <div class="top" onclick="toggleTrait('family')"><span class="k">Genre</span>
        <span class="v">${esc(v.family_fr[fam.value] || fam.value)}${f.subgenre?.value && f.subgenre.value.toLowerCase() !== fam.value && f.subgenre.value.toLowerCase() !== (v.family_fr[fam.value] || '').toLowerCase() ? ` <span class="muted small">(${esc(f.subgenre.value)})</span>` : ''}${fam.source !== 'ai' ? '<span class="mine">modifié par toi</span>' : ''} <span class="chev">${ic('chev')}</span></span></div>
        <div class="choices hidden">${v.families.map(x => `<button class="chip ${x === fam.value ? 'on' : ''}" onclick="setFeature('${id}','family','${x}')">${esc(v.family_fr[x] || x)}</button>`).join('')}
        ${fam.source !== 'ai' ? `<button class="linkish" onclick="resetFeature('${id}','family')">revenir à l'avis de l'IA</button>` : ''}</div></div>` : ''
    const moods = (f.moods?.value || []).filter(m => MOODS[m])
    const reviewBar = t.liked || t.discovery ? (t.reviewed
      ? `<div class="reviewed-bar on">${ic('badge')}<span class="grow">Fiche vérifiée par toi</span><button class="linkish" onclick="setReviewed('${id}',false)">retirer</button></div>`
      : `<button class="reviewed-bar" onclick="setReviewed('${id}',true)">${ic('badge')}<span class="grow">Tout est juste ? Marquer la fiche comme vérifiée</span></button>`) : ''
    openSheet(`
      <div class="sheet-head">${t.cover ? `<img class="cover" src="${esc(t.cover)}" alt="">` : `<div class="cover">${ic('note')}</div>`}
        <div class="grow"><h3>${esc(t.name)}${t.reviewed ? `<span class="rv" title="Vérifiée">${ic('badge')}</span>` : ''}</h3><div class="muted small">${esc(t.artists.join(', '))}</div><div class="muted small">${esc(t.album || '')}</div></div></div>
      <div class="lead row">${origin}</div>
      ${(t.why || []).length ? `<div class="reasons">${t.why.map(reasonChip).join('')}</div>` : ''}
      ${t.blocked ? `<div class="warn">Ce titre n'est jamais proposé : tu l'as marqué « Pas pour moi ».</div>` : ''}
      <a class="btn block spotify" style="margin-top:14px" href="https://open.spotify.com/track/${id}" target="_blank" rel="noopener">${ic('play')}Écouter sur Spotify</a>
      ${t.features ? `<button class="btn block" style="margin-top:8px" onclick="openRadio({id:'${id}',label:${jsAttr(t.name)}})">${ic('radio')}Radio à partir de ce titre</button>` : ''}
      ${t.features ? `<button class="btn block" style="margin-top:8px" onclick="seedPlaylist('${id}',${jsAttr(t.name + ' — ' + (t.artists[0] || ''))})">${ic('wand')}Une playlist du jour à partir de ce titre</button>` : ''}
      ${reviewBar}
      ${propBar(t)}

      <h3>Ton avis</h3>
      <div class="card prio-rows" style="margin:0;padding:4px 14px">${prioRows}</div>

      <h3>Convient pour</h3>
      ${ctxChips ? `<div class="chips">${ctxChips}</div>${ctxChooser}
      <div class="info">Pas une liste figée : chaque jour je compose selon tes réponses. Un titre « idéal » passe en priorité, un titre « possible » peut aussi entrer, seules les situations barrées lui sont fermées. Touche une situation pour la régler.${humanCtx.length > 1 ? ` <button class="linkish" onclick="resetCtx('${id}',${jsAttr(humanCtx.map(c => c.id).join(','))})">Tout laisser à l'IA</button>` : ''}</div>` : '<p class="muted small">Pas encore analysé.</p>'}

      <h3>Son profil</h3>
      ${famRow || traitRows ? `<div class="card" style="margin:0;padding:4px 14px">${famRow}${traitRows}</div>
        ${moods.length ? `<div class="moods"><span class="k">Ambiance</span>${moods.map(m => `<button class="chip static" onclick="moodInfo('${m}')">${MOODS[m][0]}</button>`).join('')}</div><div id="mood-info" class="info hidden"></div>` : ''}
        <div class="info">${t.audio ? "Estimé par l'IA et par l'écoute d'un extrait de 30 s : l'écoute décide pour la voix, l'énergie, la danse et le rythme quand l'IA connaît mal le titre (« entendu »)." : "Estimé par l'IA (pas encore écouté)."} Si quelque chose sonne faux, touche la ligne pour corriger : ton avis prime toujours.</div>
        ${t.audio ? `<button class="btn block pv" style="margin-top:8px" data-pv="${id}" data-l="Écouter l'extrait (30 s)" onclick="togglePreview('${id}')">${ic(_pvId === id && _pv && !_pv.paused ? 'pause' : 'play')}${_pvId === id && _pv && !_pv.paused ? 'Pause' : "Écouter l'extrait (30 s)"}</button>` : ''}` : '<p class="muted small">Pas encore analysé.</p>'}

      <h3>Historique</h3>
      <p class="small muted">${historyLine(t)}</p>`)
    if (keepScroll) $('sheet').scrollTop = prevScroll
  }
}

// Ajoute le titre à l'intention du jour : la playlist qui lui va le mieux est
// refaite en partant de lui (ou la journée démarre, si rien n'est encore généré)
function seedPlaylist(id, label) {
  const has = !!S.status?.generation?.summary
  if (!confirm(has ? `Refaire la playlist du jour qui lui va le mieux, en partant de « ${label} » ?` : `Générer les playlists du jour, l'une partant de « ${label} » ?`)) return
  closeSheet()
  generate('seed', null, { kind: 'track', id, label })
}

function moodInfo(m) {
  const el = $('mood-info')
  el.innerHTML = `<b>${MOODS[m][0]}</b> — ${MOODS[m][1]}`
  el.classList.remove('hidden')
}

function toggleTrait(k) {
  const el = document.querySelector(`#trait-${k} .choices`)
  if (el) el.classList.toggle('hidden')
}

// Corrections de la fiche : affichées tout de suite, enregistrées ensuite,
// annulées si le serveur refuse.
async function optimistic(apply, call, after) {
  const snap = JSON.stringify(S.track)
  apply(S.track)
  drawTrack()
  try { await call(); after && after() } catch (e) {
    if (S.track && JSON.stringify(S.track) !== snap) { S.track = JSON.parse(snap); drawTrack() }
    toast(e.message, true)
  }
}
const putCtx = (id, values) => api(`/api/track/${id}/contexts`, { method: 'PUT', body: { values } })

function setCtx(id, ctx, v) {
  const word = { 3: 'idéal', 2: 'possible', 0: 'exclu' }[v]
  optimistic(t => {
    const c = t.contexts.find(x => x.id === ctx)
    if (v === null) c.human = false; else { c.level = LEVEL_OF[v]; c.human = true; t.reviewed = true }
    S.lastEdit = { feature: 'ctx:' + ctx, value: v, label: `${CTX_FR[ctx] || ctx} : ${v === null ? "avis de l'IA" : word}` }
  }, () => putCtx(id, { [ctx]: v }), () => { markLibReviewed(id); if (v === null) quietTrack(id) })
}
function resetCtx(id, list) {
  const values = Object.fromEntries(list.split(',').map(c => [c, null]))
  optimistic(t => t.contexts.forEach(c => { if (c.id in values) c.human = false }), () => putCtx(id, values), () => quietTrack(id))
}
function featureLabel(feature, value) {
  if (feature === 'family') return `Genre : ${S.vocab?.family_fr?.[value] || value}`
  const tr = TRAITS.find(x => x.k === feature)
  if (!tr) return feature
  const i = tr.vals.findIndex(x => String(x) === String(value))
  return `${tr.label} : ${tr.words[i] ?? value}`
}
function setFeature(id, feature, value) {
  optimistic(t => { t.features[feature] = { ...(t.features[feature] || {}), value, source: 'human' }; t.reviewed = true; S.lastEdit = { feature, value, label: featureLabel(feature, value) } },
    () => api(`/api/track/${id}/feature`, { method: 'PUT', body: { feature, value } }), () => { markLibReviewed(id); quietTrack(id) })
}
function resetFeature(id, feature) {
  optimistic(t => { const m = t.features[feature]; if (m) { m.value = m.ai_value; m.source = 'ai' } },
    () => api(`/api/track/${id}/feature`, { method: 'DELETE', body: { feature } }), () => quietTrack(id))
}
function markLibReviewed(id, on = true) {
  const it = S.lib.items.find(i => i.id === id)
  if (it && it.reviewed !== on) { it.reviewed = on; if (S.screen === 'library') drawLibList() }
}
function setReviewed(id, on) {
  optimistic(t => { t.reviewed = on }, () => api(`/api/track/${id}/review`, { method: on ? 'PUT' : 'DELETE' }),
    () => { markLibReviewed(id, on); toast(on ? 'Fiche marquée comme vérifiée' : 'Marque retirée') })
}

const LEVEL_DESC = {
  avoid: 'Ne me le propose plus.',
  normal: 'Comme le reste, au gré des envies.',
  deepen: "Fais-m'en découvrir plus : plus d'occasions de sortir, et ses autres titres.",
  favorite: 'Revient plus souvent.',
  must: 'Toujours dans une playlist du jour où il a sa place — jamais forcé ailleurs.',
}

function pickStatus(scope, itemId, label, back = null) {
  const fromTrack = back && S.track?.id === back
  const cur = fromTrack ? S.track.statuses?.[scope] : S.statusOf[`${scope}:${itemId}`]
  S.returnTo = back
  openSheet(`<div class="type">${SCOPE_FR[scope]}</div><h3 style="margin:2px 0 0">${esc(label)}</h3>
    <div class="levels">${STATUS_ORDER.map(k => `<button class="level ${k} ${k === (cur || 'normal') ? 'on' : ''}" onclick="setStatus('${scope}','${itemId}','${k}',${jsAttr(label)})">
      <span class="e">${ic(STATUS_ICON[k])}</span><span class="grow"><div class="t">${STATUS_WORD[k]}</div><div class="d">${LEVEL_DESC[k]}</div></span></button>`).join('')}</div>
    ${scope !== 'track' ? `<p class="muted small" style="margin-top:12px">S'applique à tous ses titres, sauf ceux que tu as réglés un par un.</p>
      <h3>Dans tes likes</h3><div id="item-tracks"><span class="spinner"></span></div>` : ''}`)
  if (scope !== 'track') loadItemTracks(scope, itemId)
}

async function loadItemTracks(scope, id) {
  try {
    const r = await api(`/api/browse?kind=track&${scope}=${encodeURIComponent(id)}`)
    const box = $('item-tracks')
    if (!box) return
    box.innerHTML = r.items.length ? `<div class="card" style="padding:4px 14px;margin:0">${r.items.map(libTrackRow).join('')}</div>` : '<p class="muted small">Aucun titre liké.</p>'
  } catch {}
}

async function setStatus(scope, itemId, status, label) {
  const back = S.returnTo
  const done = async () => {
    toast(`${label} : ${STATUS_WORD[status]}`)
    S.statusOf[`${scope}:${itemId}`] = status
    const it = S.lib.items.find(i => i.id === itemId)
    if (it) it.status = status
    if (back && S.track?.id === back) {
      S.track.statuses = { ...(S.track.statuses || {}), [scope]: status }
      if (scope === 'track') S.track.reviewed = true
      drawTrack(false)
      quietTrack(back)
    } else if (back) showTrack(back); else closeSheet()
    if (S.screen === 'library') drawLibList()
  }
  try {
    await api('/api/priority', { method: 'PUT', body: { scope, item_id: itemId, status, label } })
    await done()
  } catch (e) {
    // Réponse perdue (réseau, serveur qui redémarre) : on vérifie si c'est passé
    try {
      const rows = await api('/api/priorities')
      const r = rows.find(x => x.scope === scope && x.item_id === itemId)
      if ((r ? r.status : 'normal') === status) return done()
    } catch {}
    toast(e.message, true)
  }
}

// ── mes goûts ────────────────────────────────────────────────────────────
const LIB_TABS = [['track', 'Titres'], ['artist', 'Artistes'], ['album', 'Albums'], ['disc', 'Découvertes'], ['deep', 'À approfondir'], ['judge', 'À trancher']]
const TYPE_PLURAL = { track: 'titres', artist: 'artistes', album: 'albums' }

function renderLibrary() {
  const el = $('screen-library')
  el.innerHTML = `<h2>Mes goûts</h2>
    <div class="tabs" id="lib-tabs">${LIB_TABS.map(([k, l]) => `<button class="${S.lib.tab === k ? 'on' : ''}" onclick="libTab('${k}')">${l}</button>`).join('')}</div>
    <div id="lib-body"></div>`
  renderLibBody()
}

function libTab(k) {
  S.lib = { ...S.lib, tab: k, filter: 'all', q: '', items: [], total: 0 }
  document.querySelectorAll('#lib-tabs button').forEach((b, i) => b.classList.toggle('on', LIB_TABS[i][0] === k))
  renderLibBody()
}

function renderLibBody() {
  const box = $('lib-body')
  if (!box) return
  if (S.lib.tab === 'disc') return renderDiscovery(box)
  if (S.lib.tab === 'deep') return renderSuggestions(box)
  if (S.lib.tab === 'judge') return renderJudge(box)
  const k = S.lib.tab
  const filters = [['all', 'Tout', null], ['must', 'Indispensables', 'star'], ['favorite', "J'adore", 'heart'], ['deepen', 'À explorer', 'compass'], ['avoid', 'Pas pour moi', 'ban']]
  if (k === 'track') filters.push(['todo', 'À vérifier', null], ['reviewed', 'Vérifiés', 'badge'])
  box.innerHTML = `<div class="search">${ic('search')}<input type="search" id="lib-q" placeholder="Filtrer mes ${TYPE_PLURAL[k]}…" value="${esc(S.lib.q)}" oninput="debouncedBrowse()"></div>
    <div class="filters">${filters.map(([f, l, i]) => `<button class="chip ${S.lib.filter === f ? 'on' : ''}" onclick="libFilter('${f}')">${i ? ic(i) : ''}${l}</button>`).join('')}</div>
    <div id="lib-list"><div class="row" style="margin-top:16px"><span class="spinner"></span></div></div>`
  browse(true)
}

function libFilter(f) { S.lib.filter = f; renderLibBody() }

let _bt
function debouncedBrowse() { clearTimeout(_bt); _bt = setTimeout(() => { S.lib.q = $('lib-q').value.trim(); browse(true) }, 250) }

async function browse(reset) {
  const k = S.lib.tab
  const offset = reset ? 0 : S.lib.items.length
  let r
  try { r = await api(`/api/browse?kind=${k}&filter=${S.lib.filter}&offset=${offset}&q=${encodeURIComponent(S.lib.q)}`) } catch (e) { $('lib-list').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  if (S.lib.tab !== k) return
  S.lib.items = reset ? r.items : [...S.lib.items, ...r.items]
  S.lib.total = r.total
  r.items.forEach(i => { S.statusOf[`${k}:${i.id}`] = i.status })
  drawLibList()
}

const libTrackRow = (i) => `<div class="track" onclick="showTrack('${i.id}')">${cover(i.cover)}
  <div class="grow"><div class="tt">${esc(i.name)}${i.reviewed ? `<span class="rv">${ic('badge')}</span>` : ''}</div><div class="ta">${esc(i.sub)}</div></div>
  ${statusPill(i.status)}<span class="chev">${ic('chev')}</span></div>`

function drawLibList() {
  const box = $('lib-list')
  if (!box) return
  const k = S.lib.tab
  const items = S.lib.items
  const sentence = {
    all: S.lib.q ? `${S.lib.total} résultat${S.lib.total > 1 ? 's' : ''}` : k === 'track' ? `Tes ${S.lib.total} titres likés, du plus récent au plus ancien` : `Les ${S.lib.total} ${TYPE_PLURAL[k]} de tes likes, du plus présent au moins présent`,
    todo: `${S.lib.total} titres dont tu n'as pas encore vérifié la fiche`,
    reviewed: `${S.lib.total} fiches vérifiées par toi`,
  }[S.lib.filter] || `${S.lib.total} ${S.lib.total > 1 ? TYPE_PLURAL[k] : TYPE_PLURAL[k].slice(0, -1)}`
  if (!items.length) {
    box.innerHTML = `<div class="card empty">${ic(S.lib.filter === 'all' ? 'search' : STATUS_ICON[S.lib.filter] || 'badge', 'big')}${S.lib.q ? 'Rien trouvé.' : S.lib.filter === 'all' ? 'Rien ici pour l\'instant.' : 'Aucun élément à ce niveau.'}</div>`
    return
  }
  const row = (i) => k === 'track' ? libTrackRow(i) : `<div class="track" onclick="pickStatus('${k}','${i.id}',${jsAttr(i.name)})">${cover(i.cover, k === 'artist')}
      <div class="grow"><div class="tt">${esc(i.name)}</div><div class="ta">${i.n} titre${i.n > 1 ? 's' : ''} liké${i.n > 1 ? 's' : ''}${i.sub ? ' · ' + esc(i.sub) : ''}</div></div>
      ${statusPill(i.status)}<span class="chev">${ic('chev')}</span></div>`
  box.innerHTML = `<p class="small muted" style="margin:4px 0 8px">${sentence}${k === 'track' && S.lib.filter === 'all' && !S.lib.q ? ` · <span class="rv-inline">${ic('badge')}</span> = fiche vérifiée` : ''}</p>
    <div class="card" style="padding:4px 14px;margin:0">${items.map(row).join('')}</div>
    ${items.length < S.lib.total ? `<button class="btn block" style="margin-top:10px" onclick="this.disabled=true;browse(false)">Voir plus (${S.lib.total - items.length})</button>` : ''}`
}

async function renderDiscovery(box) {
  box.innerHTML = '<div class="row" style="margin-top:16px"><span class="spinner"></span></div>'
  let d
  try { d = await api('/api/discovery') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const waiting = d.items.filter(i => i.status === 'active')
  const adopted = d.counts.filter(c => c.status === 'adopted').reduce((a, c) => a + c.n, 0)
  const recent = d.recent || []
  box.innerHTML = `<div class="info" style="margin-top:4px">${ic('info')} Les découvertes ne sont pas une liste figée : à chaque génération, si une playlist manque de nouveautés dans <i>son</i> style et <i>sa</i> situation, je pars en chercher qui lui vont, d'après les artistes que tu aimes dans ce style.${adopted ? ` Tu en as déjà liké ${adopted}.` : ''}</div>
    <div class="section-title"><h3>${ic('sparkle')}Proposées récemment</h3><span class="n">${recent.length}</span></div>
    ${recent.length ? `<div class="card" style="padding:4px 14px;margin:0">${recent.map(i => `
      <div class="track" onclick="showTrack('${i.track_id}')">${cover(i.cover)}
        <div class="grow"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}</div>
        <div class="reasons">${i.playlist ? `<span class="reason">${ic('list')}${esc(i.playlist)}</span>` : ''}${i.heard ? `<span class="reason good">${ic('headphones')}écoutée</span>` : ''}${i.status === 'adopted' ? `<span class="reason good">${ic('heart')}likée</span>` : ''}</div></div>
        <span class="chev">${ic('chev')}</span></div>`).join('')}</div>` : `<div class="card empty">${ic('sparkle', 'big')}Pas encore de découverte proposée.</div>`}
    <details class="card" style="margin-top:16px"><summary class="row between"><b>En attente</b><span class="muted small">${waiting.length} titres</span></summary>
      <p class="small muted" style="margin:8px 0">Déjà trouvées, elles attendent une playlist qui leur va. Le ${ic('x')} en retire une.</p>
      ${waiting.slice(0, 60).map(i => `
      <div class="track disc-row"><div onclick="showTrack('${i.track_id}')">${cover(i.cover)}</div>
        <div class="grow" onclick="showTrack('${i.track_id}')"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}</div>
        ${i.reason ? `<div class="reasons"><span class="reason">${esc(i.reason)}</span></div>` : ''}</div>
        <button class="btn small ghost" onclick="event.stopPropagation();rejectDisc('${i.track_id}',this)" aria-label="Retirer">${ic('x')}</button></div>`).join('')}
    </details>`
}

// ── À trancher : l'IA et l'écoute de l'extrait ne sont pas d'accord ───────
const FEAT_FR = { energy: 'Énergie', vocals: 'Voix', danceability: 'Ça danse ?' }
async function renderJudge(box) {
  box.innerHTML = '<div class="row" style="margin-top:16px"><span class="spinner"></span></div>'
  let d
  try { d = await api('/api/arbitrage') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  if (S.lib.tab !== 'judge') return
  S.judge = d
  const c = d.calibration || { total: 0, min: 50, features: {} }
  const calib = c.active
    ? `<div class="card calib"><b>${ic('check')}Calibré sur tes ${c.total} réponses</b>${Object.entries(c.features).map(([k, s]) => `
        <div class="row between small"><span>${FEAT_FR[k] || k}</span><span class="muted">IA juste ${Math.round(s.ai * 100)} % · écoute ${Math.round(s.audio * 100)} %${s.winner ? ` → <b>${s.winner === 'audio' ? "l'écoute" : "l'IA"} l'emporte</b>` : ''}</span></div>`).join('')}</div>`
    : `<div class="calib-bar"><div class="row between small"><span>Calibration</span><span class="muted">${c.total} / ${c.min} réponses</span></div><div class="bar"><i style="width:${Math.min(100, c.total / c.min * 100)}%"></i></div></div>`
  box.innerHTML = `<div class="info" style="margin-top:4px">${ic('headphones')} Pour ces titres, l'IA et l'écoute d'un extrait de 30 s se contredisent nettement. Écoute, puis touche la bonne valeur : ta réponse corrige le titre et m'apprend à qui faire confiance. Les plus importants (ceux qui tournent le plus) d'abord.</div>
    ${calib}
    <p class="small muted" style="margin:10px 0 8px">${d.analyzed} titres sur ${d.tracks} écoutés · ${d.total} à trancher</p>
    ${d.items.length ? `<div id="judge-list">${d.items.map(judgeCard).join('')}</div>`
      : `<div class="card empty">${ic('check', 'big')}${d.analyzed ? "Rien à trancher : l'IA et l'écoute sont d'accord." : "Aucun titre n'a encore été analysé à l'écoute."}</div>`}`
}

function judgeCard(i) {
  return `<div class="card judge" id="jg-${i.id}">
    <div class="track" style="border:0;padding:0">${cover(i.cover)}
      <div class="grow" onclick="showTrack('${i.id}')"><div class="tt">${esc(i.name)}</div><div class="ta">${esc(i.artists.join(', '))}${i.ai_known ? '' : ' · <span class="muted">inconnu de l\'IA</span>'}</div></div>
      <button class="btn small pv" data-pv="${i.id}" onclick="togglePreview('${i.id}')" aria-label="Écouter l'extrait">${ic('play')}</button></div>
    ${i.features.map(f => `<div class="jf" data-f="${f.feature}">
      <div class="small"><b>${esc(f.label)}</b></div>
      <div class="chips">${f.options.map(o => {
        const tags = [String(o.value) === String(f.ai) ? 'IA' : '', String(o.value) === String(f.audio) ? 'écoute' : ''].filter(Boolean)
        return `<button class="chip ${tags.length ? 'cand' : ''}" onclick="judge('${i.id}','${f.feature}',${JSON.stringify(o.value).replace(/"/g, '&quot;')},this)">${esc(o.label)}${tags.length ? `<small>${tags.join(' · ')}</small>` : ''}</button>`
      }).join('')}</div>
      <button class="linkish small" onclick="judge('${i.id}','${f.feature}',null,this)">Je ne sais pas</button></div>`).join('')}
  </div>`
}

async function judge(id, feature, value, btn) {
  const row = btn.closest('.jf'), card = btn.closest('.judge')
  row.querySelectorAll('button').forEach(b => b.disabled = true)
  try {
    await api('/api/arbitrage', { method: 'POST', body: { track_id: id, feature, value } })
    row.innerHTML = `<div class="small muted row">${ic('check')}${esc(FEAT_FR[feature] || feature)} : ${value === null ? 'passé' : 'noté'}</div>`
    if (!card.querySelector('.jf .chips')) setTimeout(() => { card.classList.add('gone'); setTimeout(() => card.remove(), 250) }, 500)
  } catch (e) { row.querySelectorAll('button').forEach(b => b.disabled = false); toast(e.message, true) }
}

// Extrait de 30 s : la source est une redirection publique, chargée
// directement dans le geste (exigé par iOS pour lancer le son)
let _pv = null, _pvId = null
function togglePreview(id) {
  if (!_pv) {
    _pv = new Audio()
    const sync = () => document.querySelectorAll('[data-pv]').forEach(b => {
      const on = !_pv.paused && b.dataset.pv === _pvId
      b.classList.toggle('on', on)
      b.innerHTML = ic(on ? 'pause' : 'play') + (b.dataset.l ? (on ? 'Pause' : b.dataset.l) : '')
    })
    _pv.onplay = _pv.onpause = _pv.onended = sync
    _pv.onerror = () => { toast("Pas d'extrait pour ce titre", true); sync() }
  }
  if (_pvId === id && !_pv.paused) return _pv.pause()
  if (_pvId !== id) { _pv.src = `${API}/api/preview/${id}`; _pvId = id }
  _pv.play().catch(() => {})
}

// Artistes / albums à approfondir, repérés automatiquement
const SUGGEST_ICON = { few_known: 'headphones', saved_unplayed: 'disc', adopted: 'sparkle' }
async function renderSuggestions(box) {
  box.innerHTML = '<div class="row" style="margin-top:16px"><span class="spinner"></span></div>'
  let items
  try { items = await api('/api/suggestions') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  box.innerHTML = `<div class="info" style="margin-top:4px">${ic('compass')} Des artistes et albums que tu gagnerais à creuser. « À explorer » : je glisse 2-3 de leurs titres que tu ne connais pas chaque jour, dans les playlists où ils vont bien.</div>
    ${items.length ? `<div class="card" style="padding:4px 14px;margin:0">${items.map(i => `
      <div class="track sug-row" data-k="${i.scope}:${i.id}">${cover(i.cover, i.scope === 'artist')}
        <div class="grow"><div class="tt">${esc(i.name)}</div><div class="ta">${i.scope === 'album' ? 'Album' : 'Artiste'}${i.sub ? ' · ' + esc(i.sub) : ''}</div>
        <div class="reasons"><span class="reason">${ic(SUGGEST_ICON[i.kind] || 'info')}${esc(i.reason)}</span></div>
        <div class="row" style="margin-top:6px;gap:6px"><button class="btn small primary" onclick="exploreItem('${i.scope}','${i.id}',this)">${ic('compass')}À explorer</button>
        <button class="btn small ghost" onclick="dismissSug('${i.scope}','${i.id}',this)">Pas maintenant</button></div></div></div>`).join('')}</div>`
      : `<div class="card empty">${ic('compass', 'big')}Rien à te suggérer pour l'instant : ça viendra avec tes écoutes.</div>`}`
  S.sugItems = Object.fromEntries(items.map(i => [`${i.scope}:${i.id}`, i]))
}

async function exploreItem(scope, id, btn) {
  const row = btn.closest('.sug-row')
  const it = (S.sugItems || {})[`${scope}:${id}`] || {}
  btn.disabled = true
  try {
    const { job_id } = await api('/api/explore', { method: 'POST', body: { scope, item_id: id, label: it.name } })
    row.querySelector('.row').innerHTML = `<span class="small muted row"><span class="spinner"></span>Je cherche des titres…</span>`
    const j = await pollJob(job_id)
    const n = j.result?.added || 0
    if (row.isConnected) row.querySelector('.row').innerHTML = `<span class="small row">${ic('check')}À explorer${n ? ` · ${n} titres trouvés` : ''}</span>`
    if (j.status === 'error') toast(j.error || 'Recherche impossible', true)
  } catch (e) { btn.disabled = false; toast(e.message, true) }
}

async function dismissSug(scope, id, btn) {
  try { await api('/api/suggestions/dismiss', { method: 'POST', body: { scope, item_id: id } }); btn.closest('.sug-row').remove() } catch (e) { toast(e.message, true) }
}

async function rejectDisc(id, btn) {
  try { await api(`/api/discovery/${id}`, { method: 'DELETE' }); btn.closest('.track').remove(); toast('Retiré') } catch (e) { toast(e.message, true) }
}

// ── playlists permanentes ────────────────────────────────────────────────
async function renderPermanents() {
  const el = $('screen-perm')
  el.innerHTML = `<h2>Permanentes</h2>
    <p class="muted small">Des playlists qui restent, à côté de celles du jour. Décris une envie : je choisis dans tes likes, l'IA relit chaque titre, et la playlist s'enrichit toute seule de tes nouveaux likes qui lui vont.</p>
    <div class="card create">
      <textarea id="perm-prompt" placeholder="Ex. « métal symphonique épique pour courir », « mes chansons françaises douces », « musiques de jeux vidéo pour bosser »"></textarea>
      <div id="perm-job"></div>
      <button class="btn primary block" id="perm-go" onclick="createPermanent()">${ic('wand')}Créer la playlist</button>
    </div>
    <div id="perm-list"><div class="row"><span class="spinner"></span></div></div>`
  if (S.permJob) showPermJob()
  loadPermanents()
}

async function loadPermanents() {
  let list
  try { list = await api('/api/permanent') } catch (e) { $('perm-list').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const box = $('perm-list')
  if (!box) return
  if (!list.length) { box.innerHTML = `<div class="card empty">${ic('bookmark', 'big')}Aucune playlist permanente pour l'instant.</div>`; return }
  box.innerHTML = list.map(p => `
    <div class="card pl">
      <div class="head" onclick="showPermanent('${p.id}')">${mosaic(p.covers)}
        <div class="grow"><div class="name">${esc(p.name)}</div>
        <div class="meta">${p.status === 'active' ? `${p.count} titres` : p.status === 'building' ? 'en préparation…' : 'vide'}${p.auto_update ? ' · se met à jour' : ''}</div></div></div>
      ${p.understood ? `<div class="small muted" style="margin-top:8px">« ${esc(p.prompt)} »</div>` : ''}
      <div class="actions">
        ${p.spotify_id ? `<a class="btn small spotify" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">${ic('play')}Écouter</a>` : ''}
        <button class="btn small" onclick="showPermanent('${p.id}')">Voir les titres</button>
        <button class="btn small ghost" onclick="refreshPermanent('${p.id}')" aria-label="Mettre à jour">${ic('refresh')}</button>
      </div>
    </div>`).join('')
}

function showPermJob() {
  const b = $('perm-job')
  if (!b) return
  b.innerHTML = S.permJob ? `<div class="row" style="margin:10px 0"><span class="spinner"></span><span class="small grow">${esc(S.permJob.message || '…')}</span></div>` : ''
  const go = $('perm-go')
  if (go) go.disabled = !!S.permJob
}

async function runPermJob(start, okMsg) {
  try {
    const { job_id } = await start()
    S.permJob = { message: 'C\'est parti…' }
    showPermJob()
    const j = await pollJob(job_id, (j) => { S.permJob = j; showPermJob() })
    S.permJob = null
    showPermJob()
    if (j.status === 'error') toast(j.error || 'Erreur', true)
    else toast(okMsg(j.result || {}))
    if (S.screen === 'perm') loadPermanents()
  } catch (e) { S.permJob = null; showPermJob(); toast(e.message, true) }
}

function createPermanent() {
  const prompt = $('perm-prompt').value.trim()
  if (prompt.length < 4) { toast('Décris la playlist que tu veux'); return }
  runPermJob(() => api('/api/permanent', { method: 'POST', body: { prompt } }), r => { $('perm-prompt') && ($('perm-prompt').value = ''); return `Playlist créée : ${r.count} titres` })
}

function refreshPermanent(id, prompt = null) {
  closeSheet()
  if (S.screen !== 'perm') go('perm')
  runPermJob(() => api(`/api/permanent/${id}`, { method: 'POST', body: prompt ? { prompt } : {} }), r => r.added ? `${r.added} nouveau${r.added > 1 ? 'x' : ''} titre${r.added > 1 ? 's' : ''}` : 'Déjà à jour')
}

async function showPermanent(id) {
  openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>')
  try {
    const p = await api(`/api/permanent/${id}`)
    openSheet(`<div class="sheet-head">${mosaic(p.covers, 'big')}
        <div class="grow"><h3>${esc(p.name)}</h3><div class="small muted">${p.tracks.length} titres</div></div></div>
      ${p.understood ? `<div class="info">${ic('chat')} J'ai compris : ${esc(p.understood)}</div>` : ''}
      ${p.spotify_id ? `<a class="btn block spotify" style="margin:12px 0 6px" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">${ic('play')}Écouter sur Spotify</a>` : ''}
      <div class="card" style="margin:10px 0;padding:12px 14px">
        <div class="row between"><div class="grow"><b>Ajouter mes nouveaux likes</b><div class="small muted">Quand tu likes un titre qui lui va, il y entre tout seul.</div></div>
        ${sw(p.auto_update, `togglePermAuto('${id}',${!p.auto_update})`, 'Mise à jour automatique')}</div>
      </div>
      <details class="card" style="margin:10px 0"><summary class="row">${ic('pencil')}<b>Modifier la demande</b></summary>
        <textarea id="perm-edit" style="margin-top:10px">${esc(p.prompt)}</textarea>
        <button class="btn primary block" style="margin-top:8px" onclick="refreshPermanent('${id}', $('perm-edit').value.trim())">Refaire avec cette demande</button>
      </details>
      <div class="row" style="margin:6px 0 4px">
        <button class="btn small grow" onclick="refreshPermanent('${id}')">${ic('refresh')}Mettre à jour</button>
        <button class="btn small grow danger" onclick="deletePermanent('${id}')">${ic('trash')}Supprimer</button>
      </div>
      <h3>Titres</h3>
      ${p.excluded ? `<p class="small muted">${p.excluded} titre${p.excluded > 1 ? 's' : ''} retiré${p.excluded > 1 ? 's' : ''} par toi — ils ne reviendront pas.</p>` : ''}
      <div>${p.tracks.map(t => `<div class="track">
        <div onclick="showTrack('${t.id}')">${cover(t.cover)}</div>
        <div class="grow" onclick="showTrack('${t.id}')"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}</div></div>
        <button class="btn small ghost" onclick="removePermTrack('${id}','${t.id}',this)" aria-label="Retirer">${ic('x')}</button></div>`).join('')}</div>`)
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

async function togglePermAuto(id, on) {
  const b = document.querySelector('#sheet .switch')
  if (b) { b.classList.toggle('on', on); b.setAttribute('aria-checked', on); b.setAttribute('onclick', `togglePermAuto('${id}',${!on})`) }
  try { await api(`/api/permanent/${id}`, { method: 'PUT', body: { auto_update: on } }); if (S.screen === 'perm') loadPermanents() } catch (e) { toast(e.message, true); showPermanent(id) }
}
async function removePermTrack(pid, tid, btn) {
  try { await api(`/api/permanent/${pid}/track/${tid}`, { method: 'DELETE' }); btn.closest('.track').remove(); toast('Retiré de la playlist'); if (S.screen === 'perm') loadPermanents() } catch (e) { toast(e.message, true) }
}
async function deletePermanent(id) {
  if (!confirm('Supprimer cette playlist permanente (aussi dans Spotify) ?')) return
  try { await api(`/api/permanent/${id}`, { method: 'DELETE' }); closeSheet(); toast('Supprimée'); loadPermanents() } catch (e) { toast(e.message, true) }
}

// ── historique ───────────────────────────────────────────────────────────
async function renderHistory() {
  const el = $('screen-history')
  el.innerHTML = '<h2>Historique</h2><div class="row"><span class="spinner"></span></div>'
  let h
  try { h = await api('/api/history') } catch (e) { el.innerHTML = `<h2>Historique</h2><p class="err">${esc(e.message)}</p>`; return }
  const heard = h.proposals?.proposed ? Math.round(100 * (h.proposals.heard || 0) / h.proposals.proposed) : 0
  // Une entrée par jour : la dernière génération du jour (les régénérations la remplacent)
  const byDay = {}
  h.generations.forEach(g => { if (!byDay[g.day] && g.summary?.playlists?.length) byDay[g.day] = g })
  const todayStr = today()
  el.innerHTML = `<h2>Historique</h2>
    <div class="stats">
      <div class="stat">${ic('list')}<b>${h.proposals?.proposed || 0}</b><span>titres proposés</span></div>
      <div class="stat">${ic('headphones')}<b>${heard} %</b><span>écoutés ensuite</span></div>
      <div class="stat">${ic('heart')}<b>${h.adopted}</b><span>découvertes likées</span></div>
    </div>
    <p class="small muted">Musester réutilise toujours les mêmes playlists dans Spotify : celles d'un jour passé ont depuis été remplies à nouveau.</p>
    ${Object.entries(byDay).sort((x, y) => y[0].localeCompare(x[0])).map(([day, g]) => `<h3 style="text-transform:capitalize">${dateFr(day, { weekday: 'long', day: 'numeric', month: 'long' })}</h3>
      <div class="card" style="padding:4px 14px">${g.summary.playlists.map(p => `<div class="track" ${day === todayStr ? `onclick="window.open('https://open.spotify.com/playlist/${p.spotify_id}','_blank')"` : ''}>
        <div class="cover">${ic('list')}</div>
        <div class="grow"><div class="tt">${esc(p.name.split(' — ')[0])}</div>
        <div class="ta">${p.minutes} min · ${p.tracks} titres${g.mode === 'auto' ? ' · mode confiance' : ''}</div>
        ${p.listen ? `<div class="ta">${ic('headphones')} ${p.listen.reached > 0 ? `écoutée jusqu'au titre ${p.listen.reached} · ${p.listen.heard} titre${p.listen.heard > 1 ? 's' : ''} entendu${p.listen.heard > 1 ? 's' : ''}` : 'pas lancée depuis Musester'}</div>` : ''}</div>
        ${day === todayStr ? `<span class="chev">${ic('play')}</span>` : ''}</div>`).join('')}</div>`).join('') || `<div class="empty">${ic('calendar', 'big')}Rien encore.</div>`}`
}

// ── réglages ─────────────────────────────────────────────────────────────
async function renderSettings() {
  const el = $('screen-settings')
  const c = S.status?.counts || {}
  el.innerHTML = `<h2>Réglages</h2>
    <div class="card small stack">
      <div class="row between"><span>Titres likés</span><b>${c.liked ?? '…'}</b></div>
      <div class="row between"><span>Analysés</span><b>${c.classified_liked ?? '…'}</b></div>
      <div class="row between"><span>Dernière mise à jour</span><span>${S.status?.last_prep ? new Date(S.status.last_prep).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'}</span></div>
      <div id="collect-res"></div>
      <button class="btn block" id="collect-go" onclick="collectRecent()">${ic('headphones')}Récupérer l'activité récente</button>
      <div class="muted">Tes dernières écoutes et tes nouveaux likes, tout de suite (sinon c'est fait automatiquement environ toutes les heures).</div>
      <button class="btn block" onclick="if(confirm('Resynchroniser toute la bibliothèque ? Ça peut prendre quelques minutes.')){maybeStartPrep(true);toast('Resynchronisation lancée')}">${ic('refresh')}Resynchroniser toute la bibliothèque</button>
      <div class="muted">Relit tous tes likes, albums, artistes suivis et tops Spotify, analyse ce qui manque et cherche de nouvelles découvertes. Utile si quelque chose semble ne pas suivre.</div>
    </div>

    <div class="section-title"><h3>${ic('clock')}Historique complet</h3></div>
    <div class="card small stack">
      <div>Demande ton « historique de streaming étendu » à Spotify (Compte → Confidentialité → Télécharger tes données), reçu sous 30 jours. Dépose ici le zip ou ses fichiers JSON : je saurai ce que tu écoutes vraiment depuis des années (et ce que tu passes), pas seulement depuis l'arrivée de Musester.</div>
      <input type="file" id="hist-files" accept=".zip,.json,application/zip,application/json" multiple>
      <div id="hist-job"></div>
      <button class="btn block" id="hist-go" onclick="importHistory()">${ic('plus')}Importer</button>
    </div>

    <div class="section-title"><h3>${ic('shield')}Mes règles</h3></div>
    <div id="rules"><span class="spinner"></span></div>

    <div class="section-title"><h3>${ic('sliders')}Le moteur</h3></div>
    <div id="engine"><span class="spinner"></span></div>

    <h3>Compte</h3>
    <div class="row"><button class="btn grow" onclick="login()">Reconnecter Spotify</button><button class="btn grow danger" onclick="logout()">Déconnexion</button></div>
    <p class="muted small center" style="margin-top:20px">Musester ${VERSION}</p>`
  loadRules(); loadEngine()
}

async function collectRecent() {
  const go = $('collect-go'), box = $('collect-res')
  go.disabled = true
  box.innerHTML = '<div class="row"><span class="spinner"></span>Je regarde ce que tu as écouté…</div>'
  try {
    const r = await api('/api/collect', { method: 'POST' })
    const parts = [`${r.plays} nouvelle${r.plays > 1 ? 's' : ''} écoute${r.plays > 1 ? 's' : ''}`]
    if (r.likes) parts.push(`${r.likes} nouveau${r.likes > 1 ? 'x' : ''} like${r.likes > 1 ? 's' : ''}${r.prep_job ? ' (analyse en cours)' : ''}`)
    if ($('collect-res')) $('collect-res').innerHTML = `<div class="info">${ic('check')} ${parts.join(' · ')}</div>`
    await refreshStatus()
  } catch (e) { if ($('collect-res')) $('collect-res').innerHTML = ''; toast(e.message, true) } finally { if ($('collect-go')) $('collect-go').disabled = false }
}

async function importHistory() {
  const files = [...($('hist-files')?.files || [])]
  if (!files.length) { toast('Choisis le zip ou les fichiers JSON de ton export'); return }
  const fd = new FormData()
  files.forEach(f => fd.append('files', f))
  const box = $('hist-job'), go = $('hist-go')
  go.disabled = true
  box.innerHTML = '<div class="row"><span class="spinner"></span>Envoi…</div>'
  try {
    const res = await fetch(API + '/api/import/history', { method: 'POST', body: fd, cache: 'no-store', headers: { Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY) || ''}` } })
    const data = await res.json().catch(() => ({}))
    if (!res.ok || data.error) throw new Error(data.error || `Erreur ${res.status}`)
    const j = await pollJob(data.data.job_id, (j) => { if ($('hist-job')) $('hist-job').innerHTML = `<div class="row"><span class="spinner"></span>${esc(j.message || '…')}</div>` })
    if (j.status === 'error') throw new Error(j.error || 'Import impossible')
    const r = j.result || {}
    if ($('hist-job')) $('hist-job').innerHTML = `<div class="info">${ic('check')} ${r.read} écoutes lues (du ${dateFr(r.from)} au ${dateFr(r.to)}) : ${r.added} ajoutées, ${r.merged} déjà connues complétées.</div>`
    toast('Historique importé')
  } catch (e) { if ($('hist-job')) $('hist-job').innerHTML = ''; toast(e.message, true) } finally { if ($('hist-go')) $('hist-go').disabled = false }
}

const RULE_KIND = { exclude: 'interdit', only: 'uniquement', prefer: 'plus souvent', limit: 'limite', other: 'vérifiée au cas par cas' }

async function loadRules() {
  let r
  try { r = await api('/api/rules') } catch (e) { $('rules').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  S.rules = r
  drawRules()
}

function drawRules() {
  const r = S.rules
  const box = $('rules')
  if (!box) return
  box.innerHTML = `<div class="card">
    <div class="row between"><div class="grow"><b>Appliquer mes règles</b><div class="small muted">Je les applique en composant, puis l'IA relit chaque playlist et remplace ce qui ne les respecte pas.</div></div>
      ${sw(r.enabled, `setRulesEnabled(${!r.enabled})`, 'Appliquer mes règles')}</div>
    <div class="${r.enabled ? '' : 'dim'}">
    ${r.items.map(i => `<div class="rule">
      <div class="grow"><div class="rt">${esc(i.text)}</div>
        <div class="small muted">${ic('chat')}Compris : ${esc(i.summary || i.text)} <span class="tag">${RULE_KIND[i.kind] || ''}</span></div></div>
      ${sw(i.on !== false, `toggleRule('${i.id}',${i.on === false})`, 'Activer la règle')}
      <button class="btn small ghost" onclick="deleteRule('${i.id}')" aria-label="Supprimer">${ic('trash')}</button></div>`).join('')}
    </div>
    <div class="row" style="margin-top:12px"><input type="text" id="rule-new" placeholder="Ex. « jamais de rap au travail »" onkeydown="if(event.key==='Enter')addRule()"><button class="btn primary" id="rule-add" onclick="addRule()" aria-label="Ajouter">${ic('plus')}</button></div>
    ${!r.items.length ? `<p class="small muted" style="margin-top:8px">Idées : « pas plus de 2 titres du même artiste », « que de l'instrumental pour travailler », « pas de chansons tristes le matin », « plus de Ghost en voiture ».</p>` : ''}
  </div>`
}

async function addRule() {
  const text = $('rule-new').value.trim()
  if (text.length < 4) return
  $('rule-add').innerHTML = '<span class="spinner"></span>'
  try { const it = await api('/api/rules', { method: 'POST', body: { text } }); S.rules.items.push(it); drawRules(); toast('Règle ajoutée') } catch (e) { toast(e.message, true); drawRules() }
}
async function toggleRule(id, on) { try { S.rules = await api(`/api/rules/${id}`, { method: 'PUT', body: { on } }); drawRules() } catch (e) { toast(e.message, true) } }
async function deleteRule(id) { if (!confirm('Supprimer cette règle ?')) return; try { S.rules = await api(`/api/rules/${id}`, { method: 'DELETE' }); drawRules() } catch (e) { toast(e.message, true) } }
async function setRulesEnabled(on) { try { S.rules = await api('/api/rules', { method: 'PUT', body: { enabled: on } }); drawRules() } catch (e) { toast(e.message, true) } }

// Réglages du moteur en langage courant (chaque choix = quelques paramètres)
const getP = (o, path) => path.split('.').reduce((a, k) => a?.[k], o)
function setP(o, path, v) { const ks = path.split('.'); let a = o; ks.slice(0, -1).forEach(k => { a[k] = a[k] && typeof a[k] === 'object' ? a[k] : {}; a = a[k] }); a[ks.at(-1)] = v }
function delP(o, path) { const ks = path.split('.'); const parent = ks.slice(0, -1).reduce((a, k) => a?.[k], o); if (parent) delete parent[ks.at(-1)] }

const ENGINE = [
  { label: 'Durée des playlists', desc: 'Par rapport à la durée habituelle de chaque moment.', opts: ['Courtes', 'Normales', 'Longues'], factor: [0.75, 1, 1.4], durations: true },
  { label: 'Cohérence des genres', desc: 'Strict : un seul style bien net. Souple : des styles voisins se mélangent.', opts: ['Stricte', 'Normale', 'Souple'], paths: ['coherence_floor', 'coherence_relaxed'], vals: [[0.6, 0.5], [0.5, 0.4], [0.4, 0.3]] },
  { label: 'Titres hors des cases', desc: 'Tes titres inclassables ou de genres rares, glissés quand ils collent au moment.', opts: ['Jamais', 'Parfois', 'Souvent'], paths: ['wildcards_per_hour'], vals: [[0], [1], [2]] },
  { label: 'Place de tes likes récents', desc: 'Combien tes derniers coups de cœur pèsent dans le choix.', opts: ['Discrète', 'Normale', 'Forte'], paths: ['weights.wave'], vals: [[0.45], [0.8], [1.25]] },
  { label: 'Retour des titres déjà proposés', desc: 'Un titre entendu hier peut-il revenir vite ?', opts: ['Rarement', 'Normal', 'Volontiers'], paths: ['weights.repetition'], vals: [[1.4], [0.9], [0.45]] },
  { label: "Même artiste dans une playlist", desc: "Nombre maximum de titres d'un même artiste par heure.", opts: ['2', '3', '4'], paths: ['artist.per_hour'], vals: [[2], [3], [4]] },
  { label: 'Selon le moment de la journée', desc: "Un titre que tu passes surtout le soir (ou le week-end) n'est évité qu'à ce moment-là, au lieu d'être mis de côté partout.", opts: ['Non', 'Oui'], paths: ['moment_prefs'], vals: [[0], [1]] },
  { label: "L'écoute audio", desc: "Un extrait de 30 s de chaque titre est analysé : il fait foi pour la voix, l'énergie et la danse quand l'IA connaît mal le titre, et affine la ressemblance sonore. « Non » = IA seule.", opts: ['Non', 'Oui'], paths: ['audio.use'], vals: [[0], [1]] },
  { label: "Variété d'un jour à l'autre", desc: 'Plus de hasard = des playlists plus différentes à chaque fois.', opts: ['Peu', 'Normale', 'Beaucoup'], paths: ['weights.noise'], vals: [[0.1], [0.18], [0.3]] },
]

async function loadEngine() {
  try { S.engine = await api('/api/settings') } catch (e) { $('engine').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  drawEngine()
}

function engineIndex(c, eff, defs) {
  if (c.durations) {
    const ratio = (eff.durations?.drive || 70) / (defs.durations?.drive || 70)
    return c.factor.reduce((b, f, i) => Math.abs(f - ratio) < Math.abs(c.factor[b] - ratio) ? i : b, 0)
  }
  const v = getP(eff, c.paths[0])
  return c.vals.reduce((b, vs, i) => Math.abs(vs[0] - v) < Math.abs(c.vals[b][0] - v) ? i : b, 0)
}

function drawEngine() {
  const { effective: eff, defaults: defs } = S.engine
  $('engine').innerHTML = `<div class="card">${ENGINE.map((c, ci) => {
    const cur = engineIndex(c, eff, defs)
    return `<div class="setting"><div class="k">${c.label}</div><div class="small muted">${c.desc}</div>
      <div class="seg">${c.opts.map((o, i) => `<button class="${i === cur ? 'on' : ''}" onclick="setEngine(${ci},${i})">${o}</button>`).join('')}</div></div>`
  }).join('')}
    <button class="linkish" style="margin-top:12px" onclick="resetEngine()">Tout remettre par défaut</button></div>`
}

async function setEngine(ci, i) {
  const c = ENGINE[ci]
  const over = JSON.parse(JSON.stringify(S.engine.overrides || {}))
  const defs = S.engine.defaults
  if (c.durations) {
    if (c.factor[i] === 1) delete over.durations
    else over.durations = Object.fromEntries(Object.entries(defs.durations).map(([k, v]) => [k, Math.max(defs.min_minutes, Math.round(v * c.factor[i] / 5) * 5)]))
  } else {
    c.paths.forEach((p, j) => {
      if (c.vals[i][j] === getP(defs, p)) delP(over, p); else setP(over, p, c.vals[i][j])
    })
  }
  try { S.engine = await api('/api/settings', { method: 'PUT', body: { engine: over } }); drawEngine(); toast('Enregistré') } catch (e) { toast(e.message, true) }
}

async function resetEngine() {
  if (!confirm('Remettre tous les réglages du moteur par défaut ?')) return
  try { S.engine = await api('/api/settings', { method: 'PUT', body: { engine: {} } }); drawEngine(); toast('Réglages par défaut') } catch (e) { toast(e.message, true) }
}

async function logout() {
  if (!confirm('Se déconnecter ?')) return
  try { await api('/auth/logout') } catch {}
  localStorage.removeItem(TOKEN_KEY); showLogin()
}

document.addEventListener('visibilitychange', async () => {
  S.radioHidden = document.visibilityState === 'visible' ? null : Date.now()
  if (document.visibilityState === 'visible' && S.radio?.on) radioTick()
  if (document.visibilityState === 'visible' && localStorage.getItem(TOKEN_KEY) && !$('app').classList.contains('hidden')) {
    try { await refreshStatus(); if (S.screen === 'today' && !S.genJob && !S.inQuestions) renderToday() } catch {}
  }
})

boot()
