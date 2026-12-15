import { useEffect, useState } from 'react'
import { api } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'

// Upit dobavljačima + uvoz pristigle ponude (Toni 15.12.2026.). Tekst upita se samo PRIPREMA
// (kataloški broj, količina, vozilo i broj šasije; bez naših cijena) — program ga NE šalje.
// Pristigla ponuda se zalijepi (tekst ili stupci iz Excela) → sustav prepozna kataloške
// brojeve s popisa i cijene, skladištar pregleda i spremi.

const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const dHR = (d) => (d ? String(d).slice(0, 10).split('-').reverse().join('.') + '.' : '')
const brojIz = (s) => { const v = parseFloat(String(s ?? '').replace(/\s/g, '').replace(',', '.')); return Number.isFinite(v) ? v : null }

export default function UpitDobavljacima({ onZatvori, onSpremljeno }) {
  const { t, jezik } = useT()
  const [jz, setJz] = useState(jezik === 'hr' ? 'hr' : 'en')
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [kopirano, setKopirano] = useState(false)
  // uvoz ponude
  const [dob, setDob] = useState('')
  const [rok, setRok] = useState('')
  const [dostava, setDostava] = useState('')
  const [tekst, setTekst] = useState('')
  const [pregled, setPregled] = useState(null)
  const [radi, setRadi] = useState(false)
  const [poruka, setPoruka] = useState('')

  useEffect(() => {
    setData(null)
    api.upitDobavljacima({ jezik: jz }).then(setData).catch((e) => setGreska(e.message))
  }, [jz])

  const kopiraj = async () => {
    try { await navigator.clipboard.writeText(data.tekst); setKopirano(true); setTimeout(() => setKopirano(false), 2500) } catch { /* nema dozvole — tekst se može označiti ručno */ }
  }
  const pregledaj = async () => {
    setGreska(''); setPoruka(''); setRadi(true)
    try { const r = await api.uvozPonudaPregled(tekst); setPregled((r.stavke || []).map((s) => ({ ...s, unos: s.cijena != null ? String(s.cijena).replace('.', ',') : '' }))) } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  const spremi = async () => {
    if (!dob.trim()) return setGreska(t('Pon.upisiDobavljaca'))
    const stavke = (pregled || []).map((s) => ({ narudzba_id: s.narudzba_id, cijena: brojIz(s.unos) })).filter((s) => s.cijena > 0)
    if (!stavke.length) return setGreska(t('Pon.upisiCijenu'))
    setGreska(''); setRadi(true)
    try {
      const r = await api.uvozPonuda({ dobavljac: dob.trim(), rok_dana: brojIz(rok) ? Math.round(brojIz(rok)) : null, dostava: brojIz(dostava), stavke })
      setPoruka(t('Pon.uvozSpremljeno', { n: r.spremljeno, d: dob.trim() }))
      setPregled(null); setTekst(''); setDob(''); setRok(''); setDostava('')
      onSpremljeno && onSpremljeno()
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  const stavke = (data && data.stavke) || []
  const sPovijescu = stavke.filter((s) => (s.prije || []).length || s.zadnja_nabavna)
  const dobavljaci = (data && data.dobavljaci) || []

  return (
    <div className="karta" style={{ marginBottom: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <h3 style={{ margin: 0 }}>{t('Pon.upitNaslov')}</h3>
        <button type="button" className="btn sekund mali" onClick={onZatvori}>{t('Pon.zatvori')}</button>
      </div>
      {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
      {poruka && <div className="uspjeh" style={{ marginTop: 6 }}>{poruka}</div>}
      {data === null ? <Spinner /> : stavke.length === 0 ? <p className="meta">{t('Pon.nemaZaNaruciti')}</p> : (
        <>
          <p className="meta" style={{ margin: '6px 0' }}>{t('Pon.upitOpis', { n: stavke.length })}</p>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
            <button type="button" className={'btn mali' + (jz === 'hr' ? '' : ' sekund')} onClick={() => setJz('hr')}>Hrvatski</button>
            <button type="button" className={'btn mali' + (jz === 'en' ? '' : ' sekund')} onClick={() => setJz('en')}>English</button>
            <button type="button" className="btn mali" style={{ marginLeft: 'auto' }} onClick={kopiraj}>{kopirano ? '✓ ' + t('Tok.kopirano') : t('Pon.btnKopiraj')}</button>
          </div>
          <textarea readOnly value={data.tekst} rows={Math.min(16, 5 + stavke.length * 2)} style={{ width: '100%', boxSizing: 'border-box', fontFamily: 'inherit' }} onFocus={(e) => e.target.select()} />
          <div className="meta" style={{ marginTop: 4, fontWeight: 700 }}>{t('Pon.neSaljeSe')}</div>

          {sPovijescu.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <b>{t('Pon.vecIsporucili')}</b>
              {sPovijescu.map((s) => (
                <div key={s.id} className="meta" style={{ marginTop: 2 }}>
                  <b>{s.naziv || s.kataloski}</b>{s.kataloski && s.naziv ? ` (${s.kataloski})` : ''}:{' '}
                  {s.zadnja_nabavna ? <><b>{t('Pon.zadnjaNabavna', { c: eur(s.zadnja_nabavna.cijena) })}</b>{s.zadnja_nabavna.dobavljac ? ` (${s.zadnja_nabavna.dobavljac}${s.zadnja_nabavna.datum ? ' · ' + dHR(s.zadnja_nabavna.datum) : ''})` : ''}{(s.prije || []).length ? ' — ' + t('Pon.poDobavljacu') + ' ' : ''}</> : null}
                  {(s.prije || []).map((p) => `${p.dobavljac} ${eur(p.cijena)}${p.datum ? ' · ' + dHR(p.datum) : ''}${p.izvor === 'cjenik' ? ' · ' + t('Pon.cjenik') : ''}`).join('; ')}
                </div>
              ))}
              <div className="meta" style={{ marginTop: 2 }}>{t('Pon.povijestInterno')}</div>
            </div>
          )}
          {dobavljaci.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <b>{t('Pon.dobavljaci')}</b>
              <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 4 }}>
                {dobavljaci.map((d) => (
                  <button key={d.dobavljac} type="button" className={'btn mali' + (d.dijelova ? '' : ' sekund')} title={d.zadnja_kupnja ? t('Pon.zadnjaKupnja', { d: dHR(d.zadnja_kupnja) }) : ''} onClick={() => setDob(d.dobavljac)}>
                    {d.dobavljac}{d.dijelova ? ` (${d.dijelova})` : ''}
                  </button>
                ))}
              </div>
              <div className="meta" style={{ marginTop: 2 }}>{t('Pon.dobavljaciOpis')}</div>
            </div>
          )}

          <div style={{ marginTop: 14, paddingTop: 10, borderTop: '1px solid var(--line, #ddd)' }}>
            <b>{t('Pon.uvozNaslov')}</b>
            <p className="meta" style={{ margin: '2px 0 6px' }}>{t('Pon.uvozOpis')}</p>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
              <input value={dob} placeholder={t('Pon.phDobavljac')} onChange={(e) => setDob(e.target.value)} style={{ flex: '2 1 180px', minWidth: 0 }} />
              <input value={rok} inputMode="numeric" placeholder={t('Pon.phRok')} onChange={(e) => setRok(e.target.value)} style={{ flex: '1 1 90px', minWidth: 0 }} />
              <input value={dostava} inputMode="decimal" placeholder={t('Pon.phDostava')} onChange={(e) => setDostava(e.target.value)} style={{ flex: '1 1 90px', minWidth: 0 }} />
            </div>
            <textarea value={tekst} rows={4} placeholder={t('Pon.phZalijepi')} onChange={(e) => { setTekst(e.target.value); setPregled(null) }} style={{ width: '100%', boxSizing: 'border-box', fontFamily: 'inherit' }} />
            <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
              <button type="button" className="btn sekund mali" disabled={radi || !tekst.trim()} onClick={pregledaj}>{t('Pon.btnPregledaj')}</button>
            </div>
            {pregled && (pregled.length === 0 ? <p className="meta">{t('Pon.nistaPrepoznato')}</p> : (
              <div style={{ marginTop: 8, overflowX: 'auto' }}>
                <table className="skl-tablica">
                  <thead><tr><th>{t('Tok.thDio')}</th><th>{t('Tok.thKat')}</th><th className="num">{t('Tok.thKol')}</th><th>{t('Pon.thCijena')}</th></tr></thead>
                  <tbody>
                    {pregled.map((s, i) => (
                      <tr key={s.narudzba_id}>
                        <td>{s.naziv || '—'}{s.gb ? <span className="meta"> · GB {s.gb}</span> : ''}<div className="meta">{s.red}</div></td>
                        <td>{s.kataloski}</td>
                        <td className="num">{String(s.kolicina).replace('.', ',')} {s.jmj}</td>
                        <td><input value={s.unos} inputMode="decimal" style={{ width: 90 }} onChange={(e) => setPregled((p) => p.map((x, j) => (j === i ? { ...x, unos: e.target.value } : x)))} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="meta" style={{ margin: '4px 0' }}>{t('Pon.provjeriCijene')}</div>
                <button type="button" className="btn mali" disabled={radi} onClick={spremi}>{t('Pon.btnSpremiPonude', { n: pregled.filter((s) => brojIz(s.unos) > 0).length })}</button>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
