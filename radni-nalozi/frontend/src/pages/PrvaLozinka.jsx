// Prva prijava s privremenom lozinkom (17.12.2026.): novi račun dobiva nasumičnu lozinku koju
// vidi i voditelj koji ga otvara, pa korisnik prije svega ostalog postavlja SVOJU.
// Poslužitelj do tada ne daje ništa drugo (auth.trenutni_korisnik), ovo je samo zaslon za to.
import { useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { useT } from '../i18n'

export default function PrvaLozinka() {
  const { t } = useT()
  const { korisnik, osvjezi, odjava } = useAuth()
  const [lozinka, setLozinka] = useState('')
  const [ponovo, setPonovo] = useState('')
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)

  const posalji = async (e) => {
    e.preventDefault()
    setGreska('')
    if (lozinka.length < 8) return setGreska(t('PostaviLozinku.kratka'))
    if (lozinka !== ponovo) return setGreska(t('PostaviLozinku.razlicite'))
    setRadi(true)
    try {
      await api.prvaLozinka(lozinka)
      await osvjezi()
    } catch (err) {
      setGreska(err.message)
    } finally {
      setRadi(false)
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-logo">
        <img src="/bravel-logo.png" alt="Bravel" className="login-logo-img" />
        <h1>{t('PostaviLozinku.app')}</h1>
        <p>{t('PostaviLozinku.naslov')}</p>
      </div>
      <form onSubmit={posalji}>
        <p>{t('PostaviLozinku.pozdrav', { ime: korisnik.ime })} {t('PostaviLozinku.korime')} <b>{korisnik.korisnicko_ime}</b></p>
        <p className="meta">{t('PrvaLozinka.uvod')}</p>
        {greska && <div className="greska">{greska}</div>}
        <input type="text" value={korisnik.korisnicko_ime} autoComplete="username" readOnly hidden />
        <label>{t('PostaviLozinku.nova')}</label>
        <input type="password" value={lozinka} onChange={(e) => setLozinka(e.target.value)} autoComplete="new-password" required />
        <label>{t('PostaviLozinku.ponovi')}</label>
        <input type="password" value={ponovo} onChange={(e) => setPonovo(e.target.value)} autoComplete="new-password" required />
        <button className="btn" disabled={radi}>{radi ? t('PostaviLozinku.spremam') : t('PostaviLozinku.spremi')}</button>
        <button type="button" className="btn sekund" style={{ marginTop: 8 }} onClick={odjava}>{t('profil.odjava')}</button>
      </form>
    </div>
  )
}
