// Poveznica za postavljanje lozinke (04.12.2026.) — radi BEZ prijave, jednokratna, vrijedi 48 h.
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'

export default function PostaviLozinku() {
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
    if (lozinka.length < 8) return setGreska('Lozinka mora imati barem 8 znakova.')
    if (lozinka !== ponovo) return setGreska('Lozinke se ne podudaraju.')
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
        <h1>Radni nalozi</h1>
        <p>Postavljanje lozinke</p>
      </div>
      {gotovo ? (
        <div>
          <p>✓ Lozinka je postavljena.</p>
          <p>Korisničko ime: <b>{podaci?.korisnicko_ime}</b></p>
          <a className="btn" href="/prijava">Prijava</a>
        </div>
      ) : !podaci ? (
        greska ? <div className="greska">{greska}</div> : <p>Učitavam…</p>
      ) : (
        <form onSubmit={posalji}>
          <p>Pozdrav {podaci.ime}! Korisničko ime: <b>{podaci.korisnicko_ime}</b></p>
          {greska && <div className="greska">{greska}</div>}
          <input type="text" value={podaci.korisnicko_ime} autoComplete="username" readOnly hidden />
          <label>Nova lozinka (barem 8 znakova)</label>
          <input type="password" value={lozinka} onChange={(e) => setLozinka(e.target.value)} autoComplete="new-password" required />
          <label>Ponovi lozinku</label>
          <input type="password" value={ponovo} onChange={(e) => setPonovo(e.target.value)} autoComplete="new-password" required />
          <button className="btn" disabled={radi}>{radi ? 'Spremam…' : 'Spremi lozinku'}</button>
        </form>
      )}
    </div>
  )
}
