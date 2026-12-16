import { useState } from 'react'
import { DEMO, useAuth } from './auth'
import { useT } from './i18n'

// DEMO build (prodaja, Toni 16.12.2026.): mali izbornik „Prikaži kao” — portal se u demu otvara bez
// prijave kao voditelj, a ovdje se bira druga uloga. U običnom buildu (živi portal) ne postoji.
const ULOGE = ['voditelj', 'poslovodja', 'skladistar', 'radnik', 'vozac']

export default function DemoUloga() {
  const { korisnik, demoUlaz } = useAuth()
  const { t } = useT()
  const [mijenja, setMijenja] = useState(false)
  if (!DEMO || !korisnik) return null
  const promijeni = async (uloga) => {
    if (uloga === korisnik.uloga) return
    setMijenja(true)
    try {
      await demoUlaz(uloga)
      window.location.assign('/')   // čisto otvaranje početne stranice te uloge
    } catch (e) {
      setMijenja(false)
    }
  }
  return (
    <label className="demo-uloga">
      <span className="demo-uloga-txt">{t('demo.prikaziKao')}</span>
      <select value={korisnik.uloga} disabled={mijenja} onChange={(e) => promijeni(e.target.value)}>
        {ULOGE.map((u) => <option key={u} value={u}>{u === 'radnik' ? t('demo.mehanicar') : t('uloga.' + u)}</option>)}
      </select>
    </label>
  )
}
