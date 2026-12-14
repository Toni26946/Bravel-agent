// Tema aplikacije: svijetla / tamna / automatski (po sustavu). Pamti se po uređaju (localStorage).
// Tamna tema se crta preko <html data-tema="tamna"> (vidi styles.css, „Tamna tema") — ista logika
// postoji i u index.html (inline skripta) da se tema postavi PRIJE iscrtavanja (bez bljeska).
import { useEffect, useState } from 'react'

const KLJUC = 'tema'
export const TEME = ['svijetla', 'tamna', 'auto']

export function dohvatiTemu() {
  try {
    const t = localStorage.getItem(KLJUC)
    return TEME.includes(t) ? t : 'auto'
  } catch { return 'auto' }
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
