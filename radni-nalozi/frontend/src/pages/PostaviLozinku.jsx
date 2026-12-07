// Poveznica za postavljanje lozinke (04.12.2026.) — radi BEZ prijave, jednokratna, vrijedi 48 h.
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import { useT } from '../i18n'

export default function PostaviLozinku() {
  const { t } = useT()
  const { oznaka } = useParams()
  const [podaci, setPodaci] = useState(null)
  const [greska, setGreska] = useState('')
  const [lozinka, setLozinka] = useState('')
  const [ponovo, setPonovo] = useState('')
  const [radi, setRadi] = useState(false)
  const [gotovo, setGotovo] = useState(false)

  useEffect(() => {
    api.lozinkaPoveznica(oznaka).then(setPodaci).catch((e) => setGreska(e.message))
  }, [oznaka])

  const posalji = async (e) => {
    e.preventDefault()
    setGreska('')
    if (lozinka.length < 8) return setGreska(t('PostaviLozinku.kratka'))
    if (lozinka !== ponovo) return setGreska(t('PostaviLozinku.razlicite'))
    setRadi(true)
    try {
      await api.lozinkaPostavi(oznaka, lozinka)
      setGotovo(true)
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
      {gotovo ? (
        <div>
          <p>{t('PostaviLozinku.postavljena')}</p>
          <p>{t('PostaviLozinku.korime')} <b>{podaci?.korisnicko_ime}</b></p>
          <a className="btn" href="/prijava">{t('PostaviLozinku.prijava')}</a>
        </div>
      ) : !podaci ? (
        greska ? <div className="greska">{greska}</div> : <p>{t('PostaviLozinku.ucitavam')}</p>
      ) : (
        <form onSubmit={posalji}>
          <p>{t('PostaviLozinku.pozdrav', { ime: podaci.ime })} {t('PostaviLozinku.korime')} <b>{podaci.korisnicko_ime}</b></p>
          {greska && <div className="greska">{greska}</div>}
          <input type="text" value={podaci.korisnicko_ime} autoComplete="username" readOnly hidden />
          <label>{t('PostaviLozinku.nova')}</label>
          <input type="password" value={lozinka} onChange={(e) => setLozinka(e.target.value)} autoComplete="new-password" required />
          <label>{t('PostaviLozinku.ponovi')}</label>
          <input type="password" value={ponovo} onChange={(e) => setPonovo(e.target.value)} autoComplete="new-password" required />
          <button className="btn" disabled={radi}>{radi ? t('PostaviLozinku.spremam') : t('PostaviLozinku.spremi')}</button>
        </form>
      )}
    </div>
  )
}
