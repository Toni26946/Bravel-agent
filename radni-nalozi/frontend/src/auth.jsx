import { createContext, useContext, useEffect, useState } from 'react'
import { api, setToken } from './api'
import { useT } from './i18n'

const AuthCtx = createContext(null)

export function AuthProvider({ children }) {
  const [korisnik, setKorisnik] = useState(null)
  const [ucitavanje, setUcitavanje] = useState(true)

  useEffect(() => {
    const t = localStorage.getItem('token')
    if (!t) { setUcitavanje(false); return }
    api.me()
      .then(setKorisnik)
      .catch(() => setToken(null))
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

  const odjava = () => {
    setToken(null)
    setKorisnik(null)
  }

  return (
    <AuthCtx.Provider value={{ korisnik, ucitavanje, prijava, odjava }}>
      {children}
    </AuthCtx.Provider>
  )
}

export const useAuth = () => useContext(AuthCtx)
