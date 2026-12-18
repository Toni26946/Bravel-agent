import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'
import { Spinner } from './ui'

// Nacrt upita JEDNOM dobavljaču (Toni 17.12.2026., hodogram naručivanja): adresa dobavljača se
// upiše jednom i pamti, tekst složi server (bez naših cijena i GB-a). Program mail NIKAD ne šalje
// sam — „Otvori u mailu" otvara nacrt u mail-programu skladištara (mailto:), „Kopiraj tekst"
// ga stavlja u međuspremnik. Nakon toga dijelovi dobiju oznaku „upit poslan".
const NASLOV = { hr: 'Upit za dijelove', en: 'Parts inquiry' }
const MAILTO_NAJVISE = 1800   // dulji tekst neki mail-programi odrežu → savjet „Kopiraj tekst"

export default function NacrtUpita({ dobavljac, dijelovi, email, onZatvori, onPromjena }) {
  const { t } = useT()
  const [jz, setJz] = useState('hr')
  const [tekst, setTekst] = useState(null)
  const [adresa, setAdresa] = useState(email || '')
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const ids = dijelovi.map((n) => n.id)

  useEffect(() => {
    setTekst(null)
    api.upitDobavljacima({ ids: ids.join(','), jezik: jz }).then((r) => setTekst(r.tekst || '')).catch((e) => setGreska(e.message))
  }, [jz, ids.join(',')])

  // Adresa se pamti čim je ispravno upisana (i prazna = obrisana); neispravna javi grešku.
  // Izlazak iz polja i klik na gumb dogode se u isti tren → oba čekaju ISTO spremanje (prije su
  // išla dva usporedna i jedno je javilo grešku iako je adresa spremljena).
  const uTijeku = useRef(null)
  const spremljena = useRef(email || '')
  const spremiAdresu = () => {
    const a = adresa.trim()
    if (uTijeku.current && uTijeku.current.a === a) return uTijeku.current.p
    if (a === spremljena.current) return Promise.resolve(true)
    const p = api.dobavljacEmail({ dobavljac, email: a })
      .then(() => { spremljena.current = a; onPromjena && onPromjena(); return true })
      .catch((e) => { setGreska(e.message); return false })
      .finally(() => { if (uTijeku.current && uTijeku.current.p === p) uTijeku.current = null })
    uTijeku.current = { a, p }
    return p
  }
  const oznaci = () => api.upitPoslan({ ids }).then(() => onPromjena && onPromjena()).catch(() => {})
  const uMail = async () => {
    setGreska(''); setPoruka('')
    if (!(await spremiAdresu())) return
    window.location.href = `mailto:${adresa.trim()}?subject=${encodeURIComponent(NASLOV[jz])}&body=${encodeURIComponent(tekst || '')}`
    oznaci()
    setPoruka(t('Pon.nacrtOtvoren'))
  }
  const kopiraj = async () => {
    setGreska(''); setPoruka('')
    if (!(await spremiAdresu())) return
    try { await navigator.clipboard.writeText(tekst || ''); oznaci(); setPoruka(t('Pon.nacrtKopiran')) }
    catch { setGreska(t('Pon.nacrtKopirajRucno')) }
  }

  return (
    <div className="nacrt-upita">
      {greska && <div className="greska">{greska}</div>}
      {poruka && <div className="uspjeh">{poruka}</div>}
      <div className="nu-red">
        <label htmlFor={'nu-adresa-' + ids[0]}>{t('Pon.nacrtPrima')}</label>
        <input id={'nu-adresa-' + ids[0]} type="email" inputMode="email" autoCapitalize="none" value={adresa} placeholder={t('Pon.nacrtAdresaPh')}
          onChange={(e) => setAdresa(e.target.value)} onBlur={() => { setGreska(''); spremiAdresu() }} />
      </div>
      <div className="meta">{t('Pon.nacrtAdresaPamti', { d: dobavljac })}</div>
      <div className="nu-red">
        <label>{t('Pon.nacrtNaslov')}</label>
        <b>{NASLOV[jz]}</b>
        <span className="nu-jezik">
          <button type="button" className={'btn mali' + (jz === 'hr' ? '' : ' sekund')} onClick={() => setJz('hr')}>Hrvatski</button>
          <button type="button" className={'btn mali' + (jz === 'en' ? '' : ' sekund')} onClick={() => setJz('en')}>English</button>
        </span>
      </div>
      {tekst === null ? <Spinner /> : (
        <textarea readOnly value={tekst} rows={Math.min(20, 9 + dijelovi.length * 3)} onFocus={(e) => e.target.select()} />
      )}
      {tekst && tekst.length > MAILTO_NAJVISE && <div className="meta">{t('Pon.nacrtDug')}</div>}
      <div className="btn-red">
        <button type="button" className="btn" disabled={tekst === null} onClick={uMail}>{t('Pon.nacrtUMail')}</button>
        <button type="button" className="btn sekund" disabled={tekst === null} onClick={kopiraj}>{t('Pon.nacrtKopiraj')}</button>
        <button type="button" className="btn sekund" onClick={onZatvori}>{t('common.odustani')}</button>
      </div>
      <div className="meta nu-napomena">{t('Pon.nacrtNeSalje')}</div>
    </div>
  )
}
