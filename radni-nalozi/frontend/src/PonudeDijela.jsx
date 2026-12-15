import { useEffect, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

// Ponude za dio „za naručiti" (Toni 15.12.2026.): ponude dobavljača + cijene iz web trgovina
// (Allegro… — samo usporedba, program ništa ne kupuje). Najjeftinija (cijena × količina +
// dostava) je prva; skladištar je potvrđuje JEDNIM KLIKOM → dio je „naručeno" kod tog dobavljača.

export const WEB_PRAG = 100   // iznad ove cijene uz ponude dobavljača gledamo i web trgovine
const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const brojIz = (s) => { const v = parseFloat(String(s || '').replace(/\s/g, '').replace(',', '.')); return Number.isFinite(v) ? v : null }
const ZELENA = 'var(--zelena, #047857)'

const TRGOVINE = [
  { ime: 'Allegro', url: (q) => 'https://allegro.pl/listing?string=' + encodeURIComponent(q) },
  { ime: 'eBay', url: (q) => 'https://www.ebay.de/sch/i.html?_nkw=' + encodeURIComponent(q) },
  { ime: 'Google', url: (q) => 'https://www.google.com/search?q=' + encodeURIComponent(q) },
]
const PRAZNO = { dobavljac: '', cijena: '', dostava: '', rok: '', link: '', izvor: 'dobavljac' }

export default function PonudeDijela({ n, podaci, onPromjena, onNaruceno, naGresku }) {
  const { t } = useT()
  const [otv, setOtv] = useState(false)
  const [radi, setRadi] = useState(false)
  const [f, setF] = useState(PRAZNO)
  const [procjena, setProcjena] = useState(undefined)   // procijenjena cijena dijela (za prag 100 €)
  const ponude = (podaci && podaci.ponude) || []
  const naj = ponude[0]
  const jmj = n.jmj || 'kom'

  useEffect(() => {
    if (!otv || procjena !== undefined) return
    api.stanjeDijela({ sifra: n.sifra, kataloski: n.kataloski, naziv: n.naziv })
      .then((r) => setProcjena(r && r.cijena != null ? r.cijena : null)).catch(() => setProcjena(null))
  }, [otv])

  const izvrsi = async (fn, nakon) => {
    setRadi(true); naGresku('')
    try { const r = await fn(); nakon && nakon(r) } catch (e) { naGresku(e.message) } finally { setRadi(false) }
  }
  const dodaj = () => {
    const cijena = brojIz(f.cijena)
    if (!f.dobavljac.trim()) return naGresku(t('Pon.upisiDobavljaca'))
    if (!(cijena > 0)) return naGresku(t('Pon.upisiCijenu'))
    return izvrsi(() => api.dodajPonudu(n.id, {
      dobavljac: f.dobavljac.trim(), cijena, dostava: brojIz(f.dostava), rok_dana: brojIz(f.rok) ? Math.round(brojIz(f.rok)) : null,
      link: f.link.trim() || null, izvor: f.izvor,
    }), (r) => { setF(PRAZNO); onPromjena(n.id, r) })
  }
  const obrisi = (p) => izvrsi(() => api.obrisiPonudu(p.id), (r) => onPromjena(n.id, r))
  const potvrdi = (p) => izvrsi(() => api.potvrdiPonudu(p.id), () => onNaruceno(n, p))

  const upit = (n.kataloski || n.naziv || '').trim()
  const skupo = (procjena != null && procjena > WEB_PRAG) || ponude.some((p) => p.cijena > WEB_PRAG)
  const polje = { minWidth: 0, flex: '1 1 90px' }

  return (
    <div className="pon-blok" style={{ marginTop: 6, padding: '6px 8px', borderRadius: 8, background: 'var(--bg2, rgba(0,0,0,.03))' }}>
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        {naj ? (
          <span style={{ flex: '1 1 160px' }}>
            💶 <b style={{ color: ZELENA }}>{t('Pon.najjeftinija')}: {naj.dobavljac} · {eur(naj.ukupno)}</b>
            <span className="meta"> · {t('Pon.odPonuda', { n: ponude.length })}</span>
          </span>
        ) : <span className="meta" style={{ flex: '1 1 160px' }}>💶 {t('Pon.nemaPonuda')}</span>}
        {naj && <button className="btn mali" disabled={radi} onClick={() => potvrdi(naj)}>{t('Pon.btnNaruciKod', { d: naj.dobavljac })}</button>}
        <button type="button" className="btn sekund mali" onClick={() => setOtv(!otv)}>{otv ? '▾' : '▸'} {t('Pon.ponude', { n: ponude.length })}</button>
      </div>
      {otv && (
        <div style={{ marginTop: 6 }}>
          {ponude.map((p, i) => (
            <div key={p.id} style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', padding: '4px 0', borderTop: i ? '1px solid var(--line, #ddd)' : 'none' }}>
              <span style={{ flex: '1 1 180px' }}>
                {p.izvor === 'web' ? '🌐 ' : ''}<b>{p.dobavljac}</b>
                {i === 0 && <span className="bn-znacka" style={{ color: ZELENA, background: '#dcfce7', marginLeft: 6 }}>{t('Pon.najjeftinija')}</span>}
                <div className="meta">
                  {eur(p.cijena)} / {jmj}{p.dostava ? ` + ${t('Pon.dostava')} ${eur(p.dostava)}` : ''} = <b>{eur(p.ukupno)}</b>
                  {p.rok_dana ? ` · ${t('Pon.rokDana', { n: p.rok_dana })}` : ''}
                  {p.link ? <> · <a href={p.link} target="_blank" rel="noreferrer">{t('Pon.link')} ↗</a></> : null}
                </div>
              </span>
              {i > 0 && <button className="btn sekund mali" disabled={radi} onClick={() => potvrdi(p)}>{t('Pon.btnNaruciOvdje')}</button>}
              <button type="button" className="btn sekund mali" disabled={radi} title={t('Pon.obrisi')} onClick={() => obrisi(p)}>×</button>
            </div>
          ))}
          {upit && (
            <div style={{ marginTop: 6, padding: '6px 8px', borderRadius: 6, border: skupo ? '1px solid var(--narancasta, #b45309)' : '1px dashed var(--line, #ddd)' }}>
              <div className="meta" style={{ fontWeight: skupo ? 700 : 400, color: skupo ? 'var(--narancasta, #b45309)' : undefined }}>
                {skupo ? t('Pon.webSkupo', { p: WEB_PRAG }) : t('Pon.web')}
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 4 }}>
                {TRGOVINE.map((s) => (
                  <a key={s.ime} className="btn sekund mali" href={s.url(upit)} target="_blank" rel="noreferrer"
                    onClick={() => setF((x) => ({ ...x, dobavljac: s.ime === 'Google' ? x.dobavljac : s.ime, izvor: 'web' }))}>🔎 {s.ime}</a>
                ))}
              </div>
              <div className="meta" style={{ marginTop: 4 }}>{t('Pon.webUputa')}</div>
            </div>
          )}
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8, alignItems: 'center' }}>
            <select value={f.izvor} onChange={(e) => setF({ ...f, izvor: e.target.value })} style={{ flex: '0 0 auto' }} aria-label={t('Pon.izvor')}>
              <option value="dobavljac">{t('Pon.izvorDobavljac')}</option>
              <option value="web">{t('Pon.izvorWeb')}</option>
            </select>
            <input value={f.dobavljac} placeholder={f.izvor === 'web' ? t('Pon.phTrgovina') : t('Pon.phDobavljac')} onChange={(e) => setF({ ...f, dobavljac: e.target.value })} style={{ ...polje, flex: '2 1 140px' }} />
            <input value={f.cijena} inputMode="decimal" placeholder={t('Pon.phCijena', { jmj })} onChange={(e) => setF({ ...f, cijena: e.target.value })} style={polje} />
            <input value={f.dostava} inputMode="decimal" placeholder={t('Pon.phDostava')} onChange={(e) => setF({ ...f, dostava: e.target.value })} style={polje} />
            <input value={f.rok} inputMode="numeric" placeholder={t('Pon.phRok')} onChange={(e) => setF({ ...f, rok: e.target.value })} style={polje} />
            <input value={f.link} placeholder={t('Pon.phLink')} onChange={(e) => setF({ ...f, link: e.target.value })} style={{ ...polje, flex: '2 1 160px' }} />
            <button className="btn mali" disabled={radi} onClick={dodaj}>{t('Pon.btnDodaj')}</button>
          </div>
          <div className="meta" style={{ marginTop: 4 }}>{t('Pon.cijenaNapomena')}</div>
        </div>
      )}
    </div>
  )
}
