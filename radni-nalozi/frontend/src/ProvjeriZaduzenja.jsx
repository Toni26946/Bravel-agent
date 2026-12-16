// 🔎 PROVJERI ZADUŽENJA — žuta kartica na vrhu Prikapčanja (Karthick, Toni 16.12.2026.).
// Flota uspoređuje zaduženje vozač ↔ kamion s Mobilisisom; ovdje se kamioni rješavaju jedan po
// jedan (svi odjednom, bez dnevnog limita). Spremanje ide kroz ISTO zaduženje kao ✎ kod vozača
// u popisu (uz `razrijesi` — Flota prepozna puno ime iz Mobilisisa); kad se zaduženje slaže, kamion
// nestane s Flotina popisa. Flota bilježi prikazano / uzeo / upisao / ostavio. Ništa ne blokira.
import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

const kljucIme = (s) => (s || '').toString().toLowerCase().normalize('NFD')
  .replace(/[̀-ͯ]/g, '').replace(/\s+/g, ' ').trim()
// „Elvir Thaqi” (Mobilisis) = „Thaqi Elvir” (evidencija djelatnika)
const kljucRijeci = (s) => kljucIme(s).split(' ').sort().join(' ')

// „2026-12-15”, „2026-12-15T08:00” ili „15.12.2026.” → „15.12.”
export function datumKratko(d) {
  const s = String(d || '')
  let m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s)
  if (m) return `${m[3]}.${m[2]}.`
  m = /^(\d{1,2})\.(\d{1,2})\./.exec(s)
  return m ? `${m[1].padStart(2, '0')}.${m[2].padStart(2, '0')}.` : ''
}

// Vozač s popisa evidencije koji odgovara imenu iz Mobilisisa (točno ili obrnut redoslijed riječi).
export function nadjiVozaca(vozaci, ime) {
  if (!ime) return null
  const k = kljucIme(ime), r = kljucRijeci(ime)
  return (vozaci || []).find((v) => kljucIme(v.ime) === k)
    || (vozaci || []).find((v) => kljucRijeci(v.ime) === r) || null
}

// Tekst kartice na jeziku korisnika, iz polja Flote (Flotin gotov tekst samo kad nema podataka).
export function tekstKartice(t, k, vozaci) {
  const zad = k.zaduzen && k.zaduzen.ime
  const mob = k.mobilisis && k.mobilisis.ime
  const dijelovi = []
  // vožnja s vozačem iz Mobilisisa, a bez nje zadnja vožnja kamiona
  const vz = (k.mobilisis && (k.mobilisis.datum || k.mobilisis.km != null)) ? k.mobilisis : k.zadnja_voznja
  if (vz) {
    const d = datumKratko(vz.datum)
    if (d) dijelovi.push(d)
    if (vz.km != null && vz.km !== '') dijelovi.push(`${Number(vz.km).toLocaleString('hr-HR')} km`)
  }
  const opis = dijelovi.length ? ` (${dijelovi.join(', ')})` : ''
  const od = k.zaduzen && datumKratko(k.zaduzen.od) ? t('provZad.od', { od: datumKratko(k.zaduzen.od) }) : ''
  if (k.vrsta === 'isti_na_vise' && zad && (k.isti_vozac_na || []).length) {
    return t('provZad.istiNaVise', { vozac: zad, kamioni: k.isti_vozac_na.join(', ') })
  }
  if (zad && mob && kljucRijeci(zad) !== kljucRijeci(mob)) return t('provZad.razlicito', { zad, od, mob, opis })
  if (!zad && mob) return t('provZad.nemaVozaca', { mob, opis })
  if (zad && !mob) return t('provZad.nemaUMobilisisu', { zad, od, opis })
  if (!zad && !mob) return t('provZad.nigdje', { opis })
  return k.tekst || t('provZad.provjeri')
}

// Dodatna napomena: vozač iz Mobilisisa je sada zadužen na drugom kamionu.
function napomenaKartice(t, jezik, k, vozaci) {
  if (jezik === 'hr' && k.napomena) return k.napomena
  const mob = k.mobilisis && k.mobilisis.ime
  const v = nadjiVozaca(vozaci, mob)
  const kam = ((v && v.kamioni) || []).map((x) => x.kamion_gb).filter((g) => String(g) !== String(k.gb))
  return kam.length ? t('provZad.naDrugom', { vozac: v.ime, kamioni: kam.join(', '), gb: k.gb }) : ''
}

export default function ProvjeriZaduzenja({ onPromjena }) {
  const { t, jezik } = useT()
  const [popis, setPopis] = useState(null)
  const [ukupno, setUkupno] = useState(0)
  const [vozaci, setVozaci] = useState([])
  const [drugi, setDrugi] = useState(false)     // otvoren izbor drugog vozača
  const [ime, setIme] = useState('')
  const [sukob, setSukob] = useState(null)      // { vozac, kamioni }
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const prikazano = useRef(new Set())

  useEffect(() => {
    let ziv = true
    // Flota ne odgovara ili još nema popisa → kartice nema (ništa se ne javlja).
    api.provjeriZaduzenja()
      .then((r) => { if (ziv) { const p = r.kamioni || []; setPopis(p); setUkupno(p.length) } })
      .catch(() => { if (ziv) setPopis([]) })
    api.vozaciIzbor().then((r) => { if (ziv) setVozaci(r.vozaci || []) }).catch(() => {})
    return () => { ziv = false }
  }, [])

  const k = popis && popis.length ? popis[0] : null
  // Flotin dnevnik: koji je slučaj prikazan (jednom po kamionu dok je stranica otvorena)
  useEffect(() => {
    if (!k || prikazano.current.has(k.gb)) return
    prikazano.current.add(k.gb)
    api.provjeriZaduzenjaIshod({ kamion_gb: k.gb, ishod: 'prikazano', potpis: k.potpis }).catch(() => {})
  }, [k && k.gb])

  if (!k) return null
  const redni = ukupno - popis.length + 1
  const mob = k.mobilisis && k.mobilisis.ime
  const zad = k.zaduzen && k.zaduzen.ime
  // „Uzmi” samo kad Flota da ime (uzmi_vozac); prazno → samo „Upiši vozača” / „Ostavi kako je”
  const nudiMob = !!mob && !!k.uzmi_vozac && (!zad || kljucRijeci(zad) !== kljucRijeci(mob))
  const izbor = drugi || !nudiMob
  const napomena = napomenaKartice(t, jezik, k, vozaci)

  const q = kljucIme(ime)
  const tocan = (vozaci || []).find((v) => kljucIme(v.ime) === q)
  const ponuda = (vozaci || []).filter((v) => q && kljucIme(v.ime).includes(q)).slice(0, 6)

  const sljedeci = () => {
    setPopis((p) => (p || []).slice(1))
    setDrugi(false); setIme(''); setSukob(null); setGreska('')
  }
  const spremi = async (vozac, potvrdi = false, ishod = 'uzeo') => {
    setRadi(true); setGreska('')
    try {
      await api.urediVozacaKamiona({ kamion_gb: k.gb, vrsta: 'stalno', vozac, potvrdi, premjesti: true, razrijesi: true })
      api.provjeriZaduzenjaIshod({ kamion_gb: k.gb, ishod, potpis: k.potpis }).catch(() => {})
      sljedeci()
      onPromjena && onPromjena()
    } catch (e) {
      if (e.status === 409 && e.detalj && Array.isArray(e.detalj.sukobi) && e.detalj.sukobi.length) {
        setSukob({ vozac, ishod, kamioni: e.detalj.sukobi.map((s) => s.kamion_gb).join(', ') })
      } else setGreska(e.message || t('pv2.greska'))
    } finally { setRadi(false) }
  }
  const ostavi = async () => {
    setRadi(true); setGreska('')
    try {
      await api.provjeriZaduzenjaIshod({ kamion_gb: k.gb, ishod: 'ostavio', potpis: k.potpis })
      sljedeci()
    } catch (e) { setGreska(e.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  return (
    <div className="karta no-print provjeri-zad" role="region" aria-label={t('provZad.naslov')}>
      <div className="provjeri-zad-glava">
        <strong>🔎 {t('provZad.naslov')}</strong>
        <span className="meta">{t('provZad.brojac', { n: redni, od: ukupno })}</span>
      </div>
      <div className="provjeri-zad-tekst"><strong>GB {k.gb}</strong> – {tekstKartice(t, k, vozaci)}</div>
      {napomena && <div className="meta" style={{ marginTop: 4 }}>ℹ {napomena}</div>}

      {sukob ? (
        <>
          <div className="greska" style={{ marginTop: 8 }}>{t('provZad.sukob', { vozac: sukob.vozac, kamioni: sukob.kamioni, gb: k.gb })}</div>
          <div className="btn-red provjeri-zad-gumbi">
            <button className="btn" disabled={radi} onClick={() => spremi(sukob.vozac, true, sukob.ishod)}>{t('provZad.premjesti', { kamioni: sukob.kamioni })}</button>
            <button className="btn sekund" disabled={radi} onClick={() => setSukob(null)}>{t('prikapcanje.odustani')}</button>
          </div>
        </>
      ) : izbor ? (
        <>
          <input className="pretraga-input" style={{ marginTop: 8 }} value={ime} placeholder={t('provZad.traziVozaca')}
            aria-label={t('provZad.traziVozaca')} autoFocus={drugi}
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
            <button className="btn" disabled={radi || !tocan} onClick={() => spremi(tocan.ime, false, 'upisao')}>
              {tocan ? t('provZad.upisiIme', { vozac: tocan.ime }) : t('provZad.upisi')}
            </button>
            {drugi && <button className="btn sekund" disabled={radi} onClick={() => { setDrugi(false); setIme('') }}>{t('prikapcanje.odustani')}</button>}
            <button className="btn sekund" disabled={radi} onClick={ostavi}>{t('provZad.ostavi')}</button>
          </div>
        </>
      ) : (
        <div className="btn-red provjeri-zad-gumbi">
          <button className="btn" disabled={radi} onClick={() => spremi(k.uzmi_vozac)}>
            ✓ {t('provZad.uzmi', { vozac: mob })}
          </button>
          <button className="btn sekund" disabled={radi} onClick={() => setDrugi(true)}>{t('provZad.drugi')}</button>
          <button className="btn sekund" disabled={radi} onClick={ostavi}>{t('provZad.ostavi')}</button>
        </div>
      )}
      {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
      <p className="meta" style={{ margin: '8px 0 0', fontSize: '0.85em' }}>{t('provZad.podnozje')}</p>
    </div>
  )
}
