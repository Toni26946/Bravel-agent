// Tema aplikacije: svijetla / tamna / automatski (po sustavu). Pamti se po uređaju (localStorage).
// Tamna tema se crta preko <html data-tema="tamna"> (vidi styles.css, „Tamna tema") — ista logika
// postoji i u index.html (inline skripta) da se tema postavi PRIJE iscrtavanja (bez bljeska).
import { useEffect, useState } from 'react'

const KLJUC = 'tema'
export const TEME = ['svijetla', 'tamna', 'auto']

export function dohvatiTemu() {
  try {
    const t = localStorage.getItem(KLJUC)
    return TEME.includes(t) ? t : 'svijetla'   // zadano SVIJETLA — tamna samo kad je korisnik sam odabere
  } catch { return 'svijetla' }
}

function sustavTamno() {
  try { return window.matchMedia('(prefers-color-scheme: dark)').matches } catch { return false }
}

export function jeTamno(tema) {
  return tema === 'tamna' || (tema === 'auto' && sustavTamno())
}

export function primijeniTemu(tema) {
  const tamno = jeTamno(tema)
  document.documentElement.dataset.tema = tamno ? 'tamna' : 'svijetla'
  // boja trake preglednika (mobitel): tamnoplava u tamnoj temi
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta && !window.location.pathname.startsWith('/valjci')) meta.setAttribute('content', tamno ? '#0b1f3f' : '#0d47a1')
  try { window.dispatchEvent(new Event('tema-promjena')) } catch { /* ništa */ }
}

// Okviri (iframe: Plan radione, 3D radiona) su zasebni dokumenti, ali isti origin. Filter cijele stranice
// ih okreće zajedno s ostatkom (dosljedna tema); unutra se samo slike/video/platna vraćaju natrag.
export function temaZaOkvir(okvir) {
  const ugradi = () => {
    try {
      const doc = okvir && okvir.contentDocument
      if (!doc || !doc.head) return
      let st = doc.getElementById('tema-okvir')
      if (!jeTamno(dohvatiTemu())) { if (st) st.remove(); return }
      if (!st) { st = doc.createElement('style'); st.id = 'tema-okvir'; doc.head.appendChild(st) }
      // nav.tabs = plava traka Plana radione: predinvertirana boja → nakon filtra tamnoplava kao gornja traka
      st.textContent = '@media screen{img,video,canvas{filter:invert(1) hue-rotate(180deg)}nav.tabs{background:#b3d4ff}nav.tabs .tab:not(.akt),nav.tabs .tab-tekuci{color:#000}}'
    } catch { /* tuđi origin — ništa */ }
  }
  ugradi()
  window.addEventListener('tema-promjena', ugradi)
  return () => window.removeEventListener('tema-promjena', ugradi)
}

export function postaviTemu(tema) {
  try { localStorage.setItem(KLJUC, TEME.includes(tema) ? tema : 'auto') } catch { /* privatni način */ }
  primijeniTemu(dohvatiTemu())
}

// Poziva se jednom pri pokretanju: primijeni temu i prati promjenu postavke sustava (za „Automatski").
export function pokreniTemu() {
  primijeniTemu(dohvatiTemu())
  try {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const naPromjenu = () => { if (dohvatiTemu() === 'auto') primijeniTemu('auto') }
    if (mq.addEventListener) mq.addEventListener('change', naPromjenu)
    else if (mq.addListener) mq.addListener(naPromjenu)
  } catch { /* stariji preglednik */ }
}

// React kuka za prekidač (Profil, prijava).
export function useTema() {
  const [tema, setTema] = useState(dohvatiTemu)
  useEffect(() => { primijeniTemu(tema) }, [tema])
  return [tema, (t) => { postaviTemu(t); setTema(dohvatiTemu()) }]
}
