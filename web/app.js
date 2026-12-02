// Musester 5 — front mobile-first, vanilla JS.
const API = ['localhost', '127.0.0.1'].includes(location.hostname) ? '' : 'https://musester.onrender.com'
const TOKEN_KEY = 'musester_token'
const CAT_FR = { familiar: 'Valeur sûre', wave: 'Like récent', rediscovery: 'Redécouverte', deep_cut: 'Artiste connu, titre nouveau', new_artist: 'Nouvel artiste' }
const CAT_ORDER = ['familiar', 'wave', 'rediscovery', 'deep_cut', 'new_artist']
const STATUS_FR = { normal: 'Normal', deepen: 'À approfondir', favorite: 'Favori', must: 'Incontournable', avoid: 'À éviter' }
const CTX_FR = { focus: 'Travail', drive: 'Voiture', workout: 'Sport', chill: 'Détente', social: 'Invités', party: 'Fête', commute: 'Trajet', morning: 'Matin' }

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

function openSheet(html) { $('sheet-body').innerHTML = html; $('sheet').classList.remove('hidden'); $('sheet-backdrop').classList.remove('hidden'); $('sheet').scrollTop = 0 }
function closeSheet() { $('sheet').classList.add('hidden'); $('sheet-backdrop').classList.add('hidden') }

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
  if (gen && gen.summary) {
    el.innerHTML = `${scopeBanner}<h2>${esc(greet)}</h2><p class="muted small">${new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })}</p><div id="today-playlists"></div>`
    renderTodayPlaylists()
    return
  }
  const d = q?.defaults || {}
  const autoCtx = (d.contexts || []).map(c => CTX_FR[c] || c).join(' · ')
  el.innerHTML = `${scopeBanner}
    <h2>${esc(greet)}</h2>
    <p class="muted small">${new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })}</p>
    <div class="big-choice">
      <button class="primary" onclick="startQuestions()"><span class="t">Quelques questions</span><span class="s">${q ? q.questions.length + 1 : '…'} questions, ~30 s, tout est prérempli</span></button>
      <button onclick="generate('auto')"><span class="t">Mode auto</span><span class="s">${autoCtx ? esc(autoCtx) : 'D\'après tes habitudes'}</span></button>
    </div>
    ${!isLibraryReady() ? `<p class="warn">Analyse encore en cours : ${st.counts.classified_liked}/${st.counts.liked} likes classés.</p>` : ''}
    <p class="muted small" style="margin-top:18px">${st.counts.liked} likes · ${st.counts.pool} titres en réserve de découverte</p>`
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
    ${q.dimension === 'contexts' ? '<p class="muted small" style="margin-top:12px">Une playlist par contexte, 4 max.</p>' : ''}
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

async function renderTodayPlaylists() {
  const box = $('today-playlists')
  const gen = S.status.generation
  const sum = gen.summary || {}
  let pls = []
  try { pls = await api(`/api/playlists?day=${today()}`) } catch (e) { toast(e.message, true) }
  const extra = []
  if (sum.free_summary) extra.push(`<div class="small muted">Compris : « ${esc(sum.free_summary)} »</div>`)
  ;(sum.unplaced_musts || []).forEach(m => extra.push(`<div class="small muted">Incontournable non placé : ${esc(m.label)} — ${esc(m.reason)}</div>`))
  ;(sum.errors || []).forEach(e => extra.push(`<div class="err">${esc(e)}</div>`))
  box.innerHTML = pls.map(p => `
    <div class="card pl">
      <div class="row between"><div class="grow"><div class="name">${esc(p.name.split(' — ')[0])}</div>
        <div class="small muted">${mins(p.duration_ms)} min · ${p.count} titres${p.regen_count ? ` · régénérée ${p.regen_count}×` : ''}</div></div>
        <a class="btn small primary" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener">Écouter</a></div>
      ${mixBar(p.mix)}
      ${(p.warnings || []).map(w => `<div class="warn">${esc(w)}</div>`).join('')}
      ${(p.musts || []).length ? `<div class="small muted" style="margin-top:6px">★ ${p.musts.map(m => esc(m.label)).join(', ')}</div>` : ''}
      <div class="row" style="margin-top:12px">
        <button class="btn small" onclick="showPlaylist('${p.spotify_id}')">Détail & pourquoi</button>
        <button class="btn small ghost" onclick="regen('${p.context}')">↻ Régénérer</button>
      </div>
    </div>`).join('') + (extra.length ? `<div class="card stack">${extra.join('')}</div>` : '') + `
    <div class="row" style="margin-top:6px">
      <button class="btn small grow" onclick="startQuestions()">Changer mes réponses</button>
      <button class="btn small grow" onclick="regenAll()">↻ Tout régénérer</button>
    </div>`
}

function regen(ctx) { if (confirm('Régénérer cette playlist ? Son contenu sera remplacé.')) generate('again', ctx) }
function regenAll() { if (confirm('Régénérer toutes les playlists du jour avec les mêmes réponses ?')) generate('again') }

async function showPlaylist(id) {
  openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>')
  const all = await api(`/api/playlists?day=${today()}&detail=1`)
  const p = all.find(x => x.spotify_id === id)
  if (!p) return closeSheet()
  openSheet(`<h3 style="margin-top:0">${esc(p.name)}</h3>
    <div class="small muted">Thème : ${esc(p.theme)} · ${p.pool_size} titres compatibles disponibles</div>
    ${mixBar(p.mix)}
    <div class="small muted" style="margin:6px 0 10px">Cibles : ${Object.entries(p.targets || {}).map(([k, v]) => `${CAT_FR[k]} ${Math.round(v * 100)}%`).join(' · ')}</div>
    ${p.tracks.map(trackRow).join('')}`)
}

function trackRow(t) {
  const why = t.cat ? `fit ${t.fit} · cohérence ${t.coh} · score ${t.util}${t.reason ? ' · ' + t.reason : ''}${t.prio && t.prio !== 'normal' ? ' · ' + STATUS_FR[t.prio] : ''}` : ''
  return `<div class="track" onclick="showTrack('${t.id}')">
    ${t.cover ? `<img src="${esc(t.cover)}" loading="lazy" alt="">` : '<div class="ph"></div>'}
    <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}${t.subgenre ? ' · ' + esc(t.subgenre) : ''}</div>
    ${why ? `<div class="why">${esc(why)}</div>` : ''}</div>
    ${t.cat ? `<span class="badge" style="background:var(--c-${t.cat})">${CAT_FR[t.cat].split(',')[0]}</span>` : ''}
  </div>`
}

// ── fiche morceau ────────────────────────────────────────────────────────
async function getVocab() { if (!S.vocab) S.vocab = await api('/api/vocab'); return S.vocab }

async function showTrack(id) {
  openSheet('<div class="row"><span class="spinner"></span>Chargement…</div>')
  try {
    const [t, v] = await Promise.all([api(`/api/track/${id}`), getVocab()])
    const f = t.features || {}
    const opts = {
      family: v.families, family2: ['none', ...v.families], energy: [1, 2, 3, 4, 5], valence: [1, 2, 3, 4, 5], heaviness: [1, 2, 3, 4, 5],
      danceability: [1, 2, 3, 4, 5], tempo: v.tempos, vocals: v.vocals, lyrics_focus: [0, 1, 2], texture: v.textures,
    }
    const FEAT_FR = { family: 'Famille', family2: 'Famille 2', energy: 'Énergie', valence: 'Luminosité', heaviness: 'Lourdeur', danceability: 'Dansant', tempo: 'Tempo perçu', vocals: 'Voix', lyrics_focus: 'Importance paroles', texture: 'Texture' }
    const featRows = Object.keys(opts).filter(k => f[k]).map(k => {
      const m = f[k]
      return `<div class="feat"><div><div class="small">${FEAT_FR[k]}</div><div class="src ${m.source}">${m.source} · ${Math.round(m.confidence * 100)}%${m.source !== 'ai' ? ` · IA : ${esc(m.ai_value)}` : ''}</div></div>
        <div class="row"><select onchange="setFeature('${id}','${k}',this.value)">${opts[k].map(o => `<option ${String(o) === String(m.value) ? 'selected' : ''}>${o}</option>`).join('')}</select>
        ${m.source === 'ai' ? `<button class="btn small ghost" title="Confirmer" onclick="setFeature('${id}','${k}','${m.value}',true)">✓</button>` : `<button class="btn small ghost" title="Revenir à l'IA" onclick="resetFeature('${id}','${k}')">↺</button>`}</div></div>`
    }).join('')
    const ex = t.explain || {}
    const ctxRows = Object.entries(ex.contexts || {}).map(([c, r]) => {
      const human = f['ctx:' + c]
      return `<div class="feat"><div><div class="small">${v.contexts[c]}</div><div class="src ${human ? human.source : ''}">fit ${r.fit} · ${r.status}${r.veto ? ' · ' + esc(r.veto) : ''}</div></div>
        <select onchange="setFeature('${id}','ctx:${c}',parseInt(this.value))">${[0, 1, 2, 3].map(o => `<option value="${o}" ${o === (human ? human.value : f.contexts?.value?.[c]) ? 'selected' : ''}>${['Non', 'Possible', 'Bien', 'Idéal'][o]}</option>`).join('')}</select></div>`
    }).join('')
    openSheet(`
      <div class="row">${t.cover ? `<img src="${esc(t.cover)}" style="width:64px;height:64px;border-radius:8px">` : ''}
        <div class="grow"><h3 style="margin:0">${esc(t.name)}</h3><div class="muted small">${esc(t.artists.join(', '))} · ${esc(t.album || '')}</div></div></div>
      <div class="kv" style="margin-top:12px">
        <span class="k">Statut</span><span>${t.liked ? `Liké le ${t.added_at?.slice(0, 10)}` : t.discovery ? `Découverte — ${esc(t.discovery.reason || t.discovery.source)}` : 'Hors bibliothèque'}</span>
        ${ex.category ? `<span class="k">Catégorie</span><span>${CAT_FR[ex.category]}</span>` : ''}
        ${t.wave ? `<span class="k">Vague</span><span>${t.wave.start} → ${t.wave.end} (${t.wave.size} titres, poids ${t.wave.weight})</span>` : ''}
        <span class="k">Priorité</span><span>${STATUS_FR[ex.priority?.[0] || 'normal']}${ex.priority?.[1] ? ` (niveau ${ex.priority[1]})` : ''}</span>
        ${t.enrich?.bpm ? `<span class="k">BPM (Deezer)</span><span>${Math.round(t.enrich.bpm)}</span>` : ''}
        ${t.enrich?.language ? `<span class="k">Langue</span><span>${esc(t.enrich.language)}</span>` : ''}
        ${t.enrich?.instrumental === 1 ? `<span class="k">Paroles</span><span>Instrumental (confirmé)</span>` : ''}
        <span class="k">Écoutes</span><span>${t.plays.length ? t.plays.length + ' récentes, dernière le ' + t.plays[0].slice(0, 10) : 'aucune remontée'}</span>
        <span class="k">Proposé</span><span>${t.proposals.length ? t.proposals.length + ' fois, dernière ' + t.proposals[0].day : 'jamais'}</span>
        ${ex.blocked ? `<span class="k">Bloqué</span><span class="err">${esc(ex.blocked)}</span>` : ''}
      </div>
      <h3>Priorité personnelle</h3>
      <div class="chips">${['track', 'album', 'artist'].map(sc => `<button class="chip" onclick="pickStatus('${sc}','${sc === 'track' ? id : sc === 'album' ? t.album_id : t.artist_ids?.[0]}','${esc(sc === 'track' ? t.name : sc === 'album' ? t.album : t.artists[0]).replace(/'/g, '')}')">${{ track: 'Ce morceau', album: 'Cet album', artist: 'Cet artiste' }[sc]}…</button>`).join('')}</div>
      ${ex.components ? `<h3>Signaux</h3><div class="why">${Object.entries(ex.components).map(([k, v]) => `${k} ${v}`).join(' · ')}</div>` : ''}
      <h3>Contextes</h3>${ctxRows || '<p class="muted small">Pas encore classé.</p>'}
      <h3>Caractéristiques</h3>${featRows || '<p class="muted small">Pas encore classé.</p>'}
      <p class="muted small" style="margin-top:10px">Tes corrections priment toujours sur l'IA et ne sont jamais écrasées.</p>
      <a class="btn block" style="margin-top:14px" href="https://open.spotify.com/track/${id}" target="_blank" rel="noopener">Ouvrir dans Spotify</a>`)
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

async function setFeature(id, feature, value, confirm = false) {
  if (/^\d+$/.test(String(value))) value = parseInt(value)
  try { await api(`/api/track/${id}/feature`, { method: 'PUT', body: { feature, value, confirm } }); toast(confirm ? 'Confirmé' : 'Corrigé'); showTrack(id) } catch (e) { toast(e.message, true) }
}
async function resetFeature(id, feature) {
  try { await api(`/api/track/${id}/feature`, { method: 'DELETE', body: { feature } }); showTrack(id) } catch (e) { toast(e.message, true) }
}

function pickStatus(scope, itemId, label) {
  openSheet(`<h3 style="margin-top:0">${esc(label)}</h3><p class="muted small">Priorité au niveau ${{ track: 'du morceau', album: 'de l\'album', artist: 'de l\'artiste' }[scope]}. Le plus précis l'emporte (morceau > album > artiste).</p>
    <div class="stack" style="margin-top:12px">${Object.entries(STATUS_FR).map(([k, v]) => `<button class="btn block" onclick="setStatus('${scope}','${itemId}','${k}','${esc(label)}')">${v}</button>`).join('')}</div>
    <p class="muted small" style="margin-top:12px"><b>Incontournable</b> : garanti dans au moins une playlist compatible du jour, jamais forcé ailleurs. <b>À approfondir</b> : plus d'occasions d'apparaître et exploration de ses albums.</p>`)
}

async function setStatus(scope, itemId, status, label) {
  try { await api('/api/priority', { method: 'PUT', body: { scope, item_id: itemId, status, label } }); toast(`${label} : ${STATUS_FR[status]}`); closeSheet(); if (S.screen === 'library') renderLibrary() } catch (e) { toast(e.message, true) }
}

// ── bibliothèque ─────────────────────────────────────────────────────────
function renderLibrary() {
  const el = $('screen-library')
  el.innerHTML = `<h2>Bibliothèque</h2>
    <input type="search" id="lib-q" placeholder="Chercher un morceau, artiste, album…" oninput="debouncedSearch()" />
    <div class="tabs">${[['track', 'Morceaux'], ['artist', 'Artistes'], ['album', 'Albums']].map(([k, l]) => `<button class="${S.libTab === k ? 'on' : ''}" onclick="S.libTab='${k}';renderLibrary()">${l}</button>`).join('')}</div>
    <div id="lib-results"></div>
    <h3>Mes priorités</h3><div id="lib-prios" class="card"></div>
    <h3>Vagues de likes</h3><div id="lib-waves"></div>
    <h3>Réserve de découverte</h3><div id="lib-disc"></div>`
  loadPriorities(); loadWaves(); loadDiscovery()
}

let _st
function debouncedSearch() { clearTimeout(_st); _st = setTimeout(doSearch, 300) }
async function doSearch() {
  const q = $('lib-q').value.trim()
  const box = $('lib-results')
  if (q.length < 2) { box.innerHTML = ''; return }
  const res = await api(`/api/search?kind=${S.libTab}&q=${encodeURIComponent(q)}`)
  if (!res.length) { box.innerHTML = '<p class="muted small">Rien trouvé.</p>'; return }
  box.innerHTML = `<div class="card">${res.map(r => {
    if (S.libTab === 'track') return `<div class="track" onclick="showTrack('${r.id}')">${r.cover ? `<img src="${esc(r.cover)}" loading="lazy">` : '<div class="ph"></div>'}<div class="grow"><div class="tt">${esc(r.name)}</div><div class="ta">${esc(r.artists.join(', '))}${r.liked ? '' : ' · découverte'}</div></div><span class="status-pill ${r.status}">${STATUS_FR[r.status]}</span></div>`
    const label = r.name.replace(/'/g, '')
    return `<div class="track" onclick="pickStatus('${S.libTab}','${r.id}','${esc(label)}')">${(r.image || r.cover) ? `<img src="${esc(r.image || r.cover)}" loading="lazy">` : '<div class="ph"></div>'}<div class="grow"><div class="tt">${esc(r.name)}</div><div class="ta">${esc((r.genres || r.artists || []).slice(0, 3).join(', '))}</div></div><span class="status-pill ${r.status}">${STATUS_FR[r.status]}</span></div>`
  }).join('')}</div>`
}

async function loadPriorities() {
  const rows = await api('/api/priorities')
  $('lib-prios').innerHTML = rows.length ? rows.map(r => `<div class="list-item"><div class="grow"><div class="small">${esc(r.label || r.item_id)}</div><div class="src">${r.scope}</div></div>
    <button class="status-pill ${r.status}" onclick="pickStatus('${r.scope}','${r.item_id}','${esc((r.label || r.item_id).replace(/'/g, ''))}')">${STATUS_FR[r.status]}</button></div>`).join('')
    : '<p class="muted small">Aucune. Cherche un artiste (ex. Hans Zimmer) pour le marquer incontournable, à approfondir…</p>'
}

async function loadWaves() {
  const ws = await api('/api/waves')
  $('lib-waves').innerHTML = ws.slice(0, 10).map(w => `<details class="card"><summary class="row between"><div><b>${w.start === w.end ? w.start : w.start + ' → ' + w.end}</b><div class="small muted">${w.size} titres · il y a ${Math.round(w.age_days)} j</div></div>
    <div class="mono small">poids ${w.weight}</div></summary>${(w.sample || []).map(trackRow).join('')}</details>`).join('') || '<p class="muted small">Pas encore de likes analysés.</p>'
}

async function loadDiscovery() {
  const d = await api('/api/discovery')
  const SRC = { saved_album: 'Albums enregistrés', deepen: 'À approfondir', artist_top: 'Titres phares', similar_artist: 'Artistes proches', ai_bridge: 'Passerelles IA' }
  const agg = {}
  d.counts.forEach(c => { agg[c.source] = agg[c.source] || {}; agg[c.source][c.status] = c.n })
  $('lib-disc').innerHTML = `<div class="card small">${Object.entries(agg).map(([s, v]) => `<div class="row between"><span>${SRC[s] || s}</span><span class="mono muted">${v.active || 0} actifs${v.adopted ? ` · ${v.adopted} adoptés ♥` : ''}${v.resting ? ` · ${v.resting} en pause` : ''}</span></div>`).join('') || 'Réserve vide pour l\'instant — elle se remplit une fois ta bibliothèque analysée.'}</div>
    <details class="card"><summary><b>Derniers ajouts</b></summary>${d.items.filter(i => i.status === 'active').slice(0, 40).map(i => `
      <div class="track"><div class="grow" onclick="showTrack('${i.track_id}')"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}</div><div class="why">${esc(i.reason || '')}</div></div>
      <button class="btn small ghost" onclick="rejectDisc('${i.track_id}',this)">✕</button></div>`).join('')}</details>`
}

async function rejectDisc(id, btn) {
  await api(`/api/discovery/${id}`, { method: 'DELETE' }); btn.closest('.track').remove(); toast('Retiré de la réserve')
}

// ── historique ───────────────────────────────────────────────────────────
async function renderHistory() {
  const el = $('screen-history')
  el.innerHTML = '<h2>Historique</h2><div class="row"><span class="spinner"></span></div>'
  const [h, pls] = await Promise.all([api('/api/history'), api('/api/playlists')])
  const heard = h.proposals?.proposed ? Math.round(100 * (h.proposals.heard || 0) / h.proposals.proposed) : 0
  const byDay = {}
  pls.forEach(p => { (byDay[p.day] = byDay[p.day] || []).push(p) })
  el.innerHTML = `<h2>Historique</h2>
    <div class="card small"><div class="row between"><span>Titres proposés</span><b class="mono">${h.proposals?.proposed || 0}</b></div>
      <div class="row between"><span>…effectivement écoutés ensuite</span><b class="mono">${heard}%</b></div>
      <div class="row between"><span>Découvertes adoptées (likées)</span><b class="mono">${h.adopted}</b></div>
      <p class="muted" style="margin-top:6px">« Écouté » = remonté par Spotify (≥ 30 s), pas une preuve que ça t'a plu.</p></div>
    ${Object.entries(byDay).map(([day, ps]) => `<h3>${new Date(day + 'T12:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })}</h3>
      <div class="card">${ps.map(p => `<div class="list-item"><div class="grow"><div class="small"><b>${esc(p.name.split(' — ')[0])}</b></div>
      <div class="src">${mins(p.duration_ms)} min · ${p.count} titres · ${p.status === 'active' ? 'active' : p.status === 'expired' ? 'supprimée (rétention)' : p.status === 'replaced' ? 'remplacée' : p.status}</div></div>
      ${p.status === 'active' ? `<a class="btn small" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank">▶</a>` : ''}</div>`).join('')}</div>`).join('') || '<p class="muted">Rien encore.</p>'}`
}

// ── réglages ─────────────────────────────────────────────────────────────
async function renderSettings() {
  const el = $('screen-settings')
  const s = await api('/api/settings')
  const c = S.status?.counts || {}
  el.innerHTML = `<h2>Réglages</h2>
    <div class="card small stack">
      <div class="row between"><span>Likes</span><b class="mono">${c.liked} (${c.classified_liked} classés)</b></div>
      <div class="row between"><span>Réserve de découverte</span><b class="mono">${c.pool} (${c.classified_pool} classés)</b></div>
      <div class="row between"><span>Dernière préparation</span><span class="mono">${S.status?.last_prep ? new Date(S.status.last_prep).toLocaleString('fr-FR') : '—'}</span></div>
      <button class="btn block" onclick="maybeStartPrep(true);toast('Resynchronisation complète lancée')">Tout resynchroniser maintenant</button>
    </div>
    <h3>Moteur</h3>
    <p class="muted small">Surcharges des paramètres (JSON). Vide = valeurs par défaut. Exemple : <span class="mono">{"weights": {"wave": 1.2}, "durations": {"focus": 90}}</span></p>
    <textarea id="engine-json" class="mono" style="min-height:140px;font-size:12.5px">${esc(JSON.stringify(s.overrides, null, 2))}</textarea>
    <div class="row" style="margin-top:8px"><button class="btn primary grow" onclick="saveEngine()">Enregistrer</button><button class="btn" onclick="$('engine-json').value='{}';saveEngine()">Réinitialiser</button></div>
    <details class="card"><summary><b>Paramètres effectifs</b></summary><pre class="mono small" style="white-space:pre-wrap;margin-top:8px">${esc(JSON.stringify(s.effective, null, 2))}</pre></details>
    <h3>Compte</h3>
    <div class="row"><button class="btn grow" onclick="login()">Reconnecter Spotify</button><button class="btn grow danger" onclick="logout()">Déconnexion</button></div>
    <p class="muted small center" style="margin-top:20px">Musester 5.0.3</p>`
}

async function saveEngine() {
  let v
  try { v = JSON.parse($('engine-json').value || '{}') } catch { toast('JSON invalide', true); return }
  try { await api('/api/settings', { method: 'PUT', body: { engine: v } }); toast('Enregistré'); renderSettings() } catch (e) { toast(e.message, true) }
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
