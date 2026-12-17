// 📱 PITAJ VOZAČA ZA BROJ — kartica na Prikapčanju (Karthick, Toni 16.12.2026.).
// Vozač nema WhatsApp na službenom broju: pitaj ga za broj na kojem ga ima i upiši ovdje. Broj ide
// u Flotin Imenik (vozači). Iz sustava se vozaču ne šalje ništa. Nakon spremanja kartica nestaje.
//
// 🚚 TKO VOZI KAMION (17.12.2026.) — ista kartica, pitanje vrste „vozac": kamion se vozi, a u
// zaduženjima nema vozača. Odgovor je ime s popisa vozača ili „Ne znam"; samo se zapiše (zaduženje
// se ovdje ne mijenja). Jedno pitanje odjednom; isto pitanje se ne postavlja drugi put.
import { useEffect, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

const kljucIme = (s) => (s || '').toString().toLowerCase().normalize('NFD')
  .replace(/[̀-ͯ]/g, '').replace(/\s+/g, ' ').trim()

export default function PitajBroj() {
  const { t, jezik } = useT()
  const [pitanja, setPitanja] = useState([])
  const [broj, setBroj] = useState('')
  const [ime, setIme] = useState('')
  const [vozaci, setVozaci] = useState([])
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [spremljeno, setSpremljeno] = useState('')

  useEffect(() => {
    let ziv = true
    api.pitajBroj().then((r) => {
      if (!ziv) return
      const p = r.pitanja || []
      setPitanja(p)
      if (p.some((x) => x.vrsta === 'vozac')) {
        api.vozaciIzbor().then((v) => { if (ziv) setVozaci(v.vozaci || []) }).catch(() => {})
      }
    }).catch(() => {})
    return () => { ziv = false }
  }, [])

  const p = pitanja[0]
  if (!p) return spremljeno ? <div className="uspjeh no-print" style={{ marginBottom: 12 }}>✓ {spremljeno}</div> : null

  const dalje = (poruka) => {
    setSpremljeno(poruka)
    setPitanja((x) => x.slice(1)); setBroj(''); setIme(''); setGreska('')
  }

  if (p.vrsta === 'vozac') {
    const q = kljucIme(ime)
    const tocan = vozaci.find((v) => kljucIme(v.ime) === q)
    const ponuda = vozaci.filter((v) => q && kljucIme(v.ime).includes(q)).slice(0, 6)
    const odgovori = async (tijelo) => {
      setRadi(true); setGreska('')
      try {
        await api.pitajVozacaOdgovori({ kamion_gb: p.gb, ...tijelo })
        dalje(t('pitajVozaca.spremljeno', { gb: p.gb }))
      } catch (err) { setGreska(err.message || t('pv2.greska')) } finally { setRadi(false) }
    }
    return (
      <div className="karta no-print provjeri-zad" role="region" aria-label={t('pitajVozaca.naslov')}>
        <div className="provjeri-zad-glava"><strong>🚚 {t('pitajVozaca.naslov')}</strong></div>
        <div className="provjeri-zad-tekst">{(p.tekst && (p.tekst[jezik] || p.tekst.hr)) || t('pitajVozaca.tekst', { gb: p.gb })}</div>
        <input className="pretraga-input" style={{ marginTop: 8 }} value={ime} placeholder={t('provZad.traziVozaca')}
          aria-label={t('provZad.traziVozaca')} autoComplete="off"
          onChange={(e) => { setIme(e.target.value); setGreska('') }} />
        {!tocan && ponuda.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 6 }}>
            {ponuda.map((v) => (
              <button key={v.ime} type="button" className="btn sekund mali" style={{ textAlign: 'left' }}
                onClick={() => { setIme(v.ime); setGreska('') }}>
                {v.ime}
                <span className="meta"> · {(v.kamioni || []).length
                  ? (v.kamioni || []).map((x) => `🚚 ${x.kamion_gb}`).join(', ') : t('vozacKam.slobodan')}</span>
              </button>
            ))}
          </div>
        )}
        {q && !tocan && ponuda.length === 0 && <div className="meta" style={{ marginTop: 4 }}>{t('vozacKam.nemaPogodaka')}</div>}
        <div className="btn-red provjeri-zad-gumbi">
          <button className="btn" type="button" disabled={radi || !tocan} onClick={() => odgovori({ vozac: tocan.ime })}>
            {tocan ? t('pitajVozaca.vozi', { vozac: tocan.ime }) : t('pitajVozaca.spremi')}
          </button>
          <button className="btn sekund" type="button" disabled={radi} onClick={() => odgovori({ ne_znam: true })}>
            {t('pitajVozaca.neZnam')}
          </button>
        </div>
        {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
      </div>
    )
  }

  const spremi = async (e) => {
    e.preventDefault()
    if (!broj.trim()) return
    setRadi(true); setGreska('')
    try {
      await api.pitajBrojUpisi({ kamion_gb: p.gb, broj })
      dalje(t('pitajBroj.spremljeno', { gb: p.gb }))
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
