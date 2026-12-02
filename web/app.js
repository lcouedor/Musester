// Musester 5 — front mobile-first, vanilla JS.
const API = ['localhost', '127.0.0.1'].includes(location.hostname) ? '' : 'https://musester.onrender.com'
const TOKEN_KEY = 'musester_token'
const CAT_FR = { familiar: 'Valeur sûre', wave: 'Like récent', rediscovery: 'Redécouverte', deep_cut: 'Artiste connu, titre nouveau', new_artist: 'Nouvel artiste' }
const CAT_ORDER = ['familiar', 'wave', 'rediscovery', 'deep_cut', 'new_artist']
const VERSION = '5.1.0'
// Du plus négatif (en haut) au plus positif (en bas)
const STATUS_ORDER = ['avoid', 'normal', 'deepen', 'favorite', 'must']
const STATUS_WORD = { avoid: 'Pas pour moi', normal: 'Normal', deepen: 'À explorer', favorite: "J'adore", must: 'Indispensable' }
const STATUS_EMOJI = { avoid: '🚫', normal: '·', deepen: '🔍', favorite: '❤️', must: '⭐' }
const STATUS_FR = Object.fromEntries(STATUS_ORDER.map(k => [k, k === 'normal' ? 'Normal' : `${STATUS_EMOJI[k]} ${STATUS_WORD[k]}`]))
const CTX_FR = { focus: 'Travail', drive: 'Route / trajets', workout: 'Sport', chill: 'Détente', social: 'Fond sonore', party: 'Fête', commute: 'Route / trajets', morning: 'Matin' }

const S = { status: null, questions: null, answers: {}, qIndex: 0, prepJob: null, genJob: null, vocab: null, libTab: 'track', screen: 'today' }

// ── utils ────────────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id)
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
const mins = (ms) => Math.round((ms || 0) / 60000)
const sleep = (ms) => new Promise(r => setTimeout(r, ms))

;(function captureToken() {
  const m = location.hash.match(/token=([^&]+)/)
  if (m) { localStorage.setItem(TOKEN_KEY, decodeURIComponent(m[1])); history.replaceState({}, '', location.pathname) }
})()

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY) || ''}` }
  const res = await fetch(API + path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined })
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
function openSheet(html) { $('sheet-body').innerHTML = html; $('sheet').classList.remove('hidden'); $('sheet-backdrop').classList.remove('hidden'); $('sheet').scrollTop = 0; lockScroll() }
function closeSheet() { $('sheet').classList.add('hidden'); $('sheet-backdrop').classList.add('hidden'); unlockScroll(); S.track = null }

// ── boot ─────────────────────────────────────────────────────────────────
function showLogin() { $('view-loading').classList.add('hidden'); $('app').classList.add('hidden'); $('view-login').classList.remove('hidden') }
function login() { location.href = `${API}/auth/login` }

async function boot() {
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
    if (S.screen === 'today' && !S.genJob) renderToday()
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
    S.answers = { contexts: [...(d.contexts || [])], vibe: d.vibe || 'auto', discovery: d.discovery || 'balanced', universes: [...(d.universes || [])], free_text: '' }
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
    <div class="card accent stack"><b>Une reconnexion Spotify est nécessaire</b><div class="small">Musester 5 a besoin de nouvelles autorisations (écoutes récentes, tops, artistes suivis) pour apprendre de ce que tu écoutes vraiment.</div><button class="btn primary block" onclick="login()">Reconnecter Spotify</button></div>` : ''
  const gen = st.generation
  const q = S.questions
  const greet = q?.greeting || 'Salut !'
  const dateStr = new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })
  if (gen && gen.summary) {
    el.innerHTML = `${scopeBanner}<div class="hero"><h2>${esc(greet)}</h2><div class="date">${dateStr}</div><div class="small" style="margin-top:6px;color:#cfe3d5">Tes playlists du jour sont prêtes 🎶</div></div><div id="today-playlists"></div>`
    renderTodayPlaylists()
    return
  }
  const d = q?.defaults || {}
  const autoCtx = (d.contexts || []).map(c => CTX_FR[c] || c).join(' · ')
  el.innerHTML = `${scopeBanner}
    <div class="hero"><h2>${esc(greet)}</h2><div class="date">${dateStr}</div></div>
    <div class="big-choice">
      <button class="primary" onclick="startQuestions()"><span class="t">Quelques questions</span><span class="s">${q ? q.questions.length + 1 : '…'} petites questions, ~30 s</span></button>
      <button onclick="generate('auto')"><span class="t">Fais-moi confiance</span><span class="s">${autoCtx ? esc(autoCtx) : 'D\'après tes habitudes'}</span></button>
    </div>
    ${!isLibraryReady() ? `<p class="warn">Analyse encore en cours : ${st.counts.classified_liked}/${st.counts.liked} likes classés.</p>` : ''}
    <p class="muted small" style="margin-top:18px">${st.counts.liked} titres likés · ${st.counts.pool} découvertes en réserve</p>`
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
      <div class="foot"><button class="btn" onclick="S.qIndex--;renderQuestion()">←</button>
      <button class="btn primary grow" onclick="S.answers.free_text=$('free').value;S.inQuestions=false;generate('guided')">Générer mes playlists</button></div></div>`
    return
  }
  const q = qs[S.qIndex]
  const cur = S.answers[q.dimension]
  const isOn = (v) => q.multi ? (cur || []).includes(v) : cur === v
  el.innerHTML = `<div class="qcard"><div class="dots">${dots}</div>
    <div class="q">${esc(q.text)}</div>
    <div class="chips">${q.options.map(o => `<button class="chip ${isOn(o.value) ? 'on' : ''}" onclick="pick('${q.dimension}','${o.value}',${q.multi})">${esc(o.label)}</button>`).join('')}</div>
    ${q.dimension === 'contexts' ? '<p class="muted small" style="margin-top:12px">Une playlist par moment (4 max) — les moments proches sont regroupés.</p>' : ''}
    ${q.dimension === 'universes' ? '<p class="muted small" style="margin-top:12px">Aucun = laisse faire. Simple préférence : le contexte passe avant.</p>' : ''}
    <div class="foot">
      ${S.qIndex > 0 ? `<button class="btn" onclick="S.qIndex--;renderQuestion()">←</button>` : `<button class="btn" onclick="S.inQuestions=false;renderToday()">✕</button>`}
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

function nextQ() {
  const q = S.questions.questions[S.qIndex]
  if (q.dimension === 'contexts' && !(S.answers.contexts || []).length) { toast('Choisis au moins un contexte'); return }
  S.qIndex++; renderQuestion()
}

// ── génération ───────────────────────────────────────────────────────────
async function generate(mode, context = null) {
  try {
    const body = { day: today(), mode, context }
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
    <div class="card"><div class="row"><span class="spinner"></span><span class="grow">${esc(S.genJob?.message || '…')}</span></div></div>`
}

function mixBar(mix) {
  const tot = Object.values(mix || {}).reduce((a, b) => a + b, 0) || 1
  return `<div class="mixbar">${CAT_ORDER.filter(c => mix?.[c]).map(c => `<span style="width:${100 * mix[c] / tot}%;background:var(--c-${c})"></span>`).join('')}</div>
    <div class="legend">${CAT_ORDER.filter(c => mix?.[c]).map(c => `<span><i style="background:var(--c-${c})"></i>${CAT_FR[c]} ${mix[c]}</span>`).join('')}</div>`
}

function mosaic(covers, big = false) {
  const c = (covers || []).filter(Boolean)
  if (!c.length) return `<div class="mosaic${big ? ' big' : ''}"></div>`
  if (c.length < 4) return `<div class="mosaic one${big ? ' big' : ''}"><img src="${esc(c[0])}" alt="" loading="lazy"></div>`
  return `<div class="mosaic${big ? ' big' : ''}">${c.slice(0, 4).map(u => `<img src="${esc(u)}" alt="" loading="lazy">`).join('')}</div>`
}

const cover = (url, round = false) => url ? `<img class="cover${round ? ' round' : ''}" src="${esc(url)}" alt="" loading="lazy">` : `<div class="cover${round ? ' round' : ''}"></div>`

async function renderTodayPlaylists() {
  const box = $('today-playlists')
  const gen = S.status.generation
  const sum = gen.summary || {}
  let pls = []
  try { pls = await api(`/api/playlists?day=${today()}`) } catch (e) { toast(e.message, true) }
  const extra = []
  if (sum.free_summary) extra.push(`<div class="small">💬 J'ai compris : « ${esc(sum.free_summary)} »</div>`)
  ;(sum.unplaced_musts || []).forEach(m => extra.push(`<div class="small muted">⭐ ${esc(m.label)} n'allait avec aucune playlist du jour — il reviendra dans un contexte qui lui correspond.</div>`))
  ;(sum.errors || []).forEach(e => extra.push(`<div class="err">${esc(e)}</div>`))
  box.innerHTML = pls.map(p => `
    <div class="card pl">
      <div class="head" onclick="showPlaylist('${p.spotify_id}')">
        ${mosaic(p.covers)}
        <div class="grow"><div class="name">${esc(p.name.split(' — ')[0])}</div>
          <div class="meta">${mins(p.duration_ms)} min · ${p.count} titres${p.theme_label ? ' · ' + esc(p.theme_label) : ''}</div></div>
      </div>
      ${mixBar(p.mix)}
      ${(p.warnings || []).map(w => `<div class="warn">${esc(w)}</div>`).join('')}
      ${(p.musts || []).length ? `<div class="small muted" style="margin-top:6px">⭐ ${p.musts.map(m => esc(m.label)).join(', ')}</div>` : ''}
      <div class="actions">
        <a class="btn small spotify" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">▶ Écouter</a>
        <button class="btn small" onclick="showPlaylist('${p.spotify_id}')">Voir les titres</button>
        <button class="btn small ghost" onclick="regen('${p.context}')" aria-label="Régénérer">↻</button>
      </div>
    </div>`).join('') + (extra.length ? `<div class="card stack">${extra.join('')}</div>` : '') + `
    <div class="row" style="margin-top:6px">
      <button class="btn small grow" onclick="startQuestions()">Changer mes réponses</button>
      <button class="btn small grow" onclick="regenAll()">↻ Tout refaire</button>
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
    openSheet(`<div class="sheet-head">${mosaic(p.covers, true)}
        <div class="grow"><h3>${esc(p.name.split(' — ')[0])}</h3>
        <div class="small muted">${mins(p.duration_ms)} min · ${p.count} titres${p.theme_label ? ' · ' + esc(p.theme_label) : ''}</div></div></div>
      ${mixBar(p.mix)}
      <a class="btn block spotify" style="margin:12px 0 6px" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">▶ Écouter sur Spotify</a>
      <div>${p.tracks.map(trackRow).join('')}</div>`)
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

function trackRow(t) {
  const why = t.why || []
  return `<div class="track" onclick="showTrack('${t.id}')">
    ${cover(t.cover)}
    <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}</div>
    ${why.length ? `<div class="reasons">${why.map(w => `<span class="reason">${esc(w)}</span>`).join('')}</div>` : ''}</div>
    <span class="chev">›</span>
  </div>`
}

// ── fiche morceau ────────────────────────────────────────────────────────
async function getVocab() { if (!S.vocab) S.vocab = await api('/api/vocab'); return S.vocab }

// Caractéristiques en mots simples (valeurs internes → libellés humains)
const TRAITS = [
  { k: 'energy', label: 'Énergie', vals: [1, 2, 3, 4, 5], words: ['Très calme', 'Calme', 'Modérée', 'Énergique', 'À fond'], scale: true },
  { k: 'valence', label: 'Humeur', vals: [1, 2, 3, 4, 5], words: ['Sombre', 'Mélancolique', 'Neutre', 'Positive', 'Joyeuse'], scale: true },
  { k: 'heaviness', label: 'Son', vals: [1, 2, 3, 4, 5], words: ['Doux', 'Léger', 'Musclé', 'Puissant', 'Saturé'], scale: true },
  { k: 'danceability', label: 'Ça danse ?', vals: [1, 2, 3, 4, 5], words: ['Pas du tout', 'Un peu', 'Moyennement', 'Oui', 'Carrément'], scale: true },
  { k: 'tempo', label: 'Rythme', vals: ['slow', 'mid', 'fast'], words: ['Lent', 'Modéré', 'Rapide'] },
  { k: 'vocals', label: 'Voix', vals: ['instrumental', 'sparse', 'vocal'], words: ['Instrumental', 'Quelques voix', 'Chanté'] },
  { k: 'lyrics_focus', label: 'Paroles', vals: [0, 1, 2], words: ['Accessoires', 'Comptent un peu', 'Au premier plan'] },
  { k: 'texture', label: 'Couleur sonore', vals: ['acoustic', 'electric', 'electronic', 'orchestral', 'mixed'], words: ['Acoustique', 'Guitares électriques', 'Électronique', 'Orchestral', 'Mélangé'] },
]
const MOODS_FR = { epic: 'épique', melancholic: 'mélancolique', euphoric: 'euphorique', nostalgic: 'nostalgique', aggressive: 'rageur', peaceful: 'apaisant', romantic: 'romantique', dreamy: 'rêveur', dark: 'sombre', uplifting: 'porteur', playful: 'joueur', tense: 'tendu', groovy: 'groovy', triumphant: 'triomphant', introspective: 'introspectif', festive: 'festif', warm: 'chaleureux', mysterious: 'mystérieux' }
const SCOPE_FR = { track: 'Ce titre', album: "L'album", artist: "L'artiste" }

function dateFr(iso, opts = { day: 'numeric', month: 'long', year: 'numeric' }) {
  if (!iso) return ''
  return new Date(iso.length === 10 ? iso + 'T12:00' : iso).toLocaleDateString('fr-FR', opts)
}

function historyLine(t) {
  const n = t.plays.length
  const parts = []
  if (n) {
    const d = Math.round((Date.now() - new Date(t.plays[0]).getTime()) / 86400000)
    parts.push(`Écouté ${n === 1 ? 'une fois' : n + ' fois'} ces derniers temps, la dernière fois ${d <= 0 ? "aujourd'hui" : d === 1 ? 'hier' : `il y a ${d} jours`}.`)
  } else parts.push('Aucune écoute récente remontée par Spotify.')
  const p = t.proposals.length
  parts.push(p ? `Proposé ${p === 1 ? 'une fois' : p + ' fois'} par Musester, la dernière dans « ${esc((t.proposals[0].name || '').split(' — ')[0] || t.proposals[0].day)} ».` : 'Jamais encore proposé par Musester.')
  return parts.join(' ')
}

async function showTrack(id, keepScroll = false) {
  const prevScroll = $('sheet').scrollTop
  if (!keepScroll) openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>')
  try {
    const [t, v] = await Promise.all([api(`/api/track/${id}`), getVocab()])
    S.track = t
    const f = t.features || {}
    const st = t.statuses || {}
    const origin = t.liked ? `❤️ Dans tes likes depuis le ${dateFr(t.added_at)}` : t.discovery ? `✨ Découverte${t.discovery.reason ? ' — ' + esc(t.discovery.reason) : ''}` : 'Hors de ta bibliothèque'
    const scopes = [['track', id, t.name], ['album', t.album_id, t.album], ['artist', t.artist_ids?.[0], t.artists?.[0]]]
    const prioRows = scopes.filter(([, iid]) => iid).map(([sc, iid, lbl]) => `
      <div class="list-item" onclick="pickStatus('${sc}','${iid}',${jsAttr(lbl)},'${id}')">
        <div class="grow"><div class="type">${SCOPE_FR[sc]}</div><div class="lbl">${esc(lbl || '')}</div></div>
        <span class="status-pill ${st[sc] || 'normal'}">${STATUS_FR[st[sc] || 'normal']}</span><span class="chev">›</span></div>`).join('')
    const ctxChips = (t.contexts || []).map(c => `<button class="chip ${c.on ? 'on' : 'off'}" onclick="toggleCtx('${id}','${c.id}',${!c.on})">${c.on ? '✓ ' : ''}${esc(CTX_FR[c.id] || c.label)}</button>`).join('')
    const anyHumanCtx = (t.contexts || []).some(c => c.human)
    const fam = f.family
    const traitRows = TRAITS.filter(tr => f[tr.k] && f[tr.k].value !== null && f[tr.k].value !== undefined).map(tr => {
      const m = f[tr.k]
      const i = tr.vals.findIndex(x => String(x) === String(m.value))
      const mine = m.source !== 'ai'
      return `<div class="trait" id="trait-${tr.k}">
        <div class="top" onclick="toggleTrait('${tr.k}')"><span class="k">${tr.label}</span>
          <span class="v">${esc(tr.words[i] ?? m.value)}${mine ? '<span class="mine">modifié par toi</span>' : ''} <span class="chev">›</span></span></div>
        ${tr.scale ? `<div class="scale">${tr.vals.map((_, j) => `<i class="${j <= i ? 'on' : ''}"></i>`).join('')}</div>` : ''}
        <div class="choices hidden">${tr.vals.map((x, j) => `<button class="chip ${j === i ? 'on' : ''}" onclick="setFeature('${id}','${tr.k}',${JSON.stringify(x).replace(/"/g, '&quot;')})">${tr.words[j]}</button>`).join('')}
          ${mine ? `<button class="linkish" onclick="resetFeature('${id}','${tr.k}')">revenir à l'avis de l'IA</button>` : ''}</div>
      </div>`
    }).join('')
    const famRow = fam ? `<div class="trait" id="trait-family">
        <div class="top" onclick="toggleTrait('family')"><span class="k">Genre</span>
        <span class="v">${esc(v.family_fr[fam.value] || fam.value)}${f.subgenre?.value && f.subgenre.value.toLowerCase() !== fam.value && f.subgenre.value.toLowerCase() !== (v.family_fr[fam.value] || '').toLowerCase() ? ` <span class="muted small">(${esc(f.subgenre.value)})</span>` : ''}${fam.source !== 'ai' ? '<span class="mine">modifié par toi</span>' : ''} <span class="chev">›</span></span></div>
        <div class="choices hidden">${v.families.map(x => `<button class="chip ${x === fam.value ? 'on' : ''}" onclick="setFeature('${id}','family','${x}')">${esc(v.family_fr[x] || x)}</button>`).join('')}
        ${fam.source !== 'ai' ? `<button class="linkish" onclick="resetFeature('${id}','family')">revenir à l'avis de l'IA</button>` : ''}</div></div>` : ''
    const moods = (f.moods?.value || []).map(m => MOODS_FR[m] || m)
    openSheet(`
      <div class="sheet-head">${t.cover ? `<img class="cover" src="${esc(t.cover)}" alt="">` : '<div class="cover"></div>'}
        <div class="grow"><h3>${esc(t.name)}</h3><div class="muted small">${esc(t.artists.join(', '))}</div><div class="muted small">${esc(t.album || '')}</div></div></div>
      <div class="lead">${origin}</div>
      ${(t.why || []).length ? `<div class="reasons">${t.why.map(w => `<span class="reason">${esc(w)}</span>`).join('')}</div>` : ''}
      ${t.blocked ? `<div class="warn">Ce titre n'est jamais proposé : tu l'as marqué « Pas pour moi ».</div>` : ''}
      <a class="btn block spotify" style="margin-top:14px" href="https://open.spotify.com/track/${id}" target="_blank" rel="noopener">▶ Écouter sur Spotify</a>

      <h3>Ton avis</h3>
      <div class="card prio-rows" style="margin:0;padding:4px 14px">${prioRows}</div>

      <h3>Convient pour</h3>
      ${ctxChips ? `<div class="chips">${ctxChips}</div>
      <div class="info">Les situations où ce titre a sa place. Touche pour corriger. Les playlists du jour restent composées à la volée selon tes réponses : ceci dit juste si ce titre <i>peut</i> y entrer.${anyHumanCtx ? ' Tes corrections sont prises en compte en priorité.' : ''}</div>` : '<p class="muted small">Pas encore analysé.</p>'}

      <h3>Son profil</h3>
      ${famRow || traitRows ? `<div class="card" style="margin:0;padding:4px 14px">${famRow}${traitRows}</div>
        ${moods.length ? `<div class="small muted" style="margin-top:8px">Ambiance : ${esc(moods.join(', '))}</div>` : ''}
        <div class="info">Estimé par l'IA. Si quelque chose sonne faux, touche la ligne pour corriger : ton avis prime toujours.</div>` : '<p class="muted small">Pas encore analysé.</p>'}

      <h3>Historique</h3>
      <p class="small muted">${historyLine(t)}</p>`)
    if (keepScroll) $('sheet').scrollTop = prevScroll
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

function jsAttr(s) { return esc(JSON.stringify(String(s ?? ''))) }

function toggleTrait(k) {
  const el = document.querySelector(`#trait-${k} .choices`)
  if (el) el.classList.toggle('hidden')
}

async function toggleCtx(id, ctx, on) {
  try { await api(`/api/track/${id}/feature`, { method: 'PUT', body: { feature: 'ctx:' + ctx, value: on ? 3 : 0 } }); showTrack(id, true) } catch (e) { toast(e.message, true) }
}

async function setFeature(id, feature, value) {
  try { await api(`/api/track/${id}/feature`, { method: 'PUT', body: { feature, value } }); toast('Corrigé 👍'); showTrack(id, true) } catch (e) { toast(e.message, true) }
}
async function resetFeature(id, feature) {
  try { await api(`/api/track/${id}/feature`, { method: 'DELETE', body: { feature } }); showTrack(id, true) } catch (e) { toast(e.message, true) }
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
  const cur = fromTrack ? S.track.statuses?.[scope]
    : (S.prios || []).find(p => p.scope === scope && p.item_id === itemId)?.status
  S.returnTo = back
  openSheet(`<div class="type">${SCOPE_FR[scope]}</div><h3 style="margin:2px 0 0">${esc(label)}</h3>
    <div class="levels">${STATUS_ORDER.map(k => `<button class="level ${k === (cur || 'normal') ? 'on' : ''}" onclick="setStatus('${scope}','${itemId}','${k}',${jsAttr(label)})">
      <span class="e">${STATUS_EMOJI[k]}</span><span class="grow"><div class="t">${STATUS_WORD[k]}</div><div class="d">${LEVEL_DESC[k]}</div></span></button>`).join('')}</div>
    ${scope !== 'track' ? `<p class="muted small" style="margin-top:12px">S'applique à tous ses titres, sauf ceux que tu as réglés un par un.</p>` : ''}`)
}

async function setStatus(scope, itemId, status, label) {
  const back = S.returnTo
  const done = async () => {
    toast(`${label} : ${STATUS_WORD[status]}`)
    if (back) showTrack(back); else closeSheet()
    if (S.screen === 'library') loadPriorities()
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
function renderLibrary() {
  const el = $('screen-library')
  el.innerHTML = `<h2>Mes goûts</h2>
    <input type="search" id="lib-q" placeholder="Chercher un titre, un artiste, un album…" oninput="debouncedSearch()" />
    <div id="lib-search" class="hidden">
      <div class="tabs">${[['track', 'Titres'], ['artist', 'Artistes'], ['album', 'Albums']].map(([k, l]) => `<button class="${S.libTab === k ? 'on' : ''}" onclick="S.libTab='${k}';renderTabs();doSearch()">${l}</button>`).join('')}</div>
      <div id="lib-results"></div>
    </div>
    <div id="lib-prios"><div class="row" style="margin-top:16px"><span class="spinner"></span></div></div>
    <div class="section-title"><h3>✨ En réserve pour te faire découvrir</h3></div><div id="lib-disc"></div>`
  loadPriorities(); loadDiscovery()
}

function renderTabs() {
  document.querySelectorAll('#lib-search .tabs button').forEach((b, i) => b.classList.toggle('on', ['track', 'artist', 'album'][i] === S.libTab))
}

let _st
function debouncedSearch() { clearTimeout(_st); _st = setTimeout(doSearch, 300) }
async function doSearch() {
  const q = $('lib-q').value.trim()
  const wrap = $('lib-search')
  const box = $('lib-results')
  if (q.length < 2) { wrap.classList.add('hidden'); box.innerHTML = ''; return }
  wrap.classList.remove('hidden')
  const res = await api(`/api/search?kind=${S.libTab}&q=${encodeURIComponent(q)}`)
  if (!res.length) { box.innerHTML = '<div class="empty">Rien trouvé.</div>'; return }
  box.innerHTML = `<div class="card" style="padding:4px 14px">${res.map(r => {
    const pill = r.status !== 'normal' ? `<span class="status-pill ${r.status}">${STATUS_FR[r.status]}</span>` : ''
    if (S.libTab === 'track') return `<div class="track" onclick="showTrack('${r.id}')">${cover(r.cover)}<div class="grow"><div class="tt">${esc(r.name)}</div><div class="ta">${esc(r.artists.join(', '))}${r.liked ? '' : ' · découverte'}</div></div>${pill}<span class="chev">›</span></div>`
    const sub = S.libTab === 'artist' ? (r.genres || []).slice(0, 2).join(', ') : (r.artists || []).slice(0, 2).join(', ')
    return `<div class="track" onclick="pickStatus('${S.libTab}','${r.id}',${jsAttr(r.name)})">${cover(r.image || r.cover, S.libTab === 'artist')}<div class="grow"><div class="tt">${esc(r.name)}</div><div class="ta">${esc(sub)}</div></div>${pill}<span class="chev">›</span></div>`
  }).join('')}</div>`
}

const LEVEL_SECTIONS = [['must', 'Indispensables'], ['favorite', "J'adore"], ['deepen', 'À explorer'], ['avoid', 'Pas pour moi']]
const TYPE_FR = { track: 'Titre', album: 'Album', artist: 'Artiste' }

async function loadPriorities() {
  const box = $('lib-prios')
  if (!box) return
  try { S.prios = await api('/api/priorities') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const rows = S.prios
  if (!rows.length) {
    box.innerHTML = `<div class="card empty"><span class="e">🎧</span>Rien de marqué pour l'instant.<br>Cherche un artiste ou un titre au-dessus pour dire ce que tu adores… ou ce que tu ne veux plus entendre.</div>`
    return
  }
  box.innerHTML = LEVEL_SECTIONS.map(([lvl, title]) => {
    const items = rows.filter(r => r.status === lvl)
    if (!items.length) return ''
    return `<div class="section-title"><h3>${STATUS_EMOJI[lvl]} ${title}</h3><span class="n">${items.length}</span></div>
      <div class="card" style="padding:4px 14px;margin:0">${items.map(r => `
        <div class="track" onclick="${r.scope === 'track' ? `showTrack('${r.item_id}')` : `pickStatus('${r.scope}','${r.item_id}',${jsAttr(r.name)})`}">
          ${cover(r.cover, r.scope === 'artist')}
          <div class="grow"><div class="tt">${esc(r.name)}</div><div class="ta"><span class="type">${TYPE_FR[r.scope]}</span>${r.sub ? ' · ' + esc(r.sub) : ''}</div></div>
          <span class="chev">›</span></div>`).join('')}</div>`
  }).join('')
}

async function loadDiscovery() {
  const box = $('lib-disc')
  let d
  try { d = await api('/api/discovery') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const items = d.items.filter(i => i.status === 'active')
  const adopted = d.counts.filter(c => c.status === 'adopted').reduce((a, c) => a + c.n, 0)
  if (!items.length) { box.innerHTML = `<div class="card empty"><span class="e">🌱</span>La réserve se remplit une fois ta bibliothèque analysée.</div>`; return }
  box.innerHTML = `<p class="small muted" style="margin:-2px 0 8px">${items.length} titres prêts à glisser dans tes playlists${adopted ? ` · ${adopted} déjà adoptés ❤️` : ''}. Le ✕ retire un titre.</p>
    <div class="card" style="padding:4px 14px;margin:0">${items.slice(0, 30).map(i => `
      <div class="track disc-row"><div onclick="showTrack('${i.track_id}')">${cover(i.cover)}</div>
        <div class="grow" onclick="showTrack('${i.track_id}')"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}</div>
        ${i.reason ? `<div class="reasons"><span class="reason">${esc(i.reason)}</span></div>` : ''}</div>
        <button class="btn small ghost" onclick="event.stopPropagation();rejectDisc('${i.track_id}',this)" aria-label="Retirer">✕</button></div>`).join('')}</div>`
}

async function rejectDisc(id, btn) {
  try { await api(`/api/discovery/${id}`, { method: 'DELETE' }); btn.closest('.track').remove(); toast('Retiré de la réserve') } catch (e) { toast(e.message, true) }
}

// ── historique ───────────────────────────────────────────────────────────
const STATUS_PL = { active: '', expired: 'supprimée', replaced: 'remplacée', gone: 'supprimée dans Spotify' }

async function renderHistory() {
  const el = $('screen-history')
  el.innerHTML = '<h2>Historique</h2><div class="row"><span class="spinner"></span></div>'
  let h, pls
  try { [h, pls] = await Promise.all([api('/api/history'), api('/api/playlists')]) } catch (e) { el.innerHTML = `<h2>Historique</h2><p class="err">${esc(e.message)}</p>`; return }
  const heard = h.proposals?.proposed ? Math.round(100 * (h.proposals.heard || 0) / h.proposals.proposed) : 0
  const byDay = {}
  pls.forEach(p => { (byDay[p.day] = byDay[p.day] || []).push(p) })
  el.innerHTML = `<h2>Historique</h2>
    <div class="card small stack"><div class="row between"><span>Titres proposés</span><b>${h.proposals?.proposed || 0}</b></div>
      <div class="row between"><span>…que tu as écoutés ensuite</span><b>${heard} %</b></div>
      <div class="row between"><span>Découvertes que tu as likées</span><b>${h.adopted}</b></div></div>
    ${Object.entries(byDay).map(([day, ps]) => `<h3 style="text-transform:capitalize">${dateFr(day, { weekday: 'long', day: 'numeric', month: 'long' })}</h3>
      <div class="card" style="padding:4px 14px">${ps.map(p => `<div class="track" ${p.status === 'active' ? `onclick="window.open('https://open.spotify.com/playlist/${p.spotify_id}','_blank')"` : ''}>
        ${mosaic(p.covers)}
        <div class="grow"><div class="tt">${esc(p.name.split(' — ')[0])}</div>
        <div class="ta">${mins(p.duration_ms)} min · ${p.count} titres${STATUS_PL[p.status] ? ' · ' + STATUS_PL[p.status] : ''}</div></div>
        ${p.status === 'active' ? '<span class="chev">▶</span>' : ''}</div>`).join('')}</div>`).join('') || '<div class="empty"><span class="e">🗓️</span>Rien encore.</div>'}`
}

// ── réglages ─────────────────────────────────────────────────────────────
async function renderSettings() {
  const el = $('screen-settings')
  const c = S.status?.counts || {}
  el.innerHTML = `<h2>Réglages</h2>
    <div class="card small stack">
      <div class="row between"><span>Titres likés</span><b>${c.liked ?? '…'}</b></div>
      <div class="row between"><span>Analysés</span><b>${c.classified_liked ?? '…'}</b></div>
      <div class="row between"><span>Découvertes en réserve</span><b>${c.pool ?? '…'}</b></div>
      <div class="row between"><span>Dernière mise à jour</span><span>${S.status?.last_prep ? new Date(S.status.last_prep).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'}</span></div>
      <button class="btn block" onclick="maybeStartPrep(true);toast('Mise à jour lancée')">Tout remettre à jour</button>
    </div>
    <h3>Compte</h3>
    <div class="row"><button class="btn grow" onclick="login()">Reconnecter Spotify</button><button class="btn grow danger" onclick="logout()">Déconnexion</button></div>
    <details class="card" style="margin-top:22px" id="adv"><summary><b>Avancé</b> <span class="muted small">— réglages fins du moteur</span></summary><div id="adv-body" style="margin-top:10px"><span class="spinner"></span></div></details>
    <p class="muted small center" style="margin-top:20px">Musester ${VERSION}</p>`
  $('adv').addEventListener('toggle', loadAdvanced, { once: true })
}

async function loadAdvanced() {
  const s = await api('/api/settings')
  $('adv-body').innerHTML = `<p class="muted small">Surcharges des paramètres (JSON). Vide = valeurs par défaut.</p>
    <textarea id="engine-json" class="mono" style="min-height:140px">${esc(JSON.stringify(s.overrides, null, 2))}</textarea>
    <div class="row" style="margin-top:8px"><button class="btn primary grow" onclick="saveEngine()">Enregistrer</button><button class="btn" onclick="$('engine-json').value='{}';saveEngine()">Réinitialiser</button></div>
    <details style="margin-top:10px"><summary class="small muted">Valeurs effectives</summary><pre class="mono small" style="white-space:pre-wrap;margin-top:8px">${esc(JSON.stringify(s.effective, null, 2))}</pre></details>`
}

async function saveEngine() {
  let v
  try { v = JSON.parse($('engine-json').value || '{}') } catch { toast('JSON invalide', true); return }
  try { await api('/api/settings', { method: 'PUT', body: { engine: v } }); toast('Enregistré'); loadAdvanced() } catch (e) { toast(e.message, true) }
}

async function logout() {
  if (!confirm('Se déconnecter ?')) return
  try { await api('/auth/logout') } catch {}
  localStorage.removeItem(TOKEN_KEY); showLogin()
}

document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'visible' && localStorage.getItem(TOKEN_KEY) && !$('app').classList.contains('hidden')) {
    try { await refreshStatus(); if (S.screen === 'today' && !S.genJob && !S.inQuestions) renderToday() } catch {}
  }
})

boot()
