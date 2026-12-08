import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useT } from '../i18n'

// Na kojoj je polici artikl (Toni 08.12.2026.): police dolaze iz Inventure (regal + polica, npr. R9-P5).
// U „Stanju skladišta" uz artikl stoji oznaka police; dodir vodi u Inventuru, gdje se artikl
// seli na drugu policu. Artikl bez police dobije „+ polica" (otvara Inventuru s upisanom šifrom).

// {šifra: [stavka inventure, …]} — jednom po otvaranju stranice; ako Inventura nije dostupna, prazno.
export function useLokacije() {
  const [mapa, setMapa] = useState(null)
  useEffect(() => {
    let ziv = true
    api.inventura().then((d) => {
      if (!ziv) return
      const m = {}
      for (const s of d?.stavke || []) (m[s.sifra] = m[s.sifra] || []).push(s)
      setMapa(m)
    }).catch(() => {})
    return () => { ziv = false }
  }, [])
  return mapa
}

export default function LokacijeArtikla({ sifra, lokacije }) {
  const { t } = useT()
  if (!lokacije || !sifra) return null
  const l = lokacije[sifra] || []
  return (
    <span className="inv-lokacije">
      {l.map((s) => (
        <Link key={s.id} className="inv-lok" to={`/skladiste/inventura?stavka=${s.id}`} title={t('Inventura.lokNaslov')}>
          📍 {s.lokacija}
        </Link>
      ))}
      {l.length === 0 && (
        <Link className="inv-lok prazna" to={`/skladiste/inventura?sifra=${sifra}`} title={t('Inventura.lokDodajNaslov')}>
          {t('Inventura.lokDodaj')}
        </Link>
      )}
    </span>
  )
}
