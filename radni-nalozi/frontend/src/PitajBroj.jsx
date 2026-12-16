// 📱 PITAJ VOZAČA ZA BROJ — kartica na Prikapčanju (Karthick, Toni 16.12.2026.).
// Vozač nema WhatsApp na službenom broju: pitaj ga za broj na kojem ga ima i upiši ovdje. Broj ide
// u Flotin Imenik (vozači). Iz sustava se vozaču ne šalje ništa. Nakon spremanja kartica nestaje.
import { useEffect, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

export default function PitajBroj() {
  const { t } = useT()
  const [pitanja, setPitanja] = useState([])
  const [broj, setBroj] = useState('')
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [spremljeno, setSpremljeno] = useState('')

  useEffect(() => {
    let ziv = true
    api.pitajBroj().then((r) => { if (ziv) setPitanja(r.pitanja || []) }).catch(() => {})
    return () => { ziv = false }
  }, [])

  const p = pitanja[0]
  if (!p) return spremljeno ? <div className="uspjeh no-print" style={{ marginBottom: 12 }}>✓ {spremljeno}</div> : null

  const spremi = async (e) => {
    e.preventDefault()
    if (!broj.trim()) return
    setRadi(true); setGreska('')
    try {
      await api.pitajBrojUpisi({ kamion_gb: p.gb, broj })
      setSpremljeno(t('pitajBroj.spremljeno', { gb: p.gb }))
      setPitanja((x) => x.slice(1)); setBroj('')
    } catch (err) { setGreska(err.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  return (
    <form className="karta no-print provjeri-zad" onSubmit={spremi} aria-label={t('pitajBroj.naslov')}>
      <div className="provjeri-zad-glava"><strong>📱 {t('pitajBroj.naslov')}</strong></div>
      <div className="provjeri-zad-tekst">
        {p.vozac ? t('pitajBroj.tekst', { vozac: p.vozac, gb: p.gb }) : t('pitajBroj.tekstBezImena', { gb: p.gb })}
      </div>
      <input className="pretraga-input" style={{ marginTop: 8 }} type="tel" inputMode="tel" autoComplete="off"
        value={broj} placeholder={t('pitajBroj.polje')} aria-label={t('pitajBroj.polje')}
        onChange={(e) => { setBroj(e.target.value); setGreska('') }} />
      <div className="btn-red provjeri-zad-gumbi">
        <button className="btn" type="submit" disabled={radi || !broj.trim()}>{t('pitajBroj.spremi')}</button>
      </div>
      {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
      <p className="meta" style={{ margin: '8px 0 0', fontSize: '0.85em' }}>{t('pitajBroj.podnozje')}</p>
    </form>
  )
}
