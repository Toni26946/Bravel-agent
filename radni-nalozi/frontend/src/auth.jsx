import { createContext, useContext, useEffect, useState } from 'react'
import { api, setToken } from './api'
import { useT } from './i18n'

const AuthCtx = createContext(null)

// DEMO build (prodaja, Toni 16.12.2026.): bez ekrana prijave — ulazi se odmah kao voditelj, a ulogu
// mijenja izbornik „Prikaži kao” (DemoUloga.jsx). Živi portal (obični build) i dalje traži prijavu.
export const DEMO = import.meta.env.MODE === 'demo'

export function AuthProvider({ children }) {
  const [korisnik, setKorisnik] = useState(null)
  const [ucitavanje, setUcitavanje] = useState(true)

  const demoUlaz = async (uloga) => {
    const r = await api.demoUlaz(uloga)
    setToken(r.access_token)
    setKorisnik(r.korisnik)
    return r.korisnik
  }
  // U demu bez prijave: nema tokena (ili je istekao) → ulaz kao voditelj. Ne uspije li, ostaje ekran prijave.
  const bezPrijave = () => (DEMO ? demoUlaz('voditelj').catch(() => {}) : Promise.resolve())

  useEffect(() => {
    const t = localStorage.getItem('token')
    if (!t) { bezPrijave().finally(() => setUcitavanje(false)); return }
    api.me()
      .then(setKorisnik)
      .catch(() => { setToken(null); return bezPrijave() })
      .finally(() => setUcitavanje(false))
  }, [])

  // Odabrani jezik pamti i server — na njemu korisnik dobiva push/WhatsApp (Toni 07.12.2026.).
  const { jezik } = useT()
  useEffect(() => {
    if (korisnik && korisnik.id && (korisnik.jezik || 'hr') !== jezik) {
      api.postaviJezik(jezik).then(() => setKorisnik((k) => (k ? { ...k, jezik } : k))).catch(() => {})
    }
  }, [korisnik, jezik])

  const prijava = async (korisnicko_ime, lozinka) => {
    const r = await api.login(korisnicko_ime, lozinka)
    setToken(r.access_token)
    setKorisnik(r.korisnik)
    return r.korisnik
  }

  // Prijava preko Googlea: Googleova potvrda → naš token (isti račun i iste stranice kao dosad).
  const prijavaGoogle = async (credential) => {
    const r = await api.loginGoogle(credential)
    setToken(r.access_token)
    setKorisnik(r.korisnik)
    return r.korisnik
  }

  // Nakon postavljanja vlastite lozinke (prva prijava) — ponovno pročitaj račun sa servera.
  const osvjezi = () => api.me().then(setKorisnik)

  const odjava = () => {
    setToken(null)
    setKorisnik(null)
    bezPrijave()   // u demu „odjava” vraća na voditelja
  }

  return (
    <AuthCtx.Provider value={{ korisnik, ucitavanje, prijava, prijavaGoogle, odjava, demoUlaz, osvjezi }}>
      {children}
    </AuthCtx.Provider>
  )
}

export const useAuth = () => useContext(AuthCtx)
