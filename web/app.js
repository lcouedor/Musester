// Musester 5 — front mobile-first, vanilla JS.
const API = ['localhost', '127.0.0.1'].includes(location.hostname) ? '' : 'https://musester.onrender.com'
const TOKEN_KEY = 'musester_token'
const CAT_FR = { familiar: 'Valeur sûre', wave: 'Like récent', rediscovery: 'Redécouverte', heard: 'Déjà écouté', deep_cut: 'Artiste connu, titre nouveau', new_artist: 'Nouvel artiste' }
const CAT_ORDER = ['familiar', 'wave', 'rediscovery', 'heard', 'deep_cut', 'new_artist']
const VERSION = '5.58.0'
// Du plus négatif (en haut) au plus positif (en bas)
const STATUS_ORDER = ['avoid', 'normal', 'deepen', 'favorite', 'must']
const STATUS_WORD = { avoid: 'Pas pour moi', normal: 'Normal', deepen: 'À explorer', favorite: "J'adore", must: 'Indispensable' }
const STATUS_ICON = { avoid: 'ban', normal: 'dot', deepen: 'compass', favorite: 'heart', must: 'star' }
const CTX_FR = { focus: 'Travail', drive: 'Route / trajets', workout: 'Sport', chill: 'Détente', social: 'Fond sonore', party: 'Fête', commute: 'Route / trajets', morning: 'Matin' }

const S = { status: null, questions: null, answers: {}, qIndex: 0, prepJob: null, genJob: null, vocab: null, screen: 'today',
  lib: { tab: 'track', filter: 'all', q: '', items: [], total: 0 }, statusOf: {} }

// ── icônes (DA v1 : trait 1.9, couleur du texte ; *Fill = onglet actif) ──
const P = {
  arrowRight: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  back: '<path d="M15 6l-6 6 6 6"/>',
  badge: '<path d="M12 2.8l2.3 1.7 2.8-.1.9 2.7 2.3 1.6-.9 2.7.9 2.7-2.3 1.6-.9 2.7-2.8-.1L12 21.2l-2.3-1.7-2.8.1-.9-2.7-2.3-1.6.9-2.7-.9-2.7 2.3-1.6.9-2.7 2.8.1z"/><path d="M9 12l2 2 4-4"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  bookmarkFill: '<path d="M6 3h12v18l-6-4-6 4z" fill="currentColor"/>',
  calendar: '<rect x="3.8" y="5.2" width="16.4" height="15" rx="2.4"/><path d="M3.8 10h16.4M8.3 3.3v3.6M15.7 3.3v3.6"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  chart: '<path d="M4 20h16"/><path d="M7 16v-5M12 16V7M17 16v-8"/>',
  chevDown: '<path d="M6 9l6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  clockFill: '<circle cx="12" cy="12" r="9" fill="currentColor"/><path d="M12 7v5l3 2" stroke="#0A0A0B"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
  disc: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.4"/>',
  dot: '<circle cx="12" cy="12" r="3.5" fill="currentColor" stroke="none"/>',
  flame: '<path d="M12 20.8c-3.7 0-6.6-2.6-6.6-6.3 0-2.9 1.9-4.6 3.2-6.9.4 1.7 1.3 2.7 2.4 3.2.6-3 2-5.3 3.9-6.8.2 3.1 4.3 5.3 4.3 10.5 0 3.7-3.5 6.3-7.2 6.3z"/>',
  headphones: '<path d="M4.5 15v-3a7.5 7.5 0 0 1 15 0v3"/><rect x="3.5" y="13.5" width="4" height="6.5" rx="1.6"/><rect x="16.5" y="13.5" width="4" height="6.5" rx="1.6"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  heartFill: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" fill="currentColor"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><circle cx="12" cy="8" r=".6" fill="currentColor"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  list: '<path d="M8.5 7h11M8.5 12h11M8.5 17h11"/><circle cx="4.7" cy="7" r=".9" fill="currentColor"/><circle cx="4.7" cy="12" r=".9" fill="currentColor"/><circle cx="4.7" cy="17" r=".9" fill="currentColor"/>',
  logout: '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/>',
  more: '<circle cx="5" cy="12" r="1.7" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.7" fill="currentColor" stroke="none"/>',
  moreV: '<circle cx="12" cy="5" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="19" r="1.6" fill="currentColor" stroke="none"/>',
  note: '<path d="M9 17.5V5.8l10-2.3v11.7"/><circle cx="6.6" cy="17.6" r="2.4"/><circle cx="16.6" cy="15.3" r="2.4"/>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  play: '<path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z" fill="currentColor" stroke="none"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4h-4"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  shield: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>',
  shuffle: '<path d="M4 7.5h2.8c4.6 0 5.8 9 10.4 9H20M4 16.5h2.8c1.6 0 2.8-1.2 3.7-2.8M13.4 10.2c.9-1.5 2.1-2.7 3.8-2.7H20"/><path d="M17.8 5.2l2.4 2.3-2.4 2.3M17.8 14.2l2.4 2.3-2.4 2.3"/>',
  sliders: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  slidersFill: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2.4" fill="currentColor"/><circle cx="10" cy="17" r="2.4" fill="currentColor"/>',
  sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" fill="currentColor" stroke="none"/>',
  star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  sunFill: '<circle cx="12" cy="12" r="4" fill="currentColor"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"/>',
  user: '<circle cx="12" cy="8.3" r="3.6"/><path d="M5 20c.4-3.8 3.4-6.4 7-6.4s6.6 2.6 7 6.4"/>',
  wand: '<path d="M4.5 19.5l10-10"/><path d="M13 8l3 3"/><path d="M17.5 3.5v2.4M20.5 6.5h-2.4M19.6 4.4l-1.4 1.4M14.5 3.5l.9.9"/>',
  warn: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.01"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  pause: '<path d="M7.5 5.5h3.2v13H7.5zM13.3 5.5h3.2v13h-3.2z" fill="currentColor" stroke="none"/>',
  radio: '<rect x="3.5" y="8.5" width="17" height="11.5" rx="2.4"/><path d="M7 8.5l10-4.5"/><circle cx="15.5" cy="14.2" r="2.6"/><path d="M6.8 12.5h3.4M6.8 15.8h3.4"/>',
  starFill: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" fill="currentColor"/>',
};
const ic = (name, cls = '') => `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name] || ''}</svg>`
const LOGO = '<svg viewBox="0 0 100 100" fill="none" aria-hidden="true"><path d="M38 60A12 12 0 0 1 62 60Z" fill="#1FE27A"/><path d="M27 60A23 23 0 0 1 73 60M16 60A34 34 0 0 1 84 60" stroke="#F4F4F5" stroke-width="6" stroke-linecap="round"/><path d="M22 71H78" stroke="#F4F4F5" stroke-width="6" stroke-linecap="round"/><path d="M32 80H68" stroke="#F4F4F5" stroke-opacity=".55" stroke-width="6" stroke-linecap="round"/><path d="M42 89H58" stroke="#F4F4F5" stroke-opacity=".28" stroke-width="6" stroke-linecap="round"/></svg>'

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

// Attente visible (5.29) : au-delà de 250 ms, une barre en haut de l'écran et
// le bouton touché tourne (et ne se relance pas) — sinon on croit à un bug
let lastTap = null, netN = 0
document.addEventListener('pointerdown', (e) => {
  const el = e.target.closest && e.target.closest('button, .chip, .track, .sug-row, [onclick]')
  lastTap = el ? { el, t: Date.now() } : null
}, true)
function netStart(path, quiet) {
  // Appels d'arrière-plan (extraits audio, radio, suivi des tâches) : pas de barre
  if (quiet || path.startsWith('/api/jobs/')) return () => {}
  const el = lastTap && Date.now() - lastTap.t < 600 ? lastTap.el : null
  let shown = false
  const timer = setTimeout(() => {
    shown = true
    netN++
    document.body.classList.add('net-busy')
    if (el && el.isConnected) el.classList.add('busy')
  }, 250)
  return () => {
    clearTimeout(timer)
    if (!shown) return
    if (el) el.classList.remove('busy')
    netN = Math.max(0, netN - 1)
    if (!netN) document.body.classList.remove('net-busy')
  }
}

async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY) || ''}` }
  const done = netStart(path, opts.quiet)
  let res
  try {
    const { quiet, ...fopts } = opts
    res = await fetch(API + path, { cache: 'no-store', ...fopts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined })
  } finally { done() }
  let data = {}
  try { data = await res.json() } catch {}
  if (res.status === 401) { localStorage.removeItem(TOKEN_KEY); showLogin(); throw new Error('Session expirée') }
  if (!res.ok || data.error) throw new Error(data.error || `Erreur ${res.status}`)
  return data.data
}

// Toast : blanc = c'est fait, rouge = erreur. « Annuler » quand c'est possible.
function toast(msg, err = false, undo = null) {
  const el = document.createElement('div')
  el.className = 'toast' + (err ? ' err' : '')
  el.setAttribute('role', err ? 'alert' : 'status')
  el.innerHTML = `${ic(err ? 'warn' : 'check')}<span></span>${undo ? '<button type="button">Annuler</button>' : ''}`
  el.querySelector('span').textContent = msg
  const box = $('toasts')
  while (box.children.length > 2) box.firstChild.remove()
  box.appendChild(el)
  const out = () => { el.classList.add('out'); setTimeout(() => el.remove(), 220) }
  if (undo) el.querySelector('button').onclick = () => { out(); undo() }
  setTimeout(out, undo ? 6000 : 4000)
}

// Confirmation : une feuille (icône, question, conséquence) au lieu de confirm()
// input : { placeholder } → un champ de texte facultatif ; la promesse rend
// alors le texte saisi (éventuellement vide) si on confirme, null sinon
function ask(title, text = '', { ok = 'Confirmer', danger = false, icon = null, input = null } = {}) {
  return new Promise(resolve => {
    const sh = $('confirm'), bd = $('confirm-backdrop')
    const done = (v) => {
      const val = input ? (v ? ($('ask-input')?.value || '').trim() : null) : v
      sh.classList.add('closing'); bd.classList.add('closing'); setTimeout(() => { sh.className = 'sheet confirm-sheet hidden'; bd.className = 'sheet-backdrop hidden' }, 220); resolve(val)
    }
    sh.innerHTML = `<div class="sheet-grip"></div><div class="confirm-ic ${danger ? 'danger' : ''}">${ic(icon || (danger ? 'trash' : 'info'))}</div>
      <h2>${esc(title)}</h2>${text ? `<p>${esc(text)}</p>` : ''}
      ${input ? `<textarea id="ask-input" class="ask-input" rows="2" maxlength="200" placeholder="${esc(input.placeholder || '')}"></textarea>` : ''}
      <button class="btn block ${danger ? 'danger-fill' : 'primary'}" data-v="1">${esc(ok)}</button>
      <button class="btn block" data-v="0">Annuler</button>`
    sh.querySelectorAll('button').forEach(b => b.onclick = () => done(b.dataset.v === '1'))
    bd.onclick = () => done(false)
    sh.className = 'sheet confirm-sheet opening'; bd.className = 'sheet-backdrop'
  })
}

// Tiroir : la page derrière ne défile plus (astuce position:fixed, fiable sur iOS)
let _lockY = null
// iOS (5.31) : quand le clavier se ferme, l'écran reste parfois décalé vers
// le haut — le menu du bas remonte et laisse une bande noire. On recale.
function fixViewport() {
  // Deux passes : pendant puis après l'animation du clavier / du tiroir
  for (const ms of [80, 450]) setTimeout(() => {
    const a = document.activeElement
    if (a && /INPUT|TEXTAREA|SELECT/.test(a.tagName)) return
    if (document.documentElement.classList.contains('locked')) return
    const y = window.scrollY
    const max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight)
    // Un aller-retour d'un pixel force iOS à recalculer l'écran
    window.scrollTo(0, Math.min(y, max) + (Math.min(y, max) > 0 ? -1 : 1))
    window.scrollTo(0, Math.min(y, max))
  }, ms)
}
document.addEventListener('focusout', fixViewport)
if (window.visualViewport) window.visualViewport.addEventListener('resize', fixViewport)

// Tiroir ouvert : la page derrière ne défile plus. Plus de « position: fixed »
// sur la page (5.32) : sur iOS, la relâcher laissait parfois l'écran mal
// calculé (menu du bas remonté, bande noire dessous)
function lockScroll() {
  if (_lockY !== null) return
  _lockY = window.scrollY
  document.documentElement.classList.add('locked')
  document.body.classList.add('locked')
}
function unlockScroll() {
  if (_lockY === null) return
  document.documentElement.classList.remove('locked')
  document.body.classList.remove('locked')
  if (Math.abs(window.scrollY - _lockY) > 1) window.scrollTo(0, _lockY)
  _lockY = null
  fixViewport()
}
// Feuille : monte avec un léger rebond, redescend en 220 ms. tint = couleur
// reprise en dégradé en haut (pochette de la playlist ou du titre).
let _closeT = null
function openSheet(html, tint = null) {
  const sh = $('sheet'), bd = $('sheet-backdrop')
  clearTimeout(_closeT)
  const was = !sh.classList.contains('hidden') && !sh.classList.contains('closing')
  sh.dataset.radio = ''
  S.sheetPl = null
  sh.classList.remove('closing'); bd.classList.remove('closing')
  setTint(tint)
  $('sheet-body').innerHTML = html
  sh.classList.remove('hidden'); bd.classList.remove('hidden')
  if (!was) { sh.classList.remove('opening'); void sh.offsetWidth; sh.classList.add('opening') }
  $('sheet-body').scrollTop = 0
  sh.style.transform = ''
  lockScroll()
}
function setTint(c) { $('sheet').style.setProperty('--tint', c || 'transparent') }
// Fermeture demandée par toi (croix, à côté, glisser) : une fiche ouverte
// depuis une playlist ramène à la playlist, là où tu en étais
function dismissSheet() {
  if (S.sheetBack) {
    const b = S.sheetBack
    S.sheetBack = null; S.track = null
    if (_pv && _pvOn) _pv.pause()
    return showPlaylist(b.pl, b.scroll)
  }
  closeSheet()
}
function closeSheet() {
  const sh = $('sheet'), bd = $('sheet-backdrop')
  // Clavier ouvert dans le tiroir : on le ferme d'abord (iOS)
  if (document.activeElement && /INPUT|TEXTAREA/.test(document.activeElement.tagName)) document.activeElement.blur()
  S.sheetBack = null; S.sheetPl = null
  S.track = null; S.radioOpen = false; sh.dataset.radio = ''
  if (_pv && _pvOn) _pv.pause()
  sh.classList.add('closing'); bd.classList.add('closing')
  unlockScroll()
  _closeT = setTimeout(() => { sh.classList.add('hidden'); bd.classList.add('hidden'); sh.classList.remove('closing', 'opening', 'snap'); sh.style.transform = ''; bd.classList.remove('closing') }, 220)
}
// Glisser le tiroir vers le bas pour le fermer : depuis la barre du haut, ou
// depuis le contenu quand il est déjà en haut
;(function sheetDrag() {
  const sh = $('sheet'), body = $('sheet-body')
  let y0 = null, dy = 0, fromBar = false
  sh.addEventListener('touchstart', (e) => {
    fromBar = !!e.target.closest('#sheet-bar') && !e.target.closest('.sheet-x')
    if (!fromBar && body.scrollTop > 0) { y0 = null; return }
    y0 = e.touches[0].clientY; dy = 0
  }, { passive: true })
  sh.addEventListener('touchmove', (e) => {
    if (y0 === null) return
    dy = e.touches[0].clientY - y0
    if (dy <= 0 || (!fromBar && body.scrollTop > 0)) { if (dy < 0 && !fromBar) y0 = null; return }
    e.preventDefault()
    sh.classList.remove('opening', 'snap'); sh.classList.add('dragging')
    sh.style.transform = `translateY(${dy}px)`
  }, { passive: false })
  const end = () => {
    if (y0 === null) return
    y0 = null; sh.classList.remove('dragging')
    if (dy > 90) { sh.style.transform = ''; dismissSheet() }
    else if (dy > 0) { sh.classList.add('snap'); sh.style.transform = '' }
    dy = 0
  }
  sh.addEventListener('touchend', end); sh.addEventListener('touchcancel', end)
})()

// Couleur dominante d'une pochette (pour la teinte de la fiche) ; null si
// l'image refuse d'être lue (CORS)
const _tintCache = {}
function coverTint(url) {
  if (!url) return Promise.resolve(null)
  if (url in _tintCache) return Promise.resolve(_tintCache[url])
  return new Promise(resolve => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => {
      try {
        const c = document.createElement('canvas'); c.width = c.height = 12
        const x = c.getContext('2d'); x.drawImage(img, 0, 0, 12, 12)
        const d = x.getImageData(0, 0, 12, 12).data
        let r = 0, g = 0, b = 0, n = 0
        for (let i = 0; i < d.length; i += 4) {
          const mx = Math.max(d[i], d[i + 1], d[i + 2]), mn = Math.min(d[i], d[i + 1], d[i + 2])
          const w = 1 + (mx - mn) / 40  // les pixels colorés comptent plus que les gris
          r += d[i] * w; g += d[i + 1] * w; b += d[i + 2] * w; n += w
        }
        _tintCache[url] = `rgba(${Math.round(r / n)},${Math.round(g / n)},${Math.round(b / n)},.45)`
      } catch { _tintCache[url] = null }
      resolve(_tintCache[url])
    }
    img.onerror = () => { _tintCache[url] = null; resolve(null) }
    img.src = url
  })
}

// ── moments : couleur et pochette générée ───────────────────────────────
const CTX_KEY = { focus: 'travail', drive: 'route', commute: 'route', workout: 'sport', chill: 'detente', social: 'fond', party: 'fete', morning: 'matin',
  sound1: 'route', sound2: 'detente', sound3: 'travail', sound4: 'fete' }
const CTX_SHORT = { focus: 'Travail', drive: 'Route', commute: 'Route', workout: 'Sport', chill: 'Détente', social: 'Fond sonore', party: 'Fête', morning: 'Matin' }
const CTX_HEX = { travail: '#5B6CFF', route: '#FF7A2E', sport: '#D7F94A', detente: '#3FD1C1', fond: '#A99BFF', fete: '#FF4FA8', matin: '#FFC93C' }
const ctxVars = (ctx) => { const k = CTX_KEY[ctx] || 'fond'; return `--c:var(--ctx-${k});--ink:var(--ctx-${k}-ink)` }
const ctxTint = (ctx, a = .5) => { const h = CTX_HEX[CTX_KEY[ctx] || 'fond']; return `rgba(${parseInt(h.slice(1, 3), 16)},${parseInt(h.slice(3, 5), 16)},${parseInt(h.slice(5, 7), 16)},${a})` }
// Pochette d'une playlist : celle du titre de départ s'il y en a un (5.15),
// sinon la couleur du moment
const mcover = (ctx, cls = '', extra = '', img = '') => img
  ? `<div class="mcover img ${cls}" style="${ctxVars(ctx)}" ${extra}><img src="${esc(img)}" alt="" loading="lazy"></div>`
  : `<div class="mcover ${cls}" style="${ctxVars(ctx)}" ${extra}><span>${esc(CTX_SHORT[ctx] || '')}</span></div>`
const plCover = (p, cls = '') => mcover(p.context || '', cls, '', p.from?.cover || p.cover || '')

// Mix d'une playlist : la phrase (3 catégories principales) et la barre détaillée
const MIX_VAR = { familiar: 'familiar', wave: 'wave', rediscovery: 'rediscovery', heard: 'familiar', deep_cut: 'deep-cut', new_artist: 'new-artist' }
const MIX_PLURAL = { familiar: ['valeur sûre', 'valeurs sûres'], wave: ['like récent', 'likes récents'], rediscovery: ['redécouverte', 'redécouvertes'], heard: ['déjà écouté', 'déjà écoutés'], deep_cut: ['artiste connu', 'artistes connus'], new_artist: ['nouvel artiste', 'nouveaux artistes'] }
const mixDot = (c) => `var(--mix-${MIX_VAR[c] || 'familiar'})`
function mixPhrase(mix) {
  const top = CAT_ORDER.filter(c => mix?.[c]).sort((a, b) => mix[b] - mix[a]).slice(0, 3)
  return top.length ? `<div class="mix-phrase">${top.map(c => `<span style="--dot:${mixDot(c)}"><b>${mix[c]}</b>${MIX_PLURAL[c][mix[c] > 1 ? 1 : 0]}</span>`).join('')}</div>` : ''
}
function mixCard(p, extra = '') {
  const mix = p.mix || {}
  const cats = CAT_ORDER.filter(c => mix[c])
  return `<div class="mix-card"><div class="top"><b>Le mix</b>${p.theme_label ? `<span class="small muted">${esc(p.theme_label)}</span>` : ''}</div>
    <div class="mix-bar">${cats.map(c => `<i style="--n:${mix[c]};--c:${mixDot(c)}"></i>`).join('')}</div>
    <div class="mix-legend">${cats.map(c => `<span style="--dot:${mixDot(c)}">${CAT_FR[c]}<b>${mix[c]}</b></span>`).join('')}</div>${extra}</div>`
}

const skeleton = (n = 4, kind = 'line') => Array.from({ length: n }, () => `<div class="skel ${kind}"></div>`).join('')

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
  $('brand').innerHTML = `${LOGO}Musester`
  navIcons()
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
// Onglet actif : icône pleine et blanc (jamais de vert dans cette barre)
function navIcons() {
  document.querySelectorAll('.bottom-nav button').forEach(b => {
    const on = b.dataset.screen === S.screen
    b.classList.toggle('active', on)
    b.setAttribute('aria-current', on ? 'page' : 'false')
    b.querySelector('span').innerHTML = ic(b.dataset.icon + (on && P[b.dataset.icon + 'Fill'] ? 'Fill' : ''))
  })
}

async function refreshStatus() {
  S.status = await api(`/api/status?day=${today()}`)
  return S.status
}

// Un extrait ne survit pas à un changement d'écran, de question ou de fiche
function stopPreview() { try { if (_pv && _pvOn) _pv.pause() } catch {} }

function go(name) {
  stopPreview()
  S.qWaiting = false
  S.screen = name
  document.querySelectorAll('.screen').forEach(s => s.classList.add('hidden'))
  $(`screen-${name}`).classList.remove('hidden')
  navIcons()
  window.scrollTo(0, 0)
  if (name === 'today') renderToday()
  if (name === 'mine') renderMine()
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
    if (j.status !== 'running') return j.interrupted ? { ...j, error: 'Tâche interrompue (redémarrage du serveur) : relance-la.' } : j
    if (j.stale) return { ...j, status: 'error', interrupted: true, error: 'Tâche interrompue (redémarrage du serveur) : relance-la.' }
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
  p.textContent = isLibraryReady() ? 'Mise à jour' : 'Analyse'
}

// ── Aujourd'hui ──────────────────────────────────────────────────────────
function loadQuestions() {
  if (S.questionsP) return S.questionsP
  S.questionsP = _loadQuestions().finally(() => { S.questionsP = null })
  return S.questionsP
}

async function _loadQuestions() {
  try {
    S.questions = await api(`/api/today?day=${today()}&hour=${new Date().getHours()}&lite=1`)
    loadSuggestions()
    const d = S.questions.defaults || {}
    S.answers = { sounds: [], discovery: d.discovery || 'balanced', free_text: '',
      time: d.time || 'medium', avoid: [...(d.avoid || [])] }
    if (S.screen === 'today' && !S.inQuestions && !S.genJob) renderToday()
  } catch (e) { console.warn(e) }
}

// Titres proposés le matin, chargés à part (5.58) : seuls à demander toute la
// bibliothèque, ils ne retiennent plus l'ouverture des questions
function loadSuggestions() {
  if (S.sugP) return S.sugP
  const day = today()
  S.sugP = api(`/api/today?day=${day}&only=suggestions`).then(sug => {
    if (!S.questions || S.questions.suggestions) return
    S.questions.suggestions = sug || []
    if (S.screen !== 'today' || S.genJob) return
    if (S.inQuestions) { if (S.questions.questions[S.qIndex]?.dimension === 'sounds') { const y = window.scrollY; S.qDir = 0; renderQuestion(); window.scrollTo(0, y) } }
    else renderToday()
  }).catch(e => { console.warn(e); if (S.questions && !S.questions.suggestions) S.questions.suggestions = [] })
    .finally(() => { S.sugP = null })
  return S.sugP
}

function renderPrepCard() {
  const el = $('screen-today')
  const c = S.status?.counts || {}
  const j = S.prepJob || {}
  const p = j.progress || {}
  const pct = p.total ? Math.round(100 * (p.done || 0) / p.total) : (c.liked ? Math.round(100 * c.classified_liked / c.liked) : 5)
  el.innerHTML = `<div class="wait">
    <div class="stage"><div class="grooves"><i></i><i></i><i></i><i></i></div><img class="logo" src="/marque/symbole-anime.svg" alt=""></div>
    <div class="label">Première analyse · ${pct} %</div>
    <h1>On fait connaissance.</h1>
    <div class="progress" style="--p:${pct}%"><i></i></div>
    <div class="steps"><div class="cur"><span class="spinner"></span><span>${esc(j.message || 'Préparation…')}</span></div></div>
    <p class="muted">Je lis tes likes, albums et écoutes, puis je classe chaque morceau (ambiance, énergie, moments…). Quelques minutes, une seule fois : tu peux fermer l'app, je reprends où j'en étais.</p>
    <p class="mono faint small" style="margin-top:10px">${c.classified_liked || 0} / ${c.liked || '?'} likes classés</p>
    ${c.classified_liked >= 30 ? `<div class="foot"><button class="btn outline block" onclick="forceToday()">Générer avec ce qui est prêt</button></div>` : ''}
  </div>`
}

function forceToday() { S.forceReady = true; renderToday() }

function renderToday() {
  const el = $('screen-today')
  document.body.classList.toggle('focus-mode', !!(S.genJob || S.inQuestions))
  if (S.genJob) return renderGenerating()
  if (S.inQuestions) return renderQuestion()
  const st = S.status
  if (!st) return
  const reco = `<div class="card stack"><b>Reconnexion Spotify nécessaire</b><div class="small muted">Musester a besoin de nouvelles autorisations (écoutes récentes, tops, artistes suivis) pour apprendre de ce que tu écoutes vraiment.</div><button class="btn primary block" onclick="login()">Reconnecter Spotify</button></div>`
  if (st.missing_scopes?.length && !isLibraryReady()) { renderPrepCard(); el.insertAdjacentHTML('afterbegin', reco); return }
  if (!isLibraryReady() && !S.forceReady && !(st.generation)) return renderPrepCard()
  const scopeBanner = st.missing_scopes?.length ? reco : ''
  const gen = st.generation
  const q = S.questions
  const dateStr = new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })
  if (gen && gen.summary) {
    el.innerHTML = `${scopeBanner}<div class="today-head"><div class="date-label">${dateStr}</div><h1 id="today-title">Tes playlists sont prêtes.</h1><div id="today-understood"></div></div>
      <div id="today-playlists">${skeleton(2, 'card')}</div>${radioCard()}<div id="home"></div>`
    renderTodayPlaylists()
    loadHome(true)
    return
  }
  const sug = (q?.suggestions || []).slice(0, 2)
  const greet = (q?.greeting || 'Bonne journée !').replace(/\s*!$/, ' !')
  el.innerHTML = `${scopeBanner}
    <div class="today-head"><div class="date-label">${dateStr}</div><h1>${esc(greet)}<br>On met quoi aujourd'hui ?</h1></div>
    <button class="q-card tap" onclick="startQuestions()"><span class="grooves-deco"></span>${ic('chat')}<span class="go">${ic('arrowRight')}</span>
      <span class="t">Quelques questions</span><span class="s">${q ? q.questions.length + 1 : '…'} petites questions, déjà préremplies · environ 1 min</span></button>
    <button class="trust-card tap" onclick="generate('auto')"><span class="stackc">${(sug.length ? sug.map((x, i) => mcover('sound' + (i + 1), '', '', x.cover)) : [mcover('sound1'), mcover('sound2')]).join('')}</span>
      <span class="grow"><b>Fais-moi confiance</b><span class="small muted">${sug.length ? 'Autour de ' + sug.map(x => '« ' + esc(x.label) + ' »').join(' et ') : 'D\'après ce que tu écoutes en ce moment'}</span></span><span class="chev">${ic('chev')}</span></button>
    ${radioCard()}
    ${!isLibraryReady() ? `<p class="warn" style="margin-top:12px">${ic('warn')}Analyse encore en cours : ${st.counts.classified_liked}/${st.counts.liked} likes classés.</p>` : ''}
    <div id="home"></div>`
  loadHome(false)
}

// Étagères défilantes de l'accueil
function shelf(title, icon, tiles, more = '') {
  if (!tiles.length) return ''
  return `<div class="section-title"><h2>${title}</h2>${more}</div><div class="shelf">${tiles.map((t, i) => t.replace('class="tile', `style="--i:${Math.min(i, 5)}" class="rise tile`)).join('')}</div>`
}
const trackTile = (t, sub, isNew = false) => `<button class="tile" onclick="showTrack('${t.id}')">${t.cover ? `<img src="${esc(t.cover)}" alt="" loading="lazy">` : `<div class="ph">${ic('note')}</div>`}${isNew ? '<span class="new-tag">Nouveau</span>' : ''}<span class="t">${esc(t.name)}</span><span class="s">${esc(sub ?? (t.artists || []).join(', '))}</span></button>`

async function loadHome(generated) {
  const box = $('home')
  if (!box) return
  let h
  try { h = await api(`/api/home?day=${today()}`) } catch (e) { return }
  if (!$('home')) return
  S.home = h
  const ago = (iso) => { const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000); return d <= 0 ? "aujourd'hui" : d === 1 ? 'hier' : `il y a ${d} j` }
  const parts = []
  if (generated) parts.push(shelf('Tes découvertes du jour', 'sparkle', h.discoveries.map(t => trackTile(t, t.playlist ? 'Dans ' + t.playlist : '', true))))
  parts.push(shelf('Tes playlists', 'bookmark',
    [...(h.mine || []).map(p => `<button class="tile" onclick="showPlaylist('${p.spotify_id}')">${mosaic(p.covers)}<span class="t">${esc(p.name)}</span><span class="s">${p.count} titres</span></button>`),
      `<button class="tile" onclick="openCreate()"><div class="ph">${ic('plus')}</div><span class="t">Nouvelle</span><span class="s">depuis un titre</span></button>`],
    `<button class="more" onclick="go('mine')">Tout voir</button>`))
  parts.push(shelf('Tu écoutes en ce moment', 'headphones', h.recent_plays.map(t => trackTile(t))))
  parts.push(shelf('Tes derniers likes', 'heart', h.recent_likes.map(t => trackTile(t, ago(t.at)))))
  box.innerHTML = parts.join('')
}

// ── mode radio ───────────────────────────────────────────────────────────
// Musester choisit le titre suivant pendant que tu écoutes. L'app ouverte
// relance le serveur toutes les 20 s (il peut dormir) ; Spotify ne permet
// que d'AJOUTER à la file, d'où une petite avance de 2-3 titres.
// Elle part toujours d'un titre (5.36) : choisi, sinon ce qui joue sur Spotify
const RADIO_MIX = [['mine', 'Mes titres'], ['mix', 'Quelques découvertes'], ['half', 'Moitié découvertes'], ['discover', 'Surtout des découvertes']]
const RADIO_HINT = "Ce que tu écris ici complète ta demande actuelle (« moins connu », « sans paroles »…). Écris autre chose pour changer complètement de direction."
function radioCard() {
  const r = S.radio
  return `<button class="card radio-card tap ${r?.on ? 'on' : ''}" onclick="openRadio()"><span class="rc-ic">${ic('radio')}</span><span class="grow"><b>Mode radio</b><span class="small muted" style="display:block">${r?.on ? `En cours · ${esc(r.theme_label || '')}${r.current ? ' · ' + esc(r.current.name) : ''}` : 'Je choisis le titre suivant pendant que tu écoutes'}</span></span><span class="chev">${ic('chev')}</span></button>`
}

async function openRadio(seed = null) {
  if (!S.radio) { try { S.radio = await api('/api/radio') } catch (e) { toast(e.message, true); return } }
  if (seed && typeof seed.ex === 'string') seed.ex = JSON.parse(seed.ex || '[]')
  S.radioSeed = seed
  S.radioOpen = true
  drawRadio()
}

// Réglages de la radio (5.29) : comme pour une playlist depuis un titre ;
// modifiables pendant l'écoute (valent dès les titres suivants)
const RADIO_SET_DEFAULTS = { scene: 'strict', vocals: 'any', popularity: 'any' }
function radioSetRows(cur, live) {
  const keys = ['scene', 'vocals', 'popularity']
  return keys.map(k => `<div class="label" style="margin:16px 0 8px">${MINE_LABELS[k]}</div><div class="chips">${MINE_OPTS[k].map(([v, l]) =>
    `<button class="chip ${cur[k] === v ? 'on' : ''}" aria-pressed="${cur[k] === v}" onclick="radioSet('${k}', ${JSON.stringify(v).replace(/"/g, "'")}, ${live})">${esc(l)}</button>`).join('')}</div>`).join('')
}
async function radioSet(k, v, live) {
  if (!live) { keepRadioText(); S.radioSet = { ...RADIO_SET_DEFAULTS, ...(S.radioSet || {}), [k]: v }; drawRadio(); return }
  try {
    S.radio = await api('/api/radio/settings', { method: 'POST', body: { [k]: v } })
    drawRadio()
    toast('Pris en compte pour les prochains titres')
  } catch (e) { toast(e.message, true) }
}

function drawRadio() {
  const r = S.radio || {}
  if (!S.radioOpen) return
  const tr = (t) => t ? `<div class="track" onclick="showTrack('${t.id}')">${cover(t.cover)}<div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}</div></div></div>` : ''
  const typed = r.on ? $('radio-text')?.value : null
  let body
  if (r.missing_scopes?.length) {
    body = `<p class="small muted">Le mode radio a besoin de deux nouvelles autorisations Spotify (voir ce qui joue, ajouter à la file d'attente) et d'un compte <b>Premium</b>.</p>
      <button class="btn primary block" style="margin-top:16px" onclick="login()">Reconnecter Spotify</button>`
  } else if (!r.on) {
    const sd = S.radioSeed
    const mixc = S.radioMix || 'mix'
    const seedBox = sd
      ? `<div class="track">${cover(sd.cover)}<div class="grow"><div class="tt">${esc(sd.name || sd.label)}</div><div class="ta">${esc((sd.artists || []).join(', '))}</div></div>
          <button class="btn icon" onclick="S.radioSeed=null;keepRadioText();drawRadio()" aria-label="Changer de titre">${ic('x')}</button></div>`
      : `<div class="search">${ic('search')}<input type="search" id="radio-q" placeholder="Un titre ou un artiste" oninput="radioSearch()"></div><div id="radio-res" class="list"></div>
          <p class="small muted" style="margin-top:6px">Sans titre choisi, je pars de ce qui joue sur Spotify (sinon de ton dernier titre écouté).</p>`
    body = `<p class="small muted">Je pars d'un titre et je choisis des titres qui <b>sonnent</b> comme lui, puis comme ceux que tu gardes. Deux titres passés d'affilée et je m'en éloigne.</p>
      <div class="label" style="margin:16px 0 8px">Titre de départ</div>${seedBox}
      <div class="label" style="margin:18px 0 8px">Découvertes</div>
      <div class="chips">${RADIO_MIX.map(([k, l]) => `<button class="chip ${mixc === k ? 'on' : ''}" aria-pressed="${mixc === k}" onclick="keepRadioText();S.radioMix='${k}';drawRadio()">${l}</button>`).join('')}</div>
      ${radioSetRows({ ...RADIO_SET_DEFAULTS, ...(S.radioSet || {}) }, false)}
      <div class="label" style="margin:18px 0 8px">Une envie ?</div>
      <textarea id="radio-text" placeholder="Facultatif. Ex. « musiques de Noël rock », « plus calme, sans paroles »">${esc(S.radioText || '')}</textarea>
      <p class="small muted" style="margin-top:6px">Tu pourras l'affiner pendant l'écoute : ${esc(RADIO_HINT.charAt(0).toLowerCase() + RADIO_HINT.slice(1))}</p>
      <p class="small muted" style="margin-top:14px">Spotify doit être ouvert sur un de tes appareils (Premium).</p>
      <button class="btn primary block" style="margin-top:12px" id="radio-go" onclick="radioStart()">${ic('play')}Démarrer la radio</button>`
  } else {
    body = `${r.idle ? `<div class="warn" style="margin-top:16px">Autre chose joue sur Spotify : la radio attend (elle reprend dès qu'un de ses titres joue).</div>` : ''}
      <p class="lib-sentence" style="margin-top:4px">${esc(Object.fromEntries(RADIO_MIX)[r.mix] || '')} · ${esc(r.theme_label || '')}${r.energy_shift ? (r.energy_shift > 0 ? ' · plus d\'énergie' : ' · plus calme') : ''} · <span class="mono">${r.played}</span> écouté${r.played > 1 ? 's' : ''}, <span class="mono">${r.skipped}</span> passé${r.skipped > 1 ? 's' : ''}</p>
      <div class="day-label">En ce moment</div>${tr(r.current) || '<p class="muted small">—</p>'}
      <div class="day-label">À suivre · <span class="mono">${(r.ahead || []).length}</span></div>${(r.ahead || []).map(tr).join('') || '<p class="muted small">Je choisis la suite…</p>'}
      <div class="label" style="margin:18px 0 8px">Une envie ?</div>
      ${(r.retained || []).length ? `<div class="info" style="margin-top:0">${ic('sparkle')}<span>Je retiens : ${esc(r.retained.join(' · '))}${r.notes?.length > 1 ? `<span class="small muted" style="display:block">Ton fil : ${r.notes.map(n => '« ' + esc(n) + ' »').join(' → ')}</span>` : ''}</span></div>` : ''}
      <div class="row" style="gap:8px;align-items:flex-end"><textarea id="radio-text" class="grow" rows="2" placeholder="${(r.notes || []).length ? 'Ex. « plus énergique », « moins connu »' : 'Ex. « musiques de Noël rock », « sans paroles »'}"></textarea>
        <button class="btn" id="radio-text-go" onclick="radioText()">${ic('wand')}</button></div>
      <p class="small muted" style="margin-top:6px">${RADIO_HINT}${(r.notes || []).length ? ` <a href="#" onclick="event.preventDefault();radioText('')">Effacer la demande</a>` : ''}</p>
      ${(r.turns || []).length ? `<div class="info">${ic('shuffle')}<span>Changements de direction : ${r.turns.map(t => esc(t.to)).join(', ')}</span></div>` : ''}
      ${r.streak ? `<p class="small muted">${r.streak} titre passé : encore un et je change de direction.</p>` : ''}
      <details class="radio-set" ${S.radioSetOpen ? 'open' : ''} ontoggle="S.radioSetOpen=this.open"><summary class="label" style="margin-top:16px;cursor:pointer">Réglages</summary>
        <div class="label" style="margin:16px 0 8px">Découvertes</div>
        <div class="chips">${RADIO_MIX.map(([k, l]) => `<button class="chip ${r.mix === k ? 'on' : ''}" aria-pressed="${r.mix === k}" onclick="radioSet('mix', '${k}', true)">${l}</button>`).join('')}</div>
        ${radioSetRows({ ...RADIO_SET_DEFAULTS, ...(r.settings || {}) }, true)}
        <p class="small muted" style="margin-top:8px">Les 2-3 titres déjà dans la file Spotify y restent ; la suite suit tes réglages.</p>
      </details>
      <div class="row" style="margin-top:16px;gap:10px"><a class="btn grow primary" href="https://open.spotify.com/playlist/${r.playlist}" target="_blank" rel="noopener">${ic('play')}Spotify</a><button class="btn grow outline" onclick="radioStop()">Arrêter</button></div>
      <p class="small muted" style="margin-top:12px">Garde l'app ouverte (même en arrière-plan quelques minutes) : c'est elle qui me réveille pour choisir la suite. Arrêter la radio ne coupe pas la musique.</p>`
  }
  const sc = r.on ? r.seed_track : S.radioSeed
  const art = sc?.cover ? `<img src="${esc(sc.cover)}" alt="" style="width:72px;height:72px;border-radius:var(--r-cover);object-fit:cover;flex:none">`
    : mcover('social', '', '').replace('style="', 'style="width:72px;height:72px;')
  const title = r.on ? (r.context_label || 'Radio') : (S.radioSeed ? `D'après « ${S.radioSeed.label} »` : 'Je choisis la suite')
  openSheet(`<div class="th">${art}
      <div class="grow"><div class="label">${r.on ? 'Radio allumée' : 'Mode radio'}</div><h3 style="margin:4px 0 0">${esc(title)}</h3></div></div>${body}`)
  if (typed && $('radio-text')) $('radio-text').value = typed
  $('sheet').dataset.radio = '1'
}

async function radioStart() {
  const go = $('radio-go'); if (go) { go.disabled = true; go.innerHTML = '<span class="spinner"></span>Je lance…' }
  try {
    keepRadioText()
    S.radio = await api('/api/radio/start', { method: 'POST', body: { seed: S.radioSeed?.id, mix: S.radioMix || 'mix', text: S.radioText || '', settings: { ...RADIO_SET_DEFAULTS, ...(S.radioSet || {}) } } })
    S.radioSeed = null; S.radioText = 
    radioLoop(); updateRadioPill(); drawRadio()
    if (S.screen === 'today' && !S.inQuestions && !S.genJob) renderToday()
  } catch (e) { toast(e.message, true); if ($('radio-go')) { $('radio-go').disabled = false; $('radio-go').innerHTML = `${ic('play')}Démarrer la radio` } }
}

function keepRadioText() { if ($('radio-text') && !S.radio?.on) S.radioText = $('radio-text').value }

async function radioText(v) {
  const text = v ?? ($('radio-text')?.value || '').trim()
  if (v === undefined && !text) return
  const b = $('radio-text-go'); if (b) { b.disabled = true; b.innerHTML = '<span class="spinner"></span>' }
  try {
    S.radio = await api('/api/radio/text', { method: 'POST', body: { text } })
    drawRadio()
    toast(!text ? 'Demande effacée : je suis le son du titre' : S.radio.text_mode === 'refine' ? 'Demande complétée pour les prochains titres' : 'Nouvelle demande pour les prochains titres')
  } catch (e) { toast(e.message, true); if (b) { b.disabled = false; b.innerHTML = ic('wand') } }
}

let _rs
function radioSearch() {
  clearTimeout(_rs)
  _rs = setTimeout(async () => {
    const q = $('radio-q')?.value.trim() || ''
    const box = $('radio-res')
    if (!box) return
    if (q.length < 2) { box.innerHTML = ''; return }
    box.innerHTML = skeleton(3)
    const [mine, all] = await Promise.all([
      api(`/api/search?q=${encodeURIComponent(q)}`).catch(() => []),
      api(`/api/spotify/search?q=${encodeURIComponent(q)}`).catch(() => []),
    ])
    const seen = new Set(mine.map(t => t.id))
    S.radioRes = [...mine.slice(0, 6).map(t => ({ ...t, mine: true })), ...all.filter(t => !seen.has(t.id))].slice(0, 12)
    if ($('radio-q')?.value.trim() !== q || !$('radio-res')) return
    $('radio-res').innerHTML = S.radioRes.length ? S.radioRes.map((t, i) => `<div class="track" onclick="pickRadioSeed(${i})">${cover(t.cover)}
      <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}${t.mine ? ' · dans tes titres' : ''}</div></div></div>`).join('')
      : '<p class="small muted" style="margin:10px 0">Rien trouvé.</p>'
  }, 300)
}
function pickRadioSeed(i) {
  const t = (S.radioRes || [])[i]
  if (!t) return
  keepRadioText()
  S.radioSeed = { id: t.id, name: t.name, label: t.name, artists: t.artists, cover: t.cover }
  drawRadio()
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
    S.radio = await api('/api/radio/tick', { method: 'POST', quiet: true })
    if (S.radio.error) toast(S.radio.error, true)
    updateRadioPill()
    // Pas pendant que tu écris : redessiner fermerait le clavier
    const writing = $('radio-text') && (document.activeElement === $('radio-text') || $('radio-text').value)
    if (S.radioOpen && $('sheet').dataset.radio === '1' && !$('sheet').classList.contains('hidden') && !writing) drawRadio()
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
  if (!S.questions) {
    if (S.qWaiting) return
    S.qWaiting = true
    document.querySelectorAll('[onclick="startQuestions()"]').forEach(b => { b.classList.add('loading'); b.setAttribute('aria-busy', 'true') })
    toast('Je prépare tes questions…')
    loadQuestions().then(() => {
      // Ouvre seulement si tu attends encore ici : changer d'onglet annule (5.58)
      const still = S.qWaiting
      S.qWaiting = false
      document.querySelectorAll('[onclick="startQuestions()"]').forEach(b => { b.classList.remove('loading'); b.removeAttribute('aria-busy') })
      if (still && S.questions && S.screen === 'today' && !S.genJob && !S.inQuestions) startQuestions()
      else if (still && !S.questions) toast('Les questions n\'ont pas pu charger, réessaie.', true)
    })
    return
  }
  S.inQuestions = true; S.qIndex = 0; S.qDir = 1
  document.body.classList.add('focus-mode'); window.scrollTo(0, 0)
  renderQuestion()
}

function renderQuestion() {
  const el = $('screen-today')
  document.body.classList.add('focus-mode')
  const qs = S.questions.questions
  const total = qs.length + 1
  const bars = Array.from({ length: total }, (_, i) => `<i class="${i <= S.qIndex ? 'on' : ''}"></i>`).join('')
  const top = `<div class="qtop">${S.qIndex > 0
      ? `<button class="btn icon" onclick="prevQ()" aria-label="Question précédente">${ic('back')}</button>`
      : `<button class="btn icon" onclick="quitQuestions()" aria-label="Fermer">${ic('x')}</button>`}
    <div class="qbars">${bars}</div><span class="mono">${S.qIndex + 1} / ${total}</span></div>`
  const anim = S.qDir < 0 ? 'q-back' : S.qDir > 0 ? 'q-in' : ''
  if (S.qIndex >= qs.length) {
    const ideas = ['En fond pendant que je joue', 'Pour bosser, sans paroles', "Pas de rap aujourd'hui", 'Calme, je suis fatigué', '2 h de route']
    el.innerHTML = `<div class="qwrap">${top}<div class="${anim}">
      <h1>Un moment, une envie ?</h1><p class="hint">Facultatif. Ce que tu vas faire en écoutant, une humeur, quelque chose à éviter : écris comme tu parles. J'ajuste tes playlists sans perdre le son des titres choisis.</p>
      <textarea id="free" placeholder="Ex. « en fond pendant que je joue », « pas de rap aujourd'hui »…">${esc(S.answers.free_text || '')}</textarea>
      <div class="ideas">${ideas.map(t => `<button class="chip" onclick="addIdea(${jsAttr(t)})">${esc(t)}</button>`).join('')}</div></div>
      <div class="qfoot"><button class="btn round" onclick="prevQ()" aria-label="Retour">${ic('back')}</button>
      <button class="btn primary" onclick="S.answers.free_text=$('free').value;quitQuestions(false);generate('guided')">Générer mes playlists</button></div></div>`
    return
  }
  const q = qs[S.qIndex]
  const cur = S.answers[q.dimension]
  const isOn = (v) => q.multi ? (cur || []).includes(v) : cur === v
  const chip = (on, onclick, label, extra = '') => `<button class="chip ${on ? 'on' : ''}" aria-pressed="${on}" onclick="${onclick}">${extra}${esc(label)}</button>`
  let body, hint = ''
  if (q.dimension === 'sounds') {
    hint = "Coche 1 à 4 titres : je fais des playlists qui sonnent comme eux (ceux qui vont ensemble partagent la même). ▶ pour réécouter l'extrait."
    const sel = S.answers.sounds || []
    const sug = S.questions.suggestions || []
    const sugLoading = S.questions.suggestions == null
    const extra = sel.filter(x => !sug.some(y => y.id === x.id))
    const card = (x, on) => `<div class="seed-card ${on ? 'on' : ''}" role="button" tabindex="0" aria-pressed="${on}" onclick="pickSound(${jsAttr(JSON.stringify({ id: x.id, label: x.label, cover: x.cover || '', artists: x.artists || [], genre: x.genre || '' }))})">
      <span class="cv">${x.cover ? `<img src="${esc(x.cover)}" alt="" loading="lazy">` : ic('note')}<span class="ck">${on ? ic('check') : ''}</span>
        <span class="pvw" onclick="event.stopPropagation()">${pvButton(x.id, 'btn round pv')}</span></span>
      <span class="t">${esc(x.label)}</span><span class="s">${esc((x.artists || [])[0] || '')}</span>${x.genre ? `<span class="g">${esc(x.genre)}</span>` : ''}</div>`
    body = `${sugLoading ? '<p class="muted small"><span class="spinner"></span> Je choisis des titres à te proposer… tu peux déjà en chercher un.</p>' : ''}<div class="seed-grid">${[...extra, ...sug].map(x => card(x, sel.some(y => y.id === x.id))).join('')}</div>
      <div id="seed-groups">${groupsHtml()}</div>
      <button class="btn block" style="margin-top:14px" onclick="moreSuggestions()">${ic('refresh')}Autres titres <span class="muted small">(garde ceux cochés)</span></button>
      <div class="search" style="margin-top:14px">${ic('search')}<input type="search" id="seed-q" placeholder="Un autre titre…" oninput="seedSearch()"></div>
      <div id="seed-res"></div>`
    setTimeout(() => loadPreviews([...extra, ...sug].map(x => x.id)), 0)
    refreshGroups()
  } else if (q.dimension === 'avoid') {
    hint = 'Aucun = rien à éviter. Seulement pour aujourd\'hui.'
    body = `<div class="chips">${(S.questions.families || []).map(o => chip((cur || []).includes(o.value), `pick('avoid','${o.value}',true)`, o.label)).join('')}</div>`
  } else {
    hint = {
      time: 'La durée de tes playlists du jour.',
      discovery: 'La part de titres que tu ne connais pas encore.',
    }[q.dimension] || ''
    body = `<div class="chips">${q.options.map(o => chip(isOn(o.value), `pick('${q.dimension}','${o.value}',${q.multi})`, o.label)).join('')}</div>`
  }
  el.innerHTML = `<div class="qwrap">${top}<div class="${anim}"><h1>${esc(q.text)}</h1>${hint ? `<p class="hint">${hint}</p>` : '<div style="height:12px"></div>'}<div class="qbody">${body}</div></div>
    <div class="qfoot">${S.qIndex > 0 ? `<button class="btn round" onclick="prevQ()" aria-label="Retour">${ic('back')}</button>` : ''}
      <button class="btn primary" onclick="nextQ()">Suivant</button></div></div>`
  S.qDir = 0
}
function prevQ() { stopPreview(); S.qIndex--; S.qDir = -1; renderQuestion(); window.scrollTo(0, 0) }
function quitQuestions(render = true) { stopPreview(); S.inQuestions = false; document.body.classList.remove('focus-mode'); if (render) renderToday() }
function addIdea(t) { const f = $('free'); f.value = (f.value.trim() ? f.value.trim() + ', ' : '') + t.charAt(0).toLowerCase() + t.slice(1); f.focus() }

function pick(dim, val, multi) {
  if (multi) {
    const arr = S.answers[dim] || []
    S.answers[dim] = arr.includes(val) ? arr.filter(x => x !== val) : [...arr, val]
  } else S.answers[dim] = val
  S.qDir = 0
  const y = window.scrollY
  renderQuestion()
  window.scrollTo(0, y)
}

// Renouveler les titres proposés non cochés (ceux déjà montrés ne reviennent pas)
async function moreSuggestions() {
  const sel = S.answers.sounds || []
  const sug = S.questions.suggestions || []
  S.sugSeen = [...new Set([...(S.sugSeen || []), ...sug.map(x => x.id)])]
  S.sugRound = (S.sugRound || 0) + 1
  const kept = sug.filter(x => sel.some(y => y.id === x.id))
  try {
    const fresh = await api(`/api/today/suggestions?n=${Math.max(1, 9 - kept.length)}&round=${S.sugRound}&exclude=${S.sugSeen.join(',')}&keep=${sel.map(x => x.id).join(',')}`)
    if (!fresh.length) { toast('Plus d\'autre titre à proposer'); return }
    S.questions.suggestions = [...kept, ...fresh]
    S.qDir = 0
    renderQuestion()
  } catch (e) { toast(e.message, true) }
}

function pickSound(x) {
  if (typeof x === 'string') x = JSON.parse(x)
  const sel = S.answers.sounds || []
  if (sel.some(y => y.id === x.id)) S.answers.sounds = sel.filter(y => y.id !== x.id)
  else {
    S.answers.sounds = [...sel, x]
    if (S.answers.sounds.length > 4) { S.answers.sounds.shift(); toast('4 playlists maximum') }
  }
  const y = window.scrollY
  S.qDir = 0
  renderQuestion()
  window.scrollTo(0, y)
}

// Regroupement des titres cochés, montré avant de composer (5.52) : ceux
// qui partageront une playlist, séparables d'un geste
let _gt
function groupsKey() { return (S.answers.sounds || []).map(x => x.id + (x.apart ? '!' : '')).join(',') }
function refreshGroups() {
  const key = groupsKey()
  if ((S.answers.sounds || []).length < 2) { S.seedGroups = null; paintGroups(); return }
  if (S.seedGroups?.key === key) return
  clearTimeout(_gt)
  _gt = setTimeout(async () => {
    try {
      const g = await api('/api/today/groups', { method: 'POST', body: { sounds: (S.answers.sounds || []).map(x => ({ id: x.id, apart: !!x.apart })) } })
      if (groupsKey() !== key) return
      S.seedGroups = { key, groups: g }
      paintGroups()
    } catch (e) { /* l'aperçu est un plus : la génération regroupe de toute façon */ }
  }, 300)
}
function groupsHtml() {
  const sel = S.answers.sounds || []
  const g = S.seedGroups?.key === groupsKey() ? S.seedGroups.groups : null
  if (!g || sel.length < 2) return ''
  const name = (id) => esc(sel.find(x => x.id === id)?.label || '?')
  const together = g.filter(x => x.ids.length > 1)
  const apart = sel.some(x => x.apart)
  if (!together.length && !apart) return `<p class="muted small" style="margin-top:12px">${sel.length} playlists : chaque titre aura la sienne.</p>`
  return `<div class="card" style="margin-top:12px;padding:12px 14px">${together.map((x, i) => `<div class="row between">
      <span class="small">Une seule playlist pour ${x.ids.map(name).join(' + ')}</span>
      <button class="btn small" onclick="splitGroup(${i})">Séparer</button></div>`).join('')}
    ${apart ? `<div class="row between"${together.length ? ' style="margin-top:8px"' : ''}>
      <span class="small muted">Titres séparés à la main</span><button class="btn small" onclick="unsplitGroups()">Laisser regrouper</button></div>` : ''}</div>`
}
function paintGroups() { const box = $('seed-groups'); if (box) box.innerHTML = groupsHtml() }
function splitGroup(i) {
  const g = (S.seedGroups?.groups || []).filter(x => x.ids.length > 1)[i]
  if (!g) return
  for (const x of S.answers.sounds || []) if (g.ids.includes(x.id)) x.apart = true
  refreshGroups()
}
function unsplitGroups() {
  for (const x of S.answers.sounds || []) delete x.apart
  refreshGroups()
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
      const tr = await api(`/api/search?kind=track&q=${encodeURIComponent(q)}`)
      S.seedRes = tr.slice(0, 8).map(t => ({ id: t.id, label: `${t.name} — ${(t.artists || [])[0] || ''}`, sub: t.album || '', cover: t.cover, name: t.name, artists: t.artists || [] }))
      if (!$('seed-res')) return
      $('seed-res').innerHTML = S.seedRes.map((r, i) => `<div class="track" onclick="pickSeed(${i})">${cover(r.cover)}<div class="grow"><div class="tt">${esc(r.label)}</div><div class="ta">${esc(r.sub)}</div></div></div>`).join('') || '<p class="muted small">Rien trouvé dans ta bibliothèque.</p>'
    } catch (e) { toast(e.message, true) }
  }, 250)
}
function pickSeed(i) {
  const r = S.seedRes[i]
  if (!(S.answers.sounds || []).some(y => y.id === r.id)) pickSound({ id: r.id, label: r.name || r.label, cover: r.cover || '', artists: r.artists || [], genre: '' })
}

function nextQ() {
  stopPreview()
  const q = S.questions.questions[S.qIndex]
  if (q.dimension === 'sounds' && !(S.answers.sounds || []).length) { toast('Choisis au moins un titre'); return }
  S.qIndex++; S.qDir = 1; renderQuestion(); window.scrollTo(0, 0)
}

// ── génération ───────────────────────────────────────────────────────────
async function generate(mode, context = null) {
  try {
    if (mode === 'auto' && S.questions && S.questions.suggestions == null) await loadSuggestions()
    const body = { day: today(), mode, context }
    if (mode === 'guided') body.answers = S.answers
    const sumCtx = (S.status?.generation?.summary?.playlists || []).map(p => p.context)
    const sounds = mode === 'guided' ? (S.answers.sounds || []) : mode === 'auto' ? (S.questions?.suggestions || []).slice(0, 2) : []
    const sumPl = S.status?.generation?.summary?.playlists || []
    S.genCtx = context ? [context] : sounds.length ? sounds.map((_, i) => 'sound' + (i + 1)) : sumCtx
    S.genCovers = context ? [sumPl.find(p => p.context === context)?.cover || ''] : sounds.length ? sounds.map(x => x.cover || '') : sumPl.map(p => p.cover || '')
    let j
    // Un redémarrage du serveur (mise en ligne) tue la tâche : on la relance
    // une fois toute seule (la génération est reprenable)
    for (let attempt = 0; attempt < 2; attempt++) {
      const { job_id } = await api('/api/generate', { method: 'POST', body })
      S.genJob = { id: job_id, message: attempt ? 'Le serveur a redémarré, je reprends…' : 'C\'est parti…' }
      if (S.screen !== 'today') go('today'); else renderToday()
      if (!attempt) window.scrollTo(0, 0)
      j = await pollJob(job_id, (j) => { if (!S.genJob) return; S.genJob = { ...j, id: job_id }; if (S.screen === 'today') renderGenerating() })
      if (!S.genJob || !j.interrupted) break
    }
    if (!S.genJob) return  // annulée
    S.genJob = null
    document.body.classList.remove('focus-mode')
    if (j.status === 'error') toast(j.error || 'Erreur de génération', true)
    else if (j.status === 'cancelled') toast('Génération annulée')
    else if (j.result?.errors?.length) j.result.errors.forEach(e => toast(e, true))
    await refreshStatus()
    renderToday()
  } catch (e) { S.genJob = null; document.body.classList.remove('focus-mode'); toast(e.message, true); renderToday() }
}
async function cancelGen() {
  const id = S.genJob?.id
  S.genJob = null
  document.body.classList.remove('focus-mode')
  try { if (id) await api(`/api/jobs/${id}`, { method: 'DELETE' }) } catch {}
  toast('Génération annulée')
  await refreshStatus().catch(() => {})
  renderToday()
}

// Étapes déduites du message de la tâche
const GEN_STEPS = [['Ta bibliothèque', /^Je lis|Chargement|se rapporte/], ['Composition', /Composition|Je cherche|Je vérifie que|découvertes/], ['Tes règles', /règles|un nom/], ['Envoi vers Spotify', /Synchronisation|Rangement/]]
function renderGenerating() {
  const msg = S.genJob?.message || '…'
  // Jamais de retour en arrière (5.57) : les playlists avancent chacune à
  // leur rythme et leurs messages se croisent
  const job = S.genJob?.id || ''
  if (S.genStepJob !== job) { S.genStepJob = job; S.genStep = 0 }
  const found = GEN_STEPS.findIndex(([, re]) => re.test(msg))
  const cur = S.genStep = Math.max(S.genStep || 0, found)
  const ctxs = (S.genCtx || []).slice(0, 3)
  const deal = ctxs.length === 1 ? ['deal-c'] : ctxs.length === 2 ? ['deal-l', 'deal-r'] : ['deal-l', 'deal-c', 'deal-r']
  const stage = $('gen-stage')
  if (!stage) {
    $('screen-today').innerHTML = `<div class="wait"><div class="stage" id="gen-stage"><div class="grooves"><i></i><i></i><i></i><i></i></div>
      ${ctxs.map((c, i) => mcover(c, 'deal ' + deal[i], '', (S.genCovers || [])[i] || '')).join('')}</div><div id="gen-info"></div></div>`
  }
  $('gen-info').innerHTML = `<div class="label">Composition · étape ${cur + 1} sur ${GEN_STEPS.length}</div>
    <h1>${esc(msg)}</h1>
    <div class="progress" style="--p:${Math.round(100 * (cur + 0.5) / GEN_STEPS.length)}%"><i></i></div>
    <div class="steps">${GEN_STEPS.map(([l], i) => `<div class="${i === cur ? 'cur' : ''}">${i < cur ? `<span class="dotc done">${ic('check')}</span>` : i === cur ? '<span class="spinner"></span>' : '<span class="dotc"></span>'}<span>${l}${i < cur ? ' · prêt' : ''}</span></div>`).join('')}</div>
    <div class="foot"><p>Tu peux quitter l'écran ou verrouiller ton téléphone, je continue.</p><button class="btn outline" onclick="cancelGen()">Annuler</button></div>`
}

// Genres réellement présents (part de la durée)
function famLine(fams) {
  if (!fams?.length) return ''
  return `<div class="fam-line">Genres : ${fams.map(f => `${esc(f.label)} ${Math.round(100 * f.share)} %`).join(' · ')}</div>`
}

async function renderTodayPlaylists() {
  const box = $('today-playlists')
  const gen = S.status.generation
  const sum = gen.summary || {}
  let pls = []
  try { pls = await api(`/api/playlists?day=${today()}`) } catch (e) { toast(e.message, true) }
  if (!$('today-playlists')) return
  const n = pls.length
  const title = $('today-title')
  if (title) title.textContent = n ? `Tes ${n > 1 ? n + ' ' : ''}playlist${n > 1 ? 's sont prêtes' : ' est prête'}.` : 'Rien de prêt pour l\'instant.'
  if (sum.free_summary && $('today-understood')) $('today-understood').innerHTML = `<div class="understood">${ic('sparkle')}<span>J'ai compris : « ${esc(sum.free_summary)} »</span></div>`
  const extra = []
  ;(sum.unplaced_musts || []).forEach(m => extra.push(`<div class="small muted row">${ic('star')}<span>${esc(m.label)} ne ressemblait à aucun de tes points de départ du jour : il reviendra dans une playlist qui lui va.</span></div>`))
  ;(sum.errors || []).forEach(e => extra.push(`<div class="err">${esc(e)}</div>`))
  box.innerHTML = pls.map((p, i) => {
    const nRem = (p.rules?.removed || []).length
    const lines = [
      p.from?.note ? `<div>${ic('chat')}<span>« ${esc(p.from.note)} »</span></div>` : '',
      p.from ? `<div>${ic('wand')}<span>${p.moment_label ? esc(p.moment_label) + ' · ' : ''}${/^sound/.test(p.context) ? (p.moment_label ? 'autour de ' : 'Autour de ') + (p.from.labels || [p.from.label]).map(l => `« ${esc(l)} »`).join(' et ') : `À partir de « ${esc(p.from.label)} »`}</span></div>` : '',
      p.rules?.rules ? `<div><span class="ok">${ic('shield')}</span><span>Règles respectées${nRem ? ` · ${nRem} titre${nRem > 1 ? 's' : ''} remplacé${nRem > 1 ? 's' : ''}` : ''}</span></div>` : '',
      (p.musts || []).length ? `<div><span class="star">${ic('starFill')}</span><span>${p.musts.map(m => esc(m.label)).join(', ')}</span></div>` : '',
      ...(p.warnings || []).map(w => `<div class="warn">${ic('warn')}<span>${esc(w)}</span></div>`),
    ].filter(Boolean)
    return `<div class="card pl rise" style="--i:${Math.min(i, 5)}">
      <div class="head" onclick="showPlaylist('${p.spotify_id}')">${plCover(p)}
        <div class="grow"><div class="name">${esc(p.name.split(' — ')[0])}</div>
          <div class="meta">${mins(p.duration_ms)} min · ${p.count} titres${p.theme_label ? ' · ' + esc(p.theme_label) : ''}</div></div></div>
      ${mixPhrase(p.mix)}
      ${lines.length ? `<div class="lines">${lines.join('')}</div>` : ''}
      <div class="actions">
        <a class="btn play" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener" aria-label="Écouter sur Spotify">${ic('play')}</a>
        <button class="btn outline" onclick="showPlaylist('${p.spotify_id}')">Voir les titres</button>
        <button class="btn icon push" onclick="regen('${p.context}')" aria-label="Refaire cette playlist">${ic('refresh')}</button>
      </div>
    </div>`
  }).join('') + (extra.length ? `<div class="card stack">${extra.join('')}</div>` : '') + `
    <div class="row" style="margin-top:4px">
      <button class="btn grow" onclick="startQuestions()">${ic('chat')}Mes réponses</button>
      <button class="btn grow" onclick="regenAll()">${ic('refresh')}Tout refaire</button>
    </div>`
}

async function regen(ctx) { if (await ask('Refaire cette playlist ?', 'Son contenu est remplacé par une nouvelle sélection, avec les mêmes réponses.', { ok: 'Refaire', icon: 'refresh' })) generate('again', ctx) }
async function regenAll() { if (await ask('Tout refaire ?', 'Toutes les playlists du jour sont recomposées avec les mêmes réponses.', { ok: 'Tout refaire', icon: 'refresh' })) generate('again') }

async function showPlaylist(id, scroll = 0) {
  stopPreview()
  openSheet(`<div class="pl-hero"><div class="skel" style="width:200px;height:200px"></div></div>${skeleton(5)}`)
  try {
    const all = await api(`/api/playlists?id=${encodeURIComponent(id)}&detail=1`)
    const p = all.find(x => x.spotify_id === id)
    if (!p) return closeSheet()
    const removed = p.rules?.removed || []
    const nRem = removed.length
    const rules = p.rules?.rules ? `<div class="rules">${ic('shield')}<span>Règles respectées${nRem ? ` · ${nRem} titre${nRem > 1 ? 's' : ''} remplacé${nRem > 1 ? 's' : ''}` : ''}</span></div>` : ''
    openSheet(`<div class="pl-hero">${plCover(p)}</div>
      <div class="pl-title"><h1>${esc(p.name.split(' — ')[0])}</h1>
        <div class="sub">${p.from ? `${/^sound/.test(p.context) ? 'Autour de ' + (p.from.labels || [p.from.label]).map(l => `« ${esc(l)} »`).join(' et ') : `À partir de « ${esc(p.from.label)} »`} · ` : ''}<span class="mono">${mins(p.duration_ms)} min · ${p.count} titres</span></div></div>
      <div class="pl-bar">
        ${p.kept ? `<button class="btn icon" onclick="closeSheet();setTimeout(()=>openCreate(null,'${p.spotify_id}',${JSON.stringify(p.settings || {}).replace(/"/g, '&quot;')}),250)" aria-label="Régler et recomposer">${ic('sliders')}</button>
          <button class="btn icon" onclick="deleteMine('${p.spotify_id}')" aria-label="Supprimer">${ic('trash')}</button>`
        : `<button class="btn icon" onclick="closeSheet();regen('${p.context}')" aria-label="Refaire cette playlist">${ic('refresh')}</button>`}
        <button class="btn icon" onclick="$('pl-search').classList.toggle('hidden');$('pl-q').focus()" aria-label="Chercher dans la playlist">${ic('search')}</button>
        <button class="btn pill-btn" onclick="openDuel('${p.spotify_id}')" aria-label="Affiner par duels">${ic('sparkle')}Affiner</button>
        <a class="btn play lg" href="https://open.spotify.com/playlist/${p.spotify_id}" target="_blank" rel="noopener" aria-label="Écouter sur Spotify">${ic('play')}</a>
      </div>
      ${p.understood?.length ? `<div class="understood">${ic('chat')}<span>J'ai compris : ${p.understood.map(u => `<b>${esc(u)}</b>`).join(' · ')}${p.kept ? ` <button class="linkish" onclick="closeSheet();setTimeout(()=>openCreate(null,'${p.spotify_id}',${JSON.stringify(p.settings || {}).replace(/"/g, '&quot;')}),250)">corriger</button>` : ''}</span></div>` : ''}
      ${(p.warnings || []).map(w => `<div class="info">${ic('info')}<span>${esc(w)}</span></div>`).join('')}
      ${mixCard(p, rules)}
      ${famLine(p.families)}
      ${removed.length ? `<div class="info">${ic('shield')}<span>Retirés car contraires à tes règles : ${removed.map(r => `<b>${esc(r.name)}</b> (${esc(r.artist)}) : ${esc(r.why)}`).join(' · ')}</span></div>` : ''}
      <div class="search hidden" id="pl-search" style="margin-top:14px">${ic('search')}<input type="search" id="pl-q" placeholder="Chercher dans la playlist…" oninput="plFilter()"></div>
      <div id="pl-tracks" style="margin-top:8px">${p.tracks.map(t => trackRow(t, true)).join('')}</div>
      <p class="small faint" style="margin-top:10px">${ic('moreV')} sur un titre : le retirer d'ici, pour aujourd'hui ou pour de bon. Il est remplacé aussitôt.</p>`, ctxTint(p.context))
    S.pl = { id, context: p.context }
    S.sheetPl = id
    if (scroll) $('sheet-body').scrollTop = scroll
  } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`) }
}

function trackRow(t, editable = false) {
  const why = (t.why || [])[0]
  const w = why ? String(why).replace(/^[^\p{L}\p{N}]+/u, '') : ''
  const star = (t.why || []).some(x => /Indispensable/.test(x))
  return `<div class="track-wrap" data-id="${t.id}"><div class="track" onclick="showTrack('${t.id}')">
    ${cover(t.cover)}
    <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${t.cat ? `<span class="dot" style="--dot:${mixDot(t.cat)}"></span>` : ''}${esc((t.artists || []).join(', '))}${w ? ` · ${esc(w)}` : ''}</div></div>
    ${star ? `<span class="lead-ic">${ic('starFill')}</span>` : ''}
    ${editable ? `<button class="btn icon" onclick="event.stopPropagation();plActions('${t.id}')" aria-label="Retirer ce titre">${ic('moreV')}</button>` : ''}
  </div><div class="pl-actions hidden"></div></div>`
}

// Retirer un titre depuis la playlist (remplacé aussitôt par le suivant)
const PL_ACTIONS = [
  ['here_excluded', 'Pas ici', "Tu l'aimes, mais pas dans cette playlist : il n'y revient pas, même si tu la refais. Rien ne change ailleurs."],
  ['today', "Pas aujourd'hui", "Écarté pour la journée, rien d'autre ne change."],
  ['never', 'Plus jamais', 'Passe en « Pas pour moi ».'],
]
function plActions(tid) {
  const box = document.querySelector(`#pl-tracks .track-wrap[data-id="${tid}"] .pl-actions`)
  if (!box) return
  document.querySelectorAll('#pl-tracks .pl-actions').forEach(b => { if (b !== box) b.classList.add('hidden') })
  box.innerHTML = PL_ACTIONS.map(([m, l, d]) => `<button class="chip ${m === 'never' ? 'danger' : ''}" title="${esc(d)}" onclick="plRemove('${tid}','${m}',this)">${l}</button>`).join('')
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
// ── duels « lequel va mieux ici ? » (5.22) ─────────────────────────────────
async function openDuel(sid) {
  stopPreview()
  S.duel = { sid, n: S.duel?.sid === sid ? S.duel.n : 0 }
  openSheet(`<h2>Lequel va mieux ici ?</h2><p class="small muted">Écoute les deux extraits, touche celui qui a sa place dans cette playlist.</p>${skeleton(2, 'card')}`)
  let d
  try { d = await api(`/api/playlists/${sid}/duel`) } catch (e) { openSheet(`<p class="err">${esc(e.message)}</p>`); return }
  if (!d.pair) {
    openSheet(`<h2>Rien de plus à comparer</h2><p class="small muted">Cette playlist est déjà affinée.</p>
      <button class="btn primary block" style="margin-top:16px" onclick="showPlaylist('${sid}')">Revenir à la playlist</button>`)
    return
  }
  S.duel.pair = d.pair
  const card = (t, i) => `<button class="duel-card" onclick="pickDuel(${i})">${cover(t.cover)}
      <span class="tt">${esc(t.name)}</span><span class="ta">${esc((t.artists || []).join(', '))}</span>
      <span class="pvw" onclick="event.stopPropagation()">${pvButton(t.id, 'btn round pv')}</span></button>`
  openSheet(`<h2>Lequel va mieux ici ?</h2>
    <p class="small muted">Écoute les deux extraits, touche celui qui a sa place dans cette playlist. Le choix compte aussi pour les prochaines playlists autour du même titre.</p>
    <div class="duel">${d.pair.map(card).join('<span class="duel-vs">ou</span>')}</div>
    <div class="row" style="gap:10px;margin-top:16px">
      <button class="btn grow" onclick="pickDuel(-1)">Aucun des deux</button>
      <button class="btn grow" onclick="stopPreview();showPlaylist('${sid}')">J'ai fini</button></div>
    ${S.duel.n ? `<p class="small faint" style="margin-top:12px"><span class="mono">${S.duel.n}</span> duel${S.duel.n > 1 ? 's' : ''} cette fois</p>` : ''}`)
  loadPreviews(d.pair.map(t => t.id))
}

async function pickDuel(i) {
  stopPreview()
  const pair = S.duel.pair
  const inside = pair.find(t => t.side === 'inside').id, outside = pair.find(t => t.side === 'outside').id
  const choice = i < 0 ? 'none' : pair[i].side
  try {
    const r = await api(`/api/playlists/${S.duel.sid}/duel`, { method: 'POST', body: { inside, outside, choice } })
    S.duel.n++
    if (r.changed) toast(r.track ? `« ${r.track.name} » entre dans la playlist` : 'Retiré de la playlist')
    if (S.screen === 'today' && $('today-playlists')) renderTodayPlaylists()
    openDuel(S.duel.sid)
  } catch (e) { toast(e.message, true) }
}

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
    <div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn small" onclick="propLoad('album')">L'album</button><button class="btn small" onclick="propLoad('artist')">L'artiste</button><button class="linkish" onclick="S.lastEdit=null;drawTrack()">Non merci</button></div>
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
  if (_pvId !== id) stopPreview()
  if (!keepScroll && S.sheetPl && !$('sheet').classList.contains('hidden')) {
    S.sheetBack = { pl: S.sheetPl, scroll: $('sheet-body').scrollTop }
  }
  if (!keepScroll) {
    openSheet(`<div class="th"><div class="skel" style="width:76px;height:76px;border-radius:8px"></div><div class="grow">${skeleton(1)}</div></div>${skeleton(4)}`)
    S.lastEdit = null; S.traitOpen = null; S.trackTab = S.trackTab || 'ctx'; S.moreOpen = false
  }
  try {
    const [t, v] = await Promise.all([api(`/api/track/${id}`), getVocab()])
    // Fiche fermée ou autre titre ouvert entre-temps : on n'écrase rien
    if (keepScroll && (S.track?.id !== id || $('sheet').classList.contains('hidden'))) return
    if (!keepScroll && $('sheet').classList.contains('hidden')) return
    S.track = t
    drawTrack(keepScroll)
    coverTint(t.cover).then(c => { if (S.track?.id === id) setTint(c) })
  } catch (e) { if (!keepScroll) openSheet(`<p class="err">${esc(e.message)}</p>`); else toast(e.message, true) }
}

// Relit la fiche sans spinner (après une modification déjà affichée)
const quietTrack = (id) => showTrack(id, true)

const CTX_GRID = ['focus', 'drive', 'workout', 'chill', 'social', 'party', 'morning']
const LEVEL_WORD = { ideal: 'Idéal', ok: 'Possible', no: 'Exclu' }
function drawTrack(keepScroll = true) {
  const prevScroll = $('sheet-body').scrollTop
  const t = S.track, v = S.vocab, id = t.id
  const f = t.features || {}
  const st = t.statuses || {}
  const n = (t.plays || []).length
  const origin = t.liked ? `${ic('heartFill')}<span>Liké le ${dateFr(t.added_at, { day: 'numeric', month: 'short', year: new Date(t.added_at).getFullYear() === new Date().getFullYear() ? undefined : 'numeric' })}${n ? ` · ${n} écoute${n > 1 ? 's' : ''}` : ''}</span>`
    : t.discovery ? `${ic('sparkle')}<span>Découverte${t.discovery.reason ? ' · ' + esc(t.discovery.reason) : ''}</span>` : `<span>Hors de ta bibliothèque${n ? ` · ${n} écoute${n > 1 ? 's' : ''}` : ''}</span>`
  const scopes = [['track', id, t.name, 'Titre'], ['album', t.album_id, t.album, 'Album'], ['artist', t.artist_ids?.[0], t.artists?.[0], 'Artiste']]
  const tiles = scopes.filter(([, iid]) => iid).map(([sc, iid, lbl, word]) => {
    const s = st[sc] || 'normal'
    return `<button class="tap" onclick="pickStatus('${sc}','${iid}',${jsAttr(lbl)},'${id}')" aria-label="${word} : ${STATUS_WORD[s]}"><span class="label">${word}</span><span class="v st-${s}">${STATUS_WORD[s]}</span></button>`
  }).join('')
  const tab = S.trackTab || 'ctx'
  if (t.audio) loadPreviews([id])
  const more = S.moreOpen ? `<div class="t-more">
      ${t.features ? `<button class="btn block" onclick="openRadio({id:'${id}',label:${jsAttr(t.name)},cover:${jsAttr(t.cover || '')},ex:${jsAttr(JSON.stringify((t.contexts || []).filter(c => c.level === 'no').map(c => c.id)))}})">${ic('radio')}Radio à partir de ce titre</button>` : ''}
      ${t.features ? `<button class="btn block" onclick="seedPlaylist('${id}',${jsAttr(t.name + ' — ' + (t.artists[0] || ''))})">${ic('wand')}Une playlist du jour à partir de ce titre</button>` : ''}
      ${t.audio ? pvButton(id, 'btn block pv', "Écouter l'extrait (30 s)") : ''}
    </div>` : ''
  let pane = ''
  if (tab === 'ctx') {
    const ctxs = Object.fromEntries((t.contexts || []).map(c => [c.id, c]))
    const cells = CTX_GRID.filter(c => ctxs[c]).map(c => {
      const x = ctxs[c]
      return `<button class="ctx-cell ${x.level} ${x.human ? 'human' : ''}" style="${ctxVars(c)}" onclick="cycleCtx('${id}','${c}')">
        <span class="sq"></span><span class="grow"><span class="nm">${esc(CTX_FR[c] || x.label)}</span><span class="lv">${LEVEL_WORD[x.level]}${x.human ? '' : ' · IA'}</span></span></button>`
    }).join('')
    const human = (t.contexts || []).filter(c => c.human)
    pane = cells ? `<div class="ctx-grid">${cells}${human.length ? `<button class="ctx-cell reset" onclick="resetCtx('${id}',${jsAttr(human.map(c => c.id).join(','))})">${ic('sparkle')}Tout à l'IA</button>` : ''}</div>
      <p class="note">Touche un moment pour passer d'Idéal à Possible, Exclu, puis Auto (l'avis de l'IA). Ta correction prime toujours.</p>` : '<p class="muted small">Pas encore analysé.</p>'
  } else if (tab === 'profile') {
    const fam = f.family
    const gauge = (k, label, word, m, scaleN, scaleV, wide = false) => {
      const mine = m && m.source !== 'ai' && m.source !== 'audio'
      return `<button class="gauge ${wide ? 'wide' : ''} ${S.traitOpen === k ? 'open' : ''}" onclick="toggleTrait('${k}')"><span class="k"><span>${label}</span>${mine ? '<span class="mine">toi</span>' : m?.source === 'audio' ? '<span class="mine audio">entendu</span>' : ''}</span>
        <span class="v">${word}</span>${scaleN ? `<span class="scale">${Array.from({ length: scaleN }, (_, j) => `<i class="${j < scaleV ? 'on' : ''}"></i>`).join('')}</span>` : ''}</button>`
    }
    const famWord = fam ? `${esc(v.family_fr[fam.value] || fam.value)}${f.subgenre?.value && f.subgenre.value.toLowerCase() !== fam.value && f.subgenre.value.toLowerCase() !== (v.family_fr[fam.value] || '').toLowerCase() ? ` <small>${esc(f.subgenre.value)}</small>` : ''}` : ''
    const cells = TRAITS.filter(tr => f[tr.k] && f[tr.k].value !== null && f[tr.k].value !== undefined).map(tr => {
      const m = f[tr.k], i = tr.vals.findIndex(x => String(x) === String(m.value))
      return gauge(tr.k, tr.label, esc(tr.words[i] ?? m.value), m, tr.scale ? tr.vals.length : 0, i + 1)
    })
    let chooser = ''
    const ok = S.traitOpen
    if (ok === 'family' && fam) {
      chooser = `<div class="chooser"><div class="chips">${v.families.map(x => `<button class="chip ${x === fam.value ? 'on' : ''}" onclick="setFeature('${id}','family','${x}')">${esc(v.family_fr[x] || x)}</button>`).join('')}</div>
        ${fam.source !== 'ai' ? `<button class="linkish" onclick="resetFeature('${id}','family')">Revenir à l'avis de l'IA</button>` : ''}</div>`
    } else if (ok) {
      const tr = TRAITS.find(x => x.k === ok), m = f[ok]
      if (tr && m) {
        const word = (x) => { const j = tr.vals.findIndex(y => String(y) === String(x)); return tr.words[j] ?? x }
        const heard = m.audio_value !== undefined && m.audio_value !== null
        chooser = `<div class="chooser">${heard ? `<div class="both">IA : ${esc(word(m.ai_value))} · écoute : ${esc(word(m.audio_value))}</div>` : ''}
          <div class="chips">${tr.vals.map((x, j) => `<button class="chip ${String(x) === String(m.value) ? 'on' : ''}" onclick="setFeature('${id}','${tr.k}',${JSON.stringify(x).replace(/"/g, '&quot;')})">${tr.words[j]}</button>`).join('')}</div>
          ${m.source !== 'ai' && m.source !== 'audio' ? `<button class="linkish" onclick="resetFeature('${id}','${tr.k}')">Revenir à l'avis de l'IA</button>` : ''}</div>`
      }
    }
    // Le sélecteur s'ouvre juste sous la ligne de la jauge touchée
    const items = [...(fam ? [['family', gauge('family', 'Genre', famWord, fam, 0, 0, true), true]] : []),
      ...TRAITS.filter(tr => f[tr.k] && f[tr.k].value != null).map((tr, i) => [tr.k, cells[i], false])]
    let html = '', row = []
    const flush = () => { html += row.map(x => x[1]).join(''); if (chooser && row.some(x => x[0] === ok)) html += `<div style="grid-column:1/-1">${chooser}</div>`; row = [] }
    items.forEach(it => { if (it[2]) { flush(); row = [it]; flush() } else { row.push(it); if (row.length === 2) flush() } })
    flush()
    const all = items
    const moods = (f.moods?.value || []).filter(m => MOODS[m])
    pane = all.length ? `<div class="gauges">${html}</div>
      ${moods.length ? `<div class="moods"><span class="label">Ambiance</span>${moods.map(m => `<button class="chip static" onclick="moodInfo('${m}')">${MOODS[m][0]}</button>`).join('')}</div><div id="mood-info" class="info hidden"></div>` : ''}
      <p class="note">${t.audio ? "Estimé par l'IA et par l'écoute d'un extrait de 30 s : « entendu » = l'écoute a décidé, parce que l'IA connaît mal le titre." : "Estimé par l'IA."} Touche une jauge pour corriger : ton avis prime toujours.</p>` : '<p class="muted small">Pas encore analysé.</p>'
  } else {
    pane = `<div class="hist"><p>${historyLine(t)}</p></div>`
  }
  openSheet(`${S.sheetBack ? `<button class="back-pill" onclick="dismissSheet()">${ic('back')}La playlist</button>` : ''}
    <div class="th">${t.cover ? `<img class="cover" src="${esc(t.cover)}" alt="">` : `<div class="cover">${ic('note')}</div>`}
      <div class="grow"><h1>${esc(t.name)}</h1><div class="by"><b>${esc(t.artists.join(', '))}</b>${t.album ? ' · ' + esc(t.album) : ''}</div><div class="origin">${origin}</div>${t.others_reviewed ? `<div class="others">${ic('badge')}Déjà vérifiée par ${t.others_reviewed > 1 ? t.others_reviewed + ' autres personnes' : 'une autre personne'}</div>` : ''}</div></div>
    <div class="t-actions">
      <a class="btn spotify" href="https://open.spotify.com/track/${id}" target="_blank" rel="noopener">${ic('play')}Écouter sur Spotify</a>
      ${t.liked || t.discovery ? `<button class="btn round outline ${t.reviewed ? 'on' : ''}" onclick="setReviewed('${id}',${!t.reviewed})" aria-pressed="${!!t.reviewed}" aria-label="${t.reviewed ? 'Fiche vérifiée (retirer)' : 'Marquer la fiche comme vérifiée'}">${ic('badge')}</button>` : ''}
      <button class="btn round outline" onclick="S.moreOpen=!S.moreOpen;drawTrack()" aria-label="Plus d'actions" aria-expanded="${!!S.moreOpen}">${ic('more')}</button>
    </div>
    ${more}
    ${t.blocked ? `<div class="warn" style="margin-top:12px">${ic('ban')}Jamais proposé : tu l'as marqué « Pas pour moi ».</div>` : ''}
    <div class="tiles3">${tiles}</div>
    ${propBar(t)}
    <div class="segmented" role="tablist">${[['ctx', 'Convient pour'], ['profile', 'Profil'], ['hist', 'Historique']].map(([k, l]) => `<button role="tab" aria-selected="${tab === k}" class="${tab === k ? 'on' : ''}" onclick="trackTab('${k}')">${l}</button>`).join('')}</div>
    <div class="pane" ${keepScroll ? 'style="animation:none"' : ''}>${pane}</div>`, $('sheet').style.getPropertyValue('--tint') || null)
  if (keepScroll) $('sheet-body').scrollTop = prevScroll
}
function trackTab(k) { S.trackTab = k; S.traitOpen = null; drawTrack(); const p = document.querySelector('#sheet .pane'); if (p) { p.style.animation = 'none'; void p.offsetWidth; p.style.animation = '' } }
// Idéal → Possible → Exclu → Auto (avis de l'IA)
function cycleCtx(id, ctx) {
  const c = (S.track.contexts || []).find(x => x.id === ctx)
  if (!c) return
  const next = !c.human ? 3 : c.level === 'ideal' ? 2 : c.level === 'ok' ? 0 : null
  setCtx(id, ctx, next)
}

// Ajoute le titre à l'intention du jour : la playlist qui lui va le mieux est
// refaite en partant de lui (ou la journée démarre, si rien n'est encore généré)
function seedPlaylist(id, label) {
  const t = S.track && S.track.id === id ? S.track : {}
  closeSheet()
  setTimeout(() => openCreate({ id, label, name: t.name || label, artists: t.artists, cover: t.cover }), 250)
}

function moodInfo(m) {
  const el = $('mood-info')
  el.innerHTML = `<b>${MOODS[m][0]}</b> — ${MOODS[m][1]}`
  el.classList.remove('hidden')
}

function toggleTrait(k) {
  S.traitOpen = S.traitOpen === k ? null : k
  drawTrack()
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
    () => { markLibReviewed(id, on); toast(on ? 'Fiche marquée comme vérifiée' : 'Marque retirée', false, () => setReviewed(id, !on)) })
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
  const cov = fromTrack && scope !== 'artist' ? S.track.cover : null
  openSheet(`${fromTrack ? `<button class="back-pill" onclick="showTrack('${back}')">${ic('back')}Fiche du titre</button>` : ''}
    <div class="st-head">${cov ? `<img class="cover" src="${esc(cov)}" alt="">` : ''}<div class="grow"><div class="label">${SCOPE_FR[scope]}</div><h2>${esc(label)}</h2></div></div>
    <div class="levels">${STATUS_ORDER.filter(k => scope !== 'track' || k === (cur || 'normal')
      // Un titre : « À explorer » n'a pas de sens (c'est pour un artiste ou
      // un album) ; « Pas pour moi » sert aux titres que tu n'as pas likés
      // (découvertes proposées), pas à ta bibliothèque (5.31)
      || (k !== 'deepen' && (k !== 'avoid' || (fromTrack && S.track && !S.track.liked)))).map(k => `<button class="level ${k} ${k === (cur || 'normal') ? 'on' : ''}" aria-pressed="${k === (cur || 'normal')}" onclick="setStatus('${scope}','${itemId}','${k}',${jsAttr(label)})">
      <span class="e">${ic(STATUS_ICON[k])}</span><span class="grow"><div class="t">${STATUS_WORD[k]}</div><div class="d">${LEVEL_DESC[k]}</div></span><span class="ck">${ic('check')}</span></button>`).join('')}</div>
    <p class="small muted" style="margin-top:16px">${scope === 'track' ? "Le plus précis l'emporte : titre, puis album, puis artiste." : "S'applique à tous ses titres, sauf ceux que tu as réglés un par un."}</p>
    ${scope !== 'track' ? `<h2>Dans tes likes</h2><div id="item-tracks">${skeleton(3)}</div>` : ''}`, fromTrack ? ($('sheet').style.getPropertyValue('--tint') || null) : null)
  if (scope !== 'track') loadItemTracks(scope, itemId)
}

async function loadItemTracks(scope, id) {
  try {
    const r = await api(`/api/browse?kind=track&${scope}=${encodeURIComponent(id)}`)
    const box = $('item-tracks')
    if (!box) return
    box.innerHTML = r.items.length ? `<div class="list">${r.items.map(libTrackRow).join('')}</div>` : '<p class="muted small">Aucun titre liké.</p>'
  } catch {}
}

async function setStatus(scope, itemId, status, label) {
  const back = S.returnTo
  const prev = S.statusOf[`${scope}:${itemId}`] || (back && S.track?.id === back ? S.track.statuses?.[scope] : null) || 'normal'
  document.querySelectorAll('#sheet .level').forEach(b => { const on = b.classList.contains(status); b.classList.toggle('on', on); b.setAttribute('aria-pressed', on) })
  const done = async () => {
    toast(`${label} : ${STATUS_WORD[status]}`, false, prev !== status ? () => { S.returnTo = back; setStatus(scope, itemId, prev, label) } : null)
    S.statusOf[`${scope}:${itemId}`] = status
    const it = S.lib.items.find(i => i.id === itemId)
    if (it) it.status = status
    if (back && S.track?.id === back) {
      S.track.statuses = { ...(S.track.statuses || {}), [scope]: status }
      if (scope === 'track') S.track.reviewed = true
      setTimeout(() => { if (S.track?.id === back) { drawTrack(false); quietTrack(back) } }, 350)
    } else if (back) setTimeout(() => showTrack(back), 350); else setTimeout(closeSheet, 350)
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
  el.innerHTML = `<h1>Mes goûts</h1>
    <div class="tabs" id="lib-tabs" role="tablist">${LIB_TABS.map(([k, l]) => `<button role="tab" aria-selected="${S.lib.tab === k}" class="${S.lib.tab === k ? 'on' : ''}" onclick="libTab('${k}')">${l}</button>`).join('')}</div>
    <div id="lib-body"></div>`
  renderLibBody()
}

function libTab(k) {
  S.lib = { ...S.lib, tab: k, filter: 'all', q: '', items: [], total: 0 }
  document.querySelectorAll('#lib-tabs button').forEach((b, i) => { const on = LIB_TABS[i][0] === k; b.classList.toggle('on', on); b.setAttribute('aria-selected', on) })
  renderLibBody()
}

function renderLibBody() {
  const box = $('lib-body')
  if (!box) return
  if (S.lib.tab === 'disc') return renderDiscovery(box)
  if (S.lib.tab === 'deep') return renderSuggestions(box)
  if (S.lib.tab === 'judge') return renderJudge(box)
  const k = S.lib.tab
  const filters = [['all', 'Tous'], ['must', 'Indispensables'], ['favorite', "J'adore"], ['deepen', 'À explorer'], ['avoid', 'Pas pour moi']]
  if (k === 'track') filters.splice(1, 0, ['todo', 'À vérifier'], ['reviewed', 'Vérifiés'])
  box.innerHTML = `<div class="search">${ic('search')}<input type="search" id="lib-q" placeholder="Filtrer mes ${TYPE_PLURAL[k]}…" value="${esc(S.lib.q)}" oninput="debouncedBrowse()"></div>
    <div class="filters" style="margin-top:12px">${filters.map(([f, l]) => `<button class="chip filter ${S.lib.filter === f ? 'on' : ''}" aria-pressed="${S.lib.filter === f}" onclick="libFilter('${f}')">${l}</button>`).join('')}</div>
    ${k === 'track' && S.lib.filter === 'all' && !S.lib.q ? '<div id="lib-progress"></div>' : ''}
    <div id="lib-list">${skeleton(6)}</div>`
  browse(true)
  if (k === 'track' && S.lib.filter === 'all') libProgress()
}
// Carte de progression : fiches vérifiées par toi
async function libProgress() {
  const h = S.home || await api(`/api/home?day=${today()}`).catch(() => null)
  const box = $('lib-progress'), c = S.status?.counts || {}
  if (!box || !h || !c.liked) return
  const n = h.reviewed || 0, tot = c.liked, pct = Math.min(1, n / tot)
  const C = 2 * Math.PI * 20
  box.innerHTML = `<div class="progress-card"><span class="ring"><svg class="r" viewBox="0 0 46 46"><circle cx="23" cy="23" r="20" fill="none" stroke="var(--surface-3)" stroke-width="4"/><circle cx="23" cy="23" r="20" fill="none" stroke="var(--accent)" stroke-width="4" stroke-linecap="round" stroke-dasharray="${C * pct} ${C}"/></svg>${ic('badge')}</span>
    <div class="grow"><b><span class="mono">${n}</span> fiche${n > 1 ? 's' : ''} vérifiée${n > 1 ? 's' : ''} sur <span class="mono">${tot}</span></b><div class="muted">Ouvre un titre et touche ${ic('badge')} quand tout est juste : je lui fais davantage confiance.</div></div>
    <button class="btn round" style="background:var(--text);color:var(--bg)" onclick="libFilter('todo')" aria-label="Voir les fiches à vérifier">${ic('chev')}</button></div>`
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

// Pas d'icône à droite : le statut s'écrit en couleur dans la sous-ligne (s'il
// n'est pas « Normal »), suivi de « vérifiée »
const statusText = (st, reviewed, others) => `${st && st !== 'normal' ? ` · <span class="st st-${st}">${STATUS_WORD[st]}</span>` : ''}${reviewed ? ' · <span class="vf">vérifiée</span>' : ''}${others && !reviewed ? ' · <span class="vo">vérifiée par d\'autres</span>' : ''}`
const libTrackRow = (i) => `<div class="track" onclick="showTrack('${i.id}')">${cover(i.cover)}
  <div class="grow"><div class="tt">${esc(i.name)}</div><div class="ta">${esc(i.sub)}${statusText(i.status, i.reviewed, i.others)}</div></div></div>`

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
      <div class="grow"><div class="tt">${esc(i.name)}</div><div class="ta">${i.n} titre${i.n > 1 ? 's' : ''} liké${i.n > 1 ? 's' : ''}${i.sub ? ' · ' + esc(i.sub) : ''}${statusText(i.status)}</div></div></div>`
  box.innerHTML = `<p class="lib-sentence">${sentence}</p>
    <div class="list">${items.map((it, j) => j < 6 ? row(it).replace('class="track"', `class="track rise" style="--i:${j}"`) : row(it)).join('')}</div>
    ${items.length < S.lib.total ? `<div class="center" style="margin-top:12px"><button class="btn outline" onclick="this.disabled=true;browse(false)">Voir plus</button></div>` : ''}`
}

async function renderDiscovery(box) {
  box.innerHTML = skeleton(5)
  let d
  try { d = await api('/api/discovery') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const waiting = d.items.filter(i => i.status === 'active')
  const adopted = d.counts.filter(c => c.status === 'adopted').reduce((a, c) => a + c.n, 0)
  const recent = d.recent || []
  box.innerHTML = `<div class="info" style="margin-top:0">${ic('sparkle')}<span>Les découvertes ne sont pas une liste figée : à chaque génération, si une playlist manque de nouveautés dans <i>son</i> style et <i>son</i> moment, je pars en chercher qui lui vont, d'après les artistes que tu aimes dans ce style.${adopted ? ` Tu en as déjà liké ${adopted}.` : ''}</span></div>
    <div class="section-title"><h2>Proposées récemment</h2><span class="n mono">${recent.length}</span></div>
    ${recent.length ? `<div class="list">${recent.map(i => `
      <div class="track" onclick="showTrack('${i.track_id}')">${cover(i.cover)}
        <div class="grow"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}${i.playlist ? ' · ' + esc(i.playlist) : ''}${i.status === 'adopted' ? ' · <span class="vf">likée</span>' : i.heard ? ' · <span class="vf">écoutée</span>' : ''}</div></div></div>`).join('')}</div>` : `<div class="card empty">${ic('sparkle', 'big')}Pas encore de découverte proposée.</div>`}
    <details class="card" style="margin-top:20px"><summary>En attente<span class="n">${waiting.length}</span></summary>
      <p class="small muted" style="margin:8px 0">Déjà trouvées, elles attendent une playlist qui leur va. La croix en retire une.</p>
      ${waiting.slice(0, 60).map(i => `
      <div class="track disc-row"><div onclick="showTrack('${i.track_id}')">${cover(i.cover)}</div>
        <div class="grow" onclick="showTrack('${i.track_id}')"><div class="tt">${esc(i.name || i.track_id)}</div><div class="ta">${esc((i.artists || []).join(', '))}</div>
        ${i.reason ? `<div class="reasons"><span class="reason">${esc(i.reason)}</span></div>` : ''}</div>
        <button class="btn icon" onclick="event.stopPropagation();rejectDisc('${i.track_id}',this)" aria-label="Retirer">${ic('x')}</button></div>`).join('')}
    </details>`
}

// ── À trancher : l'IA et l'écoute de l'extrait ne sont pas d'accord ───────
const FEAT_FR = { energy: 'Énergie', vocals: 'Voix', danceability: 'Ça danse ?' }
async function renderJudge(box) {
  box.innerHTML = skeleton(3, 'card')
  let d
  try { d = await api('/api/arbitrage') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  if (S.lib.tab !== 'judge') return
  S.judge = d
  const c = d.calibration || { total: 0, min: 50, features: {} }
  const calib = c.active
    ? `<div class="card calib"><b>${ic('check')} Calibré sur tes ${c.total} réponses</b>${Object.entries(c.features).map(([k, s]) => `
        <div class="calib-row small"><span>${FEAT_FR[k] || k}</span><span class="muted">IA juste ${Math.round(s.ai * 100)} % · écoute ${Math.round(s.audio * 100)} %${s.winner ? ` → <b>${s.winner === 'audio' ? "l'écoute" : "l'IA"} l'emporte</b>` : ''}${(c.settled || []).includes(k) ? ' · <b>tranché, plus de questions</b>' : ''}</span></div>`).join('')}</div>`
    : `<div class="calib-bar"><div class="row between small"><span>Calibration</span><span class="mono faint">${c.total} / ${c.min} réponses</span></div><div class="progress" style="--p:${Math.min(100, c.total / c.min * 100)}%"><i></i></div></div>`
  box.innerHTML = `<div class="info" style="margin-top:0">${ic('headphones')}<span>Pour ces titres, l'IA et l'écoute d'un extrait de 30 s se contredisent nettement. Écoute, puis touche la bonne valeur : ta réponse corrige le titre et m'apprend à qui faire confiance. Ceux qui tournent le plus d'abord.</span></div>
    ${calib}
    <p class="lib-sentence" style="margin-top:14px"><span class="mono">${d.analyzed}</span> titres sur <span class="mono">${d.tracks}</span> écoutés · <span class="mono">${d.total}</span> à trancher</p>
    ${d.items.length ? `<div id="judge-list">${d.items.map(judgeCard).join('')}</div>`
      : `<div class="card empty">${ic('check', 'big')}${d.analyzed ? "Rien à trancher : l'IA et l'écoute sont d'accord." : "Aucun titre n'a encore été analysé à l'écoute."}</div>`}`
  loadPreviews(d.items.map(i => i.id))
}

function judgeCard(i) {
  return `<div class="card judge" id="jg-${i.id}">
    <div class="track">${cover(i.cover)}
      <div class="grow" onclick="showTrack('${i.id}')"><div class="tt">${esc(i.name)}</div><div class="ta">${esc(i.artists.join(', '))}${i.ai_known ? '' : ' · inconnu de l\'IA'}</div></div>
      ${pvButton(i.id)}</div>
    ${i.features.map(f => `<div class="jf" data-f="${f.feature}">
      <span class="label">${esc(f.label)}</span>
      <div class="chips">${f.options.map(o => {
        const tags = [String(o.value) === String(f.ai) ? 'IA' : '', String(o.value) === String(f.audio) ? 'écoute' : ''].filter(Boolean)
        return `<button class="chip ${tags.length ? 'cand' : ''}" onclick="judge('${i.id}','${f.feature}',${JSON.stringify(o.value).replace(/"/g, '&quot;')},this)">${esc(o.label)}${tags.length ? `<small>${tags.join(' · ')}</small>` : ''}</button>`
      }).join('')}</div>
      <button class="linkish" onclick="judge('${i.id}','${f.feature}',null,this)">Je ne sais pas</button></div>`).join('')}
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

// Extrait de 30 s. Le serveur dit d'abord quels titres ont un extrait jouable
// (lien frais vérifié) : le bouton n'existe que pour eux, et il est désactivé
// le temps de le savoir. Le lien connu est chargé directement dans le geste
// (exigé par iOS pour lancer le son).
let _pv = null, _pvId = null, _pvOn = false
const _pvAsk = new Set()
const pvButton = (id, cls = 'btn round pv', label = '') => {
  const st = S.pv?.[id]
  if (st === null) return ''
  const on = _pvOn && _pvId === id
  return `<button class="${cls} ${st ? '' : 'wait'}" data-pv="${id}" ${label ? `data-l="${esc(label)}"` : ''} ${st ? '' : 'disabled'} onclick="togglePreview('${id}')" aria-label="Écouter l'extrait">${ic(on ? 'pause' : 'play')}${label ? (on ? 'Pause' : esc(label)) : ''}</button>`
}
async function loadPreviews(ids, force = false) {
  S.pv = S.pv || {}
  const now = Date.now()
  const want = ids.filter(id => !_pvAsk.has(id) && (force || S.pv[id] === undefined || (S.pv[id] && now - S.pv[id].at > 8 * 60000)))
  if (!want.length) return
  want.forEach(id => _pvAsk.add(id))
  try {
    const r = await api('/api/previews', { method: 'POST', body: { ids: want }, quiet: true })
    want.forEach(id => { S.pv[id] = r[id] ? { url: r[id], at: Date.now() } : null })
  } catch (e) { console.warn(e) } finally { want.forEach(id => _pvAsk.delete(id)) }
  syncPv()
}
function syncPv() {
  document.querySelectorAll('[data-pv]').forEach(b => {
    const id = b.dataset.pv, st = S.pv?.[id]
    if (st === null) { b.remove(); return }
    b.disabled = !st; b.classList.toggle('wait', !st)
    const on = _pvOn && _pvId === id
    b.classList.toggle('on', on)
    b.innerHTML = ic(on ? 'pause' : 'play') + (b.dataset.l ? (on ? 'Pause' : esc(b.dataset.l)) : '')
  })
}
function togglePreview(id) {
  const st = S.pv?.[id]
  if (!st) return
  if (!_pv) {
    _pv = new Audio()
    _pv.onplaying = () => { _pvOn = true; syncPv() }
    _pv.onpause = _pv.onended = () => { _pvOn = false; syncPv() }
    _pv.onerror = () => {
      const bad = _pvId
      _pvOn = false; _pvId = null
      if (bad && S.pv) S.pv[bad] = null
      toast("Cet extrait n'est plus disponible", true)
      syncPv()
    }
  }
  if (_pvId === id && _pvOn) { _pv.pause(); return }
  if (_pvId !== id) { _pv.src = st.url; _pvId = id }
  _pvOn = true; syncPv()
  _pv.play().catch(() => { _pvOn = false; syncPv() })
}

// Artistes / albums à approfondir, repérés automatiquement
const SUGGEST_ICON = { few_known: 'headphones', saved_unplayed: 'disc', adopted: 'sparkle' }
async function renderSuggestions(box) {
  box.innerHTML = skeleton(4)
  let items
  try { items = await api('/api/suggestions') } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  box.innerHTML = `<div class="info" style="margin-top:0">${ic('compass')}<span>Des artistes et albums que tu gagnerais à creuser. « À explorer » : je glisse 2 ou 3 de leurs titres que tu ne connais pas chaque jour, dans les playlists où ils vont bien.</span></div>
    ${items.length ? `<div class="list" style="margin-top:8px">${items.map(i => `
      <div class="track sug-row" data-k="${i.scope}:${i.id}">${cover(i.cover, i.scope === 'artist')}
        <div class="grow"><div class="tt">${esc(i.name)}</div><div class="ta">${i.scope === 'album' ? 'Album' : 'Artiste'}${i.sub ? ' · ' + esc(i.sub) : ''}</div>
        <div class="reasons"><span class="reason">${ic(SUGGEST_ICON[i.kind] || 'info')}${esc(i.reason)}</span></div>
        <div class="row" style="margin-top:10px;gap:8px"><button class="btn small" style="background:var(--text);color:var(--bg)" onclick="exploreItem('${i.scope}','${i.id}',this)">${ic('compass')}À explorer</button>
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

// ── mes playlists : depuis un titre, gardées (5.21) ──────────────────────
// Remplacent les « permanentes » : on part d'un titre (de ta bibliothèque
// ou de n'importe où sur Spotify) et de quelques réglages.
const MINE_DEFAULTS = { minutes: 90, scene: 'near', discovery: 'balanced', popularity: 'any', vocals: 'any', note: '' }
const MINE_OPTS = {
  minutes: [[45, '45 min'], [60, '1 h'], [90, '1 h 30'], [120, '2 h'], [180, '3 h'], [300, '5 h']],
  scene: [['strict', 'Sa scène', "Les artistes de son univers, rien d'autre (plus courte s'il le faut)"], ['near', 'Et ses voisines', "Sa scène et celles qui s'en approchent"], ['open', "Le son d'abord", 'Tout ce qui sonne pareil, même ailleurs'], ['any', 'Tous styles', 'Le style compte peu : ce que tu demandes (calme, voix, message) prime']],
  discovery: [['comfort', 'Mes titres'], ['balanced', 'Quelques découvertes'], ['explore', 'Moitié découvertes'], ['adventure', 'Surtout des découvertes']],
  popularity: [['any', 'Peu importe'], ['underground', 'Peu connus'], ['known', 'Connus']],
  vocals: [['any', 'Peu importe'], ['vocal', 'Chanté'], ['fewer', 'Peu de chant'], ['instrumental', 'Sans paroles']],
}
const MINE_LABELS = { minutes: 'Durée', scene: 'Rester dans', discovery: 'Découvertes', popularity: 'Notoriété des artistes', energy: 'Énergie', vocals: 'Voix' }

async function renderMine() {
  const el = $('screen-mine')
  el.innerHTML = `<h1>Mes playlists</h1>
    <p class="lib-sentence">Pars d'un titre, règle quelques curseurs : la playlist reste, à côté de celles du jour.</p>
    <button class="btn primary block" onclick="openCreate()">${ic('plus')}Nouvelle playlist depuis un titre</button>
    <div id="mine-job"></div>
    <div class="section-title"><h2>Gardées</h2><span class="n mono" id="mine-n"></span></div>
    <div id="mine-list">${skeleton(3)}</div>`
  showMineJob()
  loadMine()
}

async function loadMine() {
  let list
  try { list = await api('/api/mine') } catch (e) { if ($('mine-list')) $('mine-list').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  const box = $('mine-list')
  if (!box) return
  if ($('mine-n')) $('mine-n').textContent = list.length || ''
  if (!list.length) { box.innerHTML = `<div class="card empty">${ic('bookmark', 'big')}Aucune pour l'instant. Pars d'un titre que tu aimes.</div>`; return }
  box.innerHTML = `<div class="list">${list.map((p, j) => `
    <div class="perm-row rise" style="--i:${j}" onclick="showPlaylist('${p.spotify_id}')">${mosaic(p.covers)}
      <div class="grow"><div class="tt">${esc(p.name)}</div>
      <div class="ta">${p.from ? `Depuis « ${esc(p.from.label)} » · ` : ''}<span class="mono">${p.count}</span> titres · <span class="mono">${p.minutes}</span> min</div></div>
      <span class="chev" style="color:var(--text-3);display:flex">${ic('chev')}</span></div>`).join('')}</div>`
}

function showMineJob() {
  const b = $('mine-job')
  // Plusieurs créations / recompositions peuvent tourner en même temps
  if (b) b.innerHTML = Object.values(S.mineJobs || {}).map(j => `<div class="row" style="margin:12px 0"><span class="spinner"></span><span class="small grow">${esc(j.message || '…')}</span></div>`).join('')
}

function openCreate(seed = null, sid = null, settings = null) {
  // Nouvelle playlist : on repart des derniers réglages choisis (sauf le message)
  let last = {}
  if (!sid && !settings) { try { last = JSON.parse(localStorage.getItem('mineLast') || '{}') } catch {} }
  S.create = { seed, sid, settings: { ...MINE_DEFAULTS, ...last, note: '', ...(settings || {}) }, results: [] }
  drawCreate()
}

function drawCreate() {
  const c = S.create
  const seedBox = c.seed
    ? `<div class="track">${cover(c.seed.cover)}<div class="grow"><div class="tt">${esc(c.seed.name || c.seed.label)}</div><div class="ta">${esc((c.seed.artists || []).join(', '))}</div></div>
        <button class="btn icon" onclick="S.create.seed=null;keepNote();drawCreate()" aria-label="Changer de titre">${ic('x')}</button></div>`
    : `<div class="search">${ic('search')}<input type="search" id="create-q" placeholder="Un titre ou un artiste, dans tes likes ou partout" oninput="createSearch()"></div><div id="create-res" class="list"></div>`
  const row = (k) => `<div class="label" style="margin:18px 0 8px">${MINE_LABELS[k]}</div><div class="chips">${MINE_OPTS[k].map(([v, l, d]) =>
    `<button class="chip ${String(c.settings[k]) === String(v) ? 'on' : ''}" onclick="setCreate('${k}',${JSON.stringify(v).replace(/"/g, '&quot;')},this)">${l}</button>`).join('')}</div>
    ${k === 'scene' ? `<p class="small muted" id="scene-hint" style="margin-top:6px">${esc(MINE_OPTS.scene.find(o => o[0] === c.settings.scene)[2])}</p>` : ''}`
  openSheet(`<h2 style="margin-bottom:4px">${c.sid ? 'Régler la playlist' : 'Nouvelle playlist'}</h2>
    ${c.sid ? '<p class="small muted">Elle sera recomposée avec ces réglages, dans la même playlist Spotify.</p>' : `<div class="label" style="margin:16px 0 8px">Titre de départ</div>${seedBox}`}
    ${['minutes', 'scene', 'discovery', 'popularity', 'vocals'].map(row).join('')}
    <div class="label" style="margin:18px 0 8px">Un mot de plus ?</div>
    <textarea id="create-note" placeholder="Facultatif. Ex. « rock doux », « pour coder la nuit », « planant »">${esc(c.settings.note || '')}</textarea>
    <button class="btn primary block" style="margin-top:18px" onclick="submitCreate()">${ic('wand')}${c.sid ? 'Recomposer' : 'Créer la playlist'}</button>`)
}

function keepNote() { if ($('create-note') && S.create) S.create.settings.note = $('create-note').value }

function setCreate(k, v, btn) {
  S.create.settings[k] = v
  btn.parentElement.querySelectorAll('.chip').forEach(b => b.classList.toggle('on', b === btn))
  if (k === 'scene' && $('scene-hint')) $('scene-hint').textContent = MINE_OPTS.scene.find(o => o[0] === v)[2]
}

let _cs
function createSearch() {
  clearTimeout(_cs)
  _cs = setTimeout(async () => {
    const q = $('create-q')?.value.trim() || ''
    const box = $('create-res')
    if (!box) return
    if (q.length < 2) { box.innerHTML = ''; return }
    box.innerHTML = skeleton(3)
    const [mine, all] = await Promise.all([
      api(`/api/search?q=${encodeURIComponent(q)}`).catch(() => []),
      api(`/api/spotify/search?q=${encodeURIComponent(q)}`).catch(() => []),
    ])
    const seen = new Set(mine.map(t => t.id))
    const res = [...mine.slice(0, 6).map(t => ({ ...t, mine: true })), ...all.filter(t => !seen.has(t.id))].slice(0, 14)
    S.create.results = res
    if ($('create-q')?.value.trim() !== q) return
    box.innerHTML = res.length ? res.map((t, i) => `<div class="track" onclick="pickCreateSeed(${i})">${cover(t.cover)}
      <div class="grow"><div class="tt">${esc(t.name)}</div><div class="ta">${esc((t.artists || []).join(', '))}${t.mine ? ' · dans tes titres' : ''}</div></div></div>`).join('')
      : '<p class="small muted" style="margin:10px 0">Rien trouvé.</p>'
  }, 300)
}

function pickCreateSeed(i) {
  const t = S.create.results[i]
  if (!t) return
  keepNote()
  S.create.seed = { id: t.id, name: t.name, label: t.name, artists: t.artists, cover: t.cover }
  drawCreate()
}

async function submitCreate() {
  const c = S.create
  keepNote()
  if (!c.sid && !c.seed) { toast('Choisis un titre de départ'); return }
  closeSheet()
  if (S.screen !== 'mine') go('mine')
  let jid = null
  try {
    const { job_id } = c.sid
      ? await api(`/api/mine/${c.sid}`, { method: 'POST', body: { settings: c.settings } })
      : await api('/api/mine', { method: 'POST', body: { id: c.seed.id, settings: (() => { try { const { note, ...keep } = c.settings; localStorage.setItem('mineLast', JSON.stringify(keep)) } catch {} return c.settings })() } })
    jid = job_id
    S.mineJobs = { ...(S.mineJobs || {}), [job_id]: { message: "C'est parti…" } }
    showMineJob()
    const j = await pollJob(job_id, (j) => { if (S.mineJobs[job_id]) S.mineJobs[job_id] = j; showMineJob() })
    delete S.mineJobs[job_id]
    showMineJob()
    if (j.status === 'error') { toast(j.error || 'Erreur', true); return }
    const r = j.result || {}
    toast(`${r.name} : ${r.tracks} titres`)
    if (S.screen === 'mine') loadMine()
    if (r.spotify_id) showPlaylist(r.spotify_id)
  } catch (e) { if (jid && S.mineJobs) delete S.mineJobs[jid]; showMineJob(); toast(e.message, true) }
}

async function deleteMine(sid) {
  if (!await ask('Supprimer cette playlist ?', 'Elle disparaît aussi de ton compte Spotify. Ça ne se rattrape pas.', { ok: 'Supprimer', danger: true })) return
  try { await api(`/api/mine/${sid}`, { method: 'DELETE' }); closeSheet(); toast('Supprimée'); if (S.screen === 'mine') loadMine() } catch (e) { toast(e.message, true) }
}

// ── historique ───────────────────────────────────────────────────────────
async function renderHistory() {
  const el = $('screen-history')
  el.innerHTML = `<h1>Historique</h1>${skeleton(4)}`
  let h
  try { h = await api('/api/history') } catch (e) { el.innerHTML = `<h1>Historique</h1><p class="err">${esc(e.message)}</p>`; return }
  const heard = h.proposals?.proposed ? Math.round(100 * (h.proposals.heard || 0) / h.proposals.proposed) : 0
  // Une entrée par jour : la dernière génération du jour (les régénérations la remplacent)
  const byDay = {}
  h.generations.forEach(g => { if (!byDay[g.day] && g.summary?.playlists?.length) byDay[g.day] = g })
  const todayStr = today()
  const yest = new Date(Date.now() - 864e5).toISOString().slice(0, 10)
  const dayLabel = (d) => d === todayStr ? "Aujourd'hui" : d === yest ? 'Hier' : dateFr(d, { weekday: 'long', day: 'numeric', month: 'long' })
  el.innerHTML = `<h1>Historique</h1>
    <div class="stats">
      <div class="stat"><b>${h.proposals?.proposed || 0}</b><span>titres proposés</span></div>
      <div class="stat"><b>${heard}<small style="font-size:15px"> %</small></b><span>écoutés ensuite</span></div>
      <div class="stat"><b>${h.adopted}</b><span>découvertes likées</span></div>
    </div>
    <p class="lib-sentence">Musester réutilise toujours les mêmes playlists dans Spotify : celles d'un jour passé ont depuis été remplies à nouveau.</p>
    ${Object.entries(byDay).sort((x, y) => y[0].localeCompare(x[0])).map(([day, g]) => `<div class="day-label">${dayLabel(day)}</div>
      ${g.summary.playlists.map(p => `<div class="hist-row ${day === todayStr ? '' : 'gone'}" ${day === todayStr ? `onclick="window.open('https://open.spotify.com/playlist/${p.spotify_id}','_blank')" style="cursor:pointer"` : ''}>
        ${plCover(p)}
        <div class="grow"><div class="tt">${esc(p.name.split(' — ')[0])}</div>
        <div class="ta"><span class="mono">${p.minutes}</span> min · <span class="mono">${p.tracks}</span> titres${g.mode === 'auto' ? ' · mode confiance' : ''}</div>
        ${p.listen ? `<div class="ta">${p.listen.reached > 0 ? `écoutée jusqu'au titre ${p.listen.reached} · ${p.listen.heard} entendu${p.listen.heard > 1 ? 's' : ''}` : 'pas lancée depuis Musester'}</div>` : ''}</div>
        ${day === todayStr ? `<span style="color:var(--text-3);display:flex">${ic('play')}</span>` : ''}</div>`).join('')}`).join('') || `<div class="card empty">${ic('calendar', 'big')}Rien encore.</div>`}`
}

// ── réglages ─────────────────────────────────────────────────────────────
async function renderSettings() {
  const el = $('screen-settings')
  const c = S.status?.counts || {}
  const last = S.status?.last_prep ? new Date(S.status.last_prep).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'
  el.innerHTML = `<h1>Réglages</h1>
    <div class="section-title"><h2>Ma bibliothèque</h2></div>
    <div class="card" style="padding:16px">
      <div class="lib-stats">
        <div><b>${c.liked ?? '…'}</b><span>titres likés</span></div>
        <div><b>${c.classified_liked ?? '…'}</b><span>analysés</span></div>
        <div><b style="font-size:15px;line-height:1.6">${last}</b><span>mis à jour</span></div>
      </div>
      <div id="collect-res"></div>
      <button class="act-row" id="collect-go" onclick="collectRecent()">${ic('headphones')}<span class="grow"><b>Récupérer l'activité récente</b><span class="small">Écoutes et nouveaux likes, tout de suite (sinon environ toutes les heures).</span></span></button>
      <button class="act-row" onclick="resyncAll()">${ic('refresh')}<span class="grow"><b>Tout resynchroniser</b><span class="small">Relit likes, albums, artistes suivis et tops ; analyse ce qui manque.</span></span></button>
    </div>

    <div class="section-title"><h2>Statistiques</h2></div>
    <div class="card" style="padding:16px">
      <button class="act-row" onclick="openStats()">${ic('chart')}<span class="grow"><b>Mes écoutes et découvertes</b><span class="small">Artistes et titres les plus écoutés, ce que Musester t'a fait découvrir et aimer.</span></span><span class="chev">${ic('chev')}</span></button>
    </div>

    <div class="section-title"><h2>Mes règles</h2></div>
    <div id="rules">${skeleton(2, 'card')}</div>

    <div class="section-title"><h2>Le moteur</h2></div>
    <div id="engine">${skeleton(3, 'card')}</div>

    <div class="section-title"><h2>Historique complet</h2></div>
    <div class="card" style="padding:16px">
      <p class="small muted" style="margin:0 0 12px">Demande ton « historique de streaming étendu » à Spotify (Compte → Confidentialité → Télécharger tes données), reçu sous 30 jours. Dépose ici le zip ou ses fichiers JSON : je saurai ce que tu écoutes vraiment depuis des années, pas seulement depuis l'arrivée de Musester.</p>
      <input type="file" id="hist-files" accept=".zip,.json,application/zip,application/json" multiple>
      <div id="hist-job"></div>
      <button class="btn block" style="margin-top:12px;background:var(--text);color:var(--bg)" id="hist-go" onclick="importHistory()">${ic('plus')}Importer</button>
    </div>

    <div class="section-title"><h2>Compte</h2></div>
    <div class="card account">
      <button class="list-item" onclick="login()">${ic('refresh')}<span class="grow">Reconnecter Spotify</span><span class="chev">${ic('chev')}</span></button>
      <button class="list-item danger" onclick="logout()">${ic('logout')}<span class="grow">Se déconnecter</span></button>
    </div>
    <p class="version-line">MUSESTER ${VERSION}</p>`
  loadRules(); loadEngine()
}

// Statistiques (5.31)
const STATS_RANGES = [[30, '1 mois'], [180, '6 mois'], [365, '1 an']]
async function openStats(days = 30) {
  S.statsDays = days
  const seg = `<div class="seg">${STATS_RANGES.map(([d, l]) => `<button class="${d === days ? 'on' : ''}" aria-pressed="${d === days}" onclick="openStats(${d})">${l}</button>`).join('')}</div>`
  openSheet(`<div class="label">Statistiques</div><h2 style="margin:4px 0 14px">Mes écoutes</h2>${seg}<div id="stats-body">${skeleton(4)}</div>`)
  let r
  try { r = await api(`/api/stats?days=${days}`) } catch (e) { if ($('stats-body')) $('stats-body').innerHTML = `<p class="err">${esc(e.message)}</p>`; return }
  if (S.statsDays !== days || !$('stats-body')) return
  S.statsData = r
  drawStats()
}
function statsTab(k) { S.statsTab = k; drawStats() }
function drawStats() {
  const r = S.statsData, box = $('stats-body')
  if (!r || !box) return
  const tab = S.statsTab || 'artists'
  const n = (x) => `<span class="mono">${x}</span> écoute${x > 1 ? 's' : ''}`
  const row = (x, sub) => `<div class="track" onclick="showTrack('${x.id}')">${cover(x.cover)}<div class="grow"><div class="tt">${esc(x.name)}</div><div class="ta">${sub}</div></div></div>`
  const art = (x, i) => `<div class="track">${cover(x.cover)}<div class="grow"><div class="tt">${i === null ? '' : `${i + 1}. `}${esc(x.name)}</div><div class="ta">${n(x.plays)}</div></div></div>`
  const since = r.oldest_play ? new Date(r.oldest_play) : null
  const partial = since && (Date.now() - since) / 86400000 < r.days - 2
  const empty = '<p class="muted small">Rien sur la période.</p>'
  const body = tab === 'artists'
    ? `<div class="day-label">Les plus écoutés</div>${r.top_artists.map(art).join('') || empty}
       <div class="day-label">Découverts grâce à Musester · <span class="mono">${r.discovered_artists}</span></div>${(r.new_artists_list || []).map(x => art(x, null)).join('') || empty}`
    : `<div class="day-label">Les plus écoutés</div>${r.top_tracks.map((x, i) => row(x, `${i + 1}. ${esc((x.artists || []).join(', '))} · ${n(x.plays)}`)).join('') || empty}
       <div class="day-label">Découverts grâce à Musester · <span class="mono">${r.discovered_tracks}</span></div>${(r.discovered_list || []).map(x => row(x, `${esc((x.artists || []).join(', '))} · ${n(x.plays)}`)).join('') || empty}
       ${r.liked_examples.length ? `<div class="day-label">Likés grâce à Musester · <span class="mono">${r.liked_thanks}</span></div>${r.liked_examples.map(x => row(x, esc((x.artists || []).join(', ')))).join('')}` : ''}`
  box.innerHTML = `
    ${partial ? `<div class="info" style="margin-top:14px">${ic('info')}<span>Écoutes connues depuis le ${since.toLocaleDateString('fr-FR', { day: 'numeric', month: 'long' })} seulement : importe ton historique Spotify (plus bas dans les réglages) pour remonter plus loin.</span></div>` : ''}
    <div class="lib-stats" style="margin-top:16px">
      <div><b>${r.discovered_tracks}</b><span>titres découverts</span></div>
      <div><b>${r.discovered_artists}</b><span>nouveaux artistes</span></div>
      <div><b>${r.liked_thanks}</b><span>likés grâce à Musester</span></div>
    </div>
    <p class="small muted" style="margin-top:8px">Découverts = proposés par Musester alors que tu ne les connaissais pas, puis vraiment écoutés. <span class="mono">${r.plays}</span> écoutes sur la période.</p>
    <div class="tabs" style="position:static" role="tablist">${[['artists', 'Artistes'], ['tracks', 'Titres']].map(([k, l]) => `<button role="tab" aria-selected="${tab === k}" class="${tab === k ? 'on' : ''}" onclick="statsTab('${k}')">${l}</button>`).join('')}</div>
    ${body}`
}

async function collectRecent() {
  const go = $('collect-go'), box = $('collect-res')
  go.disabled = true
  box.innerHTML = '<div class="row"><span class="spinner"></span>Je regarde ce que tu as écouté…</div>'
  try {
    const r = await api('/api/collect', { method: 'POST' })
    const parts = [`${r.plays} nouvelle${r.plays > 1 ? 's' : ''} écoute${r.plays > 1 ? 's' : ''}`]
    if (r.gone) parts.push(`${r.gone} playlist${r.gone > 1 ? 's' : ''} supprimée${r.gone > 1 ? 's' : ''} dans Spotify retirée${r.gone > 1 ? 's' : ''}`)
    if (r.likes) parts.push(`${r.likes} nouveau${r.likes > 1 ? 'x' : ''} like${r.likes > 1 ? 's' : ''}${r.prep_job ? ' (analyse en cours)' : ''}`)
    else if (r.prep_job) parts.push('analyse de nouveaux titres en cours')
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
  box.innerHTML = `<div class="card" style="padding:16px">
    <div class="row between" style="gap:12px"><div class="grow"><b style="font-size:15.5px">Appliquer mes règles</b><div class="small muted">Je les applique en composant, puis l'IA relit chaque playlist et remplace ce qui ne les respecte pas.</div></div>
      ${sw(r.enabled, `setRulesEnabled(${!r.enabled})`, 'Appliquer mes règles')}</div>
    <div class="${r.enabled ? '' : 'dim'}" style="margin-top:12px">
    ${r.items.map(i => `<div class="rule">
      <div class="grow"><div class="rt">${esc(i.text)}</div>
        ${RULE_KIND[i.kind] ? `<span class="tag">${RULE_KIND[i.kind]}</span>` : ''}
        <div class="small">Compris : ${esc(i.summary || i.text)}</div></div>
      ${sw(i.on !== false, `toggleRule('${i.id}',${i.on === false})`, 'Activer la règle')}
      <button class="btn icon" onclick="deleteRule('${i.id}')" aria-label="Supprimer">${ic('trash')}</button></div>`).join('')}
    </div>
    <div class="rule-add"><input type="text" id="rule-new" placeholder="Ex. « jamais de rap au travail »" onkeydown="if(event.key==='Enter')addRule()"><button class="btn" id="rule-add" onclick="addRule()" aria-label="Ajouter">${ic('plus')}</button></div>
    ${!r.items.length ? `<p class="small muted" style="margin-top:10px">Idées : « pas plus de 2 titres du même artiste », « que de l'instrumental pour travailler », « pas de chansons tristes le matin ».</p>` : ''}
  </div>`
}

async function addRule() {
  const text = $('rule-new').value.trim()
  if (text.length < 4) return
  $('rule-add').innerHTML = '<span class="spinner"></span>'
  try { const it = await api('/api/rules', { method: 'POST', body: { text } }); S.rules.items.push(it); drawRules(); toast('Règle ajoutée') } catch (e) { toast(e.message, true); drawRules() }
}
async function toggleRule(id, on) { try { S.rules = await api(`/api/rules/${id}`, { method: 'PUT', body: { on } }); drawRules() } catch (e) { toast(e.message, true) } }
async function deleteRule(id) {
  const it = S.rules.items.find(i => i.id === id)
  if (!await ask('Supprimer cette règle ?', it ? `« ${it.text} »` : '', { ok: 'Supprimer', danger: true })) return
  try {
    S.rules = await api(`/api/rules/${id}`, { method: 'DELETE' }); drawRules()
    toast('Règle supprimée', false, it ? async () => { try { const n = await api('/api/rules', { method: 'POST', body: { text: it.text } }); S.rules.items.push(n); drawRules() } catch (e) { toast(e.message, true) } } : null)
  } catch (e) { toast(e.message, true) }
}
async function resyncAll() {
  if (!await ask('Tout resynchroniser ?', 'Je relis tous tes likes, albums, artistes suivis et tops Spotify, puis j\'analyse ce qui manque. Quelques minutes.', { ok: 'Resynchroniser', icon: 'refresh' })) return
  maybeStartPrep(true); toast('Resynchronisation lancée')
}
async function setRulesEnabled(on) { try { S.rules = await api('/api/rules', { method: 'PUT', body: { enabled: on } }); drawRules() } catch (e) { toast(e.message, true) } }

// Réglages du moteur en langage courant (chaque choix = quelques paramètres)
const getP = (o, path) => path.split('.').reduce((a, k) => a?.[k], o)
function setP(o, path, v) { const ks = path.split('.'); let a = o; ks.slice(0, -1).forEach(k => { a[k] = a[k] && typeof a[k] === 'object' ? a[k] : {}; a = a[k] }); a[ks.at(-1)] = v }
function delP(o, path) { const ks = path.split('.'); const parent = ks.slice(0, -1).reduce((a, k) => a?.[k], o); if (parent) delete parent[ks.at(-1)] }

const ENGINE = [
  { label: 'Durée des playlists', desc: 'Par rapport à la durée habituelle de chaque moment.', opts: ['Courtes', 'Normales', 'Longues'], factor: [0.75, 1, 1.4], durations: true },
  { label: 'Cohérence des genres', desc: 'Strict : un seul style bien net. Souple : des styles voisins se mélangent.', opts: ['Stricte', 'Normale', 'Souple'], paths: ['coherence_floor', 'coherence_relaxed'], vals: [[0.7, 0.55], [0.6, 0.45], [0.45, 0.35]] },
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
  if (!$('engine')) return
  $('engine').innerHTML = `<div class="card" style="padding:16px">${ENGINE.map((c, ci) => {
    const cur = engineIndex(c, eff, defs)
    return `<div class="setting"><div class="k">${c.label}</div><div class="small">${c.desc}</div>
      <div class="seg">${c.opts.map((o, i) => `<button class="${i === cur ? 'on' : ''}" aria-pressed="${i === cur}" onclick="setEngine(${ci},${i})">${o}</button>`).join('')}</div></div>`
  }).join('')}
    <button class="linkish" style="margin-top:14px" onclick="resetEngine()">Tout remettre par défaut</button></div>`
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
  if (!await ask('Tout remettre par défaut ?', 'Les réglages du moteur reprennent leurs valeurs de départ.', { ok: 'Remettre par défaut', icon: 'sliders' })) return
  try { S.engine = await api('/api/settings', { method: 'PUT', body: { engine: {} } }); drawEngine(); toast('Réglages par défaut') } catch (e) { toast(e.message, true) }
}

async function logout() {
  if (!await ask('Se déconnecter ?', 'Tes playlists et réglages restent enregistrés.', { ok: 'Se déconnecter', icon: 'logout' })) return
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
