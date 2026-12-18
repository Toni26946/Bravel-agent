import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { DEMO, useAuth } from '../auth'
import { useT, JEZICI } from '../i18n'
import { omoguciPush } from '../push'
import { TEME, useTema } from '../tema'

// Gmail adresa iz Googleove potvrde — samo za poruku „Adresa … nije na popisu korisnika”.
function adresaIzPotvrde(potvrda) {
  try {
    const dio = potvrda.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')
    return JSON.parse(decodeURIComponent(escape(atob(dio)))).email || ''
  } catch (e) { return '' }
}

// PRIJAVA PREKO GOOGLEA (Toni odobrio 18.12.2026., isto kao Flota OS): Googleov gumb (Google Identity
// Services) vrati potpisanu potvrdu, poslužitelj je provjeri i pusti SAMO Gmail adresu koja je već
// upisana kod korisnika. Stara prijava ostaje ispod. Naš gumb je slika; preko njega leži Googleov
// (proziran) koji prima klik — tako gumb izgleda isto na računalu i mobitelu. Ako Googleova skripta
// ne stigne (bez interneta, blokirana) ili prijava nije uključena, ovog dijela nema.
function GooglePrijava() {
  const { t } = useT()
  const { prijavaGoogle } = useAuth()
  const [clientId, setClientId] = useState('')
  const [spreman, setSpreman] = useState(false)
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState(null)   // { adresa } = nema pristup | { tekst }
  const omot = useRef(null)
  const pravi = useRef(null)
  const naPotvrdu = useRef(null)

  naPotvrdu.current = async (odg) => {
    const potvrda = (odg && odg.credential) || ''
    setGreska(null); setRadi(true)
    try {
      await prijavaGoogle(potvrda)
      omoguciPush()
    } catch (e) {
      setGreska(e.status === 403 ? { adresa: adresaIzPotvrde(potvrda) } : { tekst: e.message || t('login.googleGreska') })
      setRadi(false)
    }
  }

  useEffect(() => {
    if (DEMO) return undefined
    let ziv = true
    api.googlePostavke().then((d) => { if (ziv && d && d.client_id) setClientId(d.client_id) }).catch(() => {})
    return () => { ziv = false }
  }, [])

  useEffect(() => {
    if (!clientId) return undefined
    let ziv = true
    const nacrtaj = () => {
      const g = window.google && window.google.accounts && window.google.accounts.id
      if (!ziv || !g || !omot.current || !pravi.current) return
      const sirina = Math.max(200, Math.min(400, Math.floor(omot.current.clientWidth)))
      g.initialize({ client_id: clientId, callback: (odg) => naPotvrdu.current(odg), auto_select: false, ux_mode: 'popup' })
      g.renderButton(pravi.current, { type: 'standard', theme: 'outline', size: 'large', text: 'signin_with', shape: 'rectangular', width: sirina })
      // Googleov gumb je visok 40 px i širok najviše 400 px → rastegni ga preko cijelog našeg gumba.
      pravi.current.style.transform = `scale(${omot.current.clientWidth / sirina}, ${omot.current.clientHeight / 40})`
      setSpreman(true)
    }
    if (window.google && window.google.accounts && window.google.accounts.id) nacrtaj()
    else {
      const s = document.createElement('script')
      s.src = 'https://accounts.google.com/gsi/client'
      s.async = true
      s.onload = nacrtaj
      document.head.appendChild(s)
    }
    return () => { ziv = false }
  }, [clientId])

  if (!clientId) return null
  return (
    <div className="login-google-blok" style={spreman ? undefined : { visibility: 'hidden', height: 0, overflow: 'hidden' }}>
      <div className="login-google" ref={omot}>
        <div className="login-google-btn" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 48 48" aria-hidden="true">
            <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
            <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
            <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
            <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
          </svg>
          <span>{radi ? t('login.submitting') : t('login.google')}</span>
        </div>
        <div className="login-google-pravi" ref={pravi} />
      </div>
      <p className="login-google-hint">{t('login.googleHint')}</p>
      {greska && (
        <div className="greska" role="alert">
          {greska.tekst ? greska.tekst : greska.adresa
            ? <><b>{t('login.googleNema')}</b> {t('login.googleNemaAdresa')} <b style={{ overflowWrap: 'anywhere' }}>{greska.adresa}</b> {t('login.googleNemaKraj')}</>
            : <><b>{t('login.googleNema')}</b> {t('login.googleNemaBez')}</>}
        </div>
      )}
      <div className="login-ili"><span>{t('login.ili')}</span></div>
    </div>
  )
}

export default function Login() {
  const { t, jezik, postaviJezik } = useT()
  const { prijava } = useAuth()
  const [tema, postaviTemu] = useTema()
  const [ime, setIme] = useState('')
  const [lozinka, setLozinka] = useState('')
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)

  const posalji = async (e) => {
    e.preventDefault()
    setGreska('')
    setRadi(true)
    try {
      await prijava(ime.trim(), lozinka)
      omoguciPush()
    } catch (err) {
      setGreska(err.message)
    } finally {
      setRadi(false)
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-lang">
        🌐 <select value={jezik} onChange={(e) => postaviJezik(e.target.value)} aria-label={t('profil.jezik')}>
          {JEZICI.map((j) => <option key={j.code} value={j.code}>{j.naziv}</option>)}
        </select>
        {' '}🌓 <select value={tema} onChange={(e) => postaviTemu(e.target.value)} aria-label={t('profil.tema')}>
          {TEME.map((x) => <option key={x} value={x}>{t('tema.' + x)}</option>)}
        </select>
      </div>
      <div className="login-logo">
        <img src="/bravel-logo.png" alt="Bravel" className="login-logo-img" />
        <h1>{t('app.title')}</h1>
        <p>{t('app.subtitle')}</p>
      </div>
      <GooglePrijava />
      <form onSubmit={posalji}>
        {greska && <div className="greska">{greska}</div>}
        <label>{t('login.username')}</label>
        <input value={ime} onChange={(e) => setIme(e.target.value)} autoCapitalize="none" autoComplete="username" required />
        <label>{t('login.password')}</label>
        <input type="password" value={lozinka} onChange={(e) => setLozinka(e.target.value)} autoComplete="current-password" required />
        <button className="btn" disabled={radi}>{radi ? t('login.submitting') : t('login.submit')}</button>
      </form>
    </div>
  )
}
