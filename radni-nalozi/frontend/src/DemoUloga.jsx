import { useState } from 'react'
import { DEMO, useAuth } from './auth'
import { useT } from './i18n'

// DEMO build (prodaja, Toni 16.12.2026.): mali izbornik „Prikaži kao” — portal se u demu otvara bez
// prijave kao voditelj, a ovdje se bira druga uloga. U običnom buildu (živi portal) ne postoji.
const ULOGE = ['voditelj', 'poslovodja', 'skladistar', 'radnik', 'vulkanizer', 'vozac']
const VULKANIZER = 'demo.vulkanizer'   // radnik s modulom Gume (isto ime kao u backend/app/demo.py)

export default function DemoUloga() {
  const { korisnik, demoUlaz } = useAuth()
  const { t } = useT()
  const [mijenja, setMijenja] = useState(false)
  if (!DEMO || !korisnik) return null
  const trenutna = korisnik.korisnicko_ime === VULKANIZER ? 'vulkanizer' : korisnik.uloga
  const promijeni = async (uloga) => {
    if (uloga === trenutna) return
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
      <select value={trenutna} disabled={mijenja} onChange={(e) => promijeni(e.target.value)}>
        {ULOGE.map((u) => <option key={u} value={u}>{u === 'radnik' ? t('demo.mehanicar') : u === 'vulkanizer' ? t('demo.vulkanizer') : t('uloga.' + u)}</option>)}
      </select>
    </label>
  )
}
