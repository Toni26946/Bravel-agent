import { useEffect, useMemo, useState } from 'react'
import Layout from '../Layout'
import { MobFilteri } from '../mobilno'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { PROVJERE, danaDo, hrDatum, klasa, istekZa } from '../pregledi'

export default function PregledVozila() {
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const [trazi, setTrazi] = useState('')
  const [samoIstek, setSamoIstek] = useState(false)
  const [sort, setSort] = useState({ col: null, dir: 1 })   // col: null=hitnost | 'broj' | k provjere
  const [aktivna, setAktivna] = useState(null)              // "<gb>|<k>" ćelija koja se trenutno uređuje
  const [odjavljena, setOdjavljena] = useState(false)       // prikaz samo odjavljenih (za vraćanje)
  const [mich, setMich] = useState('sve')                   // 🛞 filtar: sve | da | ne | bez
  const [poruka, setPoruka] = useState('')
  // Filtar po STATUSU vozila (Toni 14.12.2026.); odabir se pamti i pri povratku na stranicu.
  const [status, setStatusRaw] = useState(() => { try { return localStorage.getItem('pv_status') || 'sve' } catch { return 'sve' } })
  const setStatus = (s) => { setStatusRaw(s); try { localStorage.setItem('pv_status', s) } catch { /* privatni način */ } }

  const ucitaj = () => api.pregledi(odjavljena).then(setLista).catch((e) => { setGreska(e.message); setLista([]) })
  useEffect(() => { setLista(null); ucitaj() }, [odjavljena])

  const spremiLokalno = (gb, polja) => setLista((l) => l.map((v) => v.gb === gb ? { ...v, ...polja } : v))

  // Odjavljeno vozilo (Toni 26.11.2026.) nestaje s popisa i iz podsjetnika; „Vrati" ga vraća.
  const odjava = async (v, da) => {
    if (da && !window.confirm(t('pv.potvrdaOdjava', { gb: v.gb }))) return
    try {
      await api.odjaviVozilo(v.gb, da)
      setLista((l) => l.filter((x) => x.gb !== v.gb))
    } catch (e) { setGreska(e.message) }
  }

  // 🛞 Michelin DA/NE (Toni 08.12.2026.) — isti zapis kao Vozila → Michelin ugovor; sprema odmah.
  const ugovor = (v) => (v.michelin || {}).ugovor
  const promijeniMichelin = async (v, vrijednost) => {
    const u = vrijednost === 'da' ? true : vrijednost === 'ne' ? false : null
    setGreska(''); setPoruka('')
    try {
      const z = await api.michelinIzPregleda(v.gb, u)
      spremiLokalno(v.gb, { michelin: z.ugovor == null ? null : z })
      setPoruka(t('pv.michSpremljeno', { gb: v.gb, ug: u === true ? t('mu.da') : u === false ? t('mu.ne') : '—' }))
    } catch (e) { setGreska(e.message) }
  }

  const sortiraj = (col) => setSort((s) => s.col === col ? { col, dir: -s.dir } : { col, dir: 1 })

  const hitnost = (v) => Math.min(...PROVJERE.map((p) => {
    const d = danaDo(istekZa(v, p)); return d == null ? 1e9 : d
  }))
  const kljuc = (v, col) => {
    if (col === 'broj') { const n = parseInt(v.gb, 10); return isNaN(n) ? [1, String(v.gb)] : [0, n] }
    const p = PROVJERE.find((x) => x.k === col)
    const d = danaDo(istekZa(v, p)); return d == null ? 1e9 : d
  }

  // Statusi koji postoje na popisu + broj vozila uz svaki (redoslijed kao na ekranu Vozila).
  const STATUSI = ['aktivno', 'u_radionici', 'pokvareno', 'spremno', 'nezaduzeno', 'u_najmu', 'prodano']
  const brojPoStatusu = useMemo(() => {
    const m = {}
    ;(lista || []).forEach((v) => { m[v.status] = (m[v.status] || 0) + 1 })
    return m
  }, [lista])
  const statusi = [...STATUSI.filter((s) => brojPoStatusu[s]), ...Object.keys(brojPoStatusu).filter((s) => !STATUSI.includes(s))]
  // Zapamćeni status kojeg na popisu nema (npr. nitko nije „u najmu") → ne prazni popis, vrijedi „Svi".
  const aktivniStatus = status !== 'sve' && brojPoStatusu[status] ? status : 'sve'

  const redci = useMemo(() => {
    if (!lista) return []
    const q = trazi.trim().toLowerCase()
    let r = lista.slice()
    if (aktivniStatus !== 'sve') r = r.filter((v) => v.status === aktivniStatus)
    if (q) r = r.filter((v) => (`${v.vozilo || ''} ${v.gb} ${v.registracija || ''} ${v.vozac || ''}`).toLowerCase().includes(q))
    if (samoIstek) r = r.filter((v) => hitnost(v) <= 30)
    if (mich !== 'sve') r = r.filter((v) => (mich === 'da' && ugovor(v) === true)
      || (mich === 'ne' && ugovor(v) === false) || (mich === 'bez' && ugovor(v) == null))
    if (sort.col == null) {
      r.sort((a, b) => hitnost(a) - hitnost(b))
    } else {
      r.sort((a, b) => {
        const ka = kljuc(a, sort.col), kb = kljuc(b, sort.col)
        const cmp = Array.isArray(ka) ? (ka[0] - kb[0] || (ka[1] > kb[1] ? 1 : ka[1] < kb[1] ? -1 : 0)) : (ka - kb)
        return cmp * sort.dir
      })
    }
    return r
  }, [lista, trazi, samoIstek, sort, mich, aktivniStatus])

  const Sorter = ({ col, children }) => (
    <th className={col === 'broj' ? 'pv-vozilo pv-th' : 'pv-th'} onClick={() => sortiraj(col)}>
      {children}{sort.col === col ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}
    </th>
  )

  if (lista === null) return <Layout naslov={t('pv.naslov')}><Spinner /></Layout>

  return (
    <Layout naslov={t('pv.naslov')}>
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      {poruka && <div className="meta" style={{ color: '#1f8a5b', marginBottom: 8 }} onClick={() => setPoruka('')}>✓ {poruka}</div>}
      <div className="pv-alati">
        <input className="pv-trazi" placeholder={t('pv.trazi')} value={trazi} onChange={(e) => setTrazi(e.target.value)} />
        <MobFilteri aktivno={samoIstek || odjavljena || mich !== 'sve' || aktivniStatus !== 'sve'}
          sazetak={[aktivniStatus !== 'sve' && t('sv.' + aktivniStatus), samoIstek && t('pv.samoIstek'), odjavljena && t('pv.prikaziOdjavljena'), mich !== 'sve' && t({ da: 'pv.michDa', ne: 'pv.michNe', bez: 'pv.michBez' }[mich])].filter(Boolean).join(' · ')}>
        <select className="mu-filtar pv-status-filtar" aria-label={t('pv.statusFiltar')} value={aktivniStatus} onChange={(e) => setStatus(e.target.value)}>
          <option value="sve">{t('pv.statusSvi', { n: lista.length })}</option>
          {statusi.map((s) => <option key={s} value={s}>{t('sv.' + s)} ({brojPoStatusu[s]})</option>)}
        </select>
        <label className="pv-samo">
          <input type="checkbox" checked={samoIstek} onChange={(e) => setSamoIstek(e.target.checked)} />
          {t('pv.samoIstek')}
        </label>
        <label className="pv-samo">
          <input type="checkbox" checked={odjavljena} onChange={(e) => setOdjavljena(e.target.checked)} />
          {t('pv.prikaziOdjavljena')}
        </label>
        <select className="mu-filtar pv-mich-filtar" value={mich} onChange={(e) => setMich(e.target.value)}>
          <option value="sve">{t('pv.michSva')}</option>
          <option value="da">{t('pv.michDa')}</option>
          <option value="ne">{t('pv.michNe')}</option>
          <option value="bez">{t('pv.michBez')}</option>
        </select>
        </MobFilteri>
        <span className="pv-brojilo">{redci.length}</span>
      </div>

      <div className="pv-wrap">
        <table className="pv-tablica">
          <thead>
            <tr>
              <Sorter col="broj">{t('pv.vozilo')}</Sorter>
              <Sorter col="periodicki">{t('pv.periodicki')}</Sorter>
              <Sorter col="taho">{t('pv.taho')}</Sorter>
              <Sorter col="pp">{t('pv.pp')}</Sorter>
              <Sorter col="reg">{t('pv.reg')}</Sorter>
            </tr>
          </thead>
          <tbody>
            {redci.map((v) => (
              <tr key={v.gb}>
                <td className="pv-vozilo">
                  <div className="pv-naziv">{v.gb}</div>
                  <div className="pv-meta">{[v.vozilo, v.registracija].filter(Boolean).join(' · ')}</div>
                  {v.vozac && <div className="pv-vozac">🧑 {v.vozac}</div>}
                  {odjavljena && v.napomena && <div className="pv-meta">{v.napomena}</div>}
                  <select
                    className={'pv-mich ' + (ugovor(v) === true ? 'mu-da' : ugovor(v) === false ? 'mu-ne' : '')}
                    title={t('pv.michelin')} aria-label={t('pv.michelin')}
                    value={ugovor(v) === true ? 'da' : ugovor(v) === false ? 'ne' : ''}
                    onChange={(e) => promijeniMichelin(v, e.target.value)}
                  >
                    <option value="da">🛞 Michelin {t('mu.da')}</option>
                    <option value="ne">🛞 Michelin {t('mu.ne')}</option>
                    <option value="">🛞 Michelin —</option>
                  </select>
                  <button className="pv-odjava" onClick={() => odjava(v, !odjavljena)}>
                    {odjavljena ? t('pv.vrati') : t('pv.odjavljeno')}
                  </button>
                </td>
                {PROVJERE.map((p) => (
                  <Celija
                    key={p.k} v={v} p={p}
                    otvoren={aktivna === v.gb + '|' + p.k}
                    onOtvori={() => setAktivna(v.gb + '|' + p.k)}
                    onZatvori={() => setAktivna(null)}
                    onSpremi={spremiLokalno} onGreska={setGreska}
                  />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  )
}

function Celija({ v, p, otvoren, onOtvori, onZatvori, onSpremi, onGreska }) {
  const { t } = useT()
  // Upisuje se izravno „vrijedi do" (datum s potvrde), ne datum + interval.
  const [datum, setDatum] = useState(istekZa(v, p) || '')
  const [radi, setRadi] = useState(false)
  const [povijest, setPovijest] = useState(null)   // promjene ove provjere (staro → novo, tko, kada)

  // Kad se ćelija zatvori (npr. klikom na drugu), vrati polje na spremljenu vrijednost.
  useEffect(() => {
    if (!otvoren) setDatum(istekZa(v, p) || '')
  }, [otvoren, v, p])

  // Povijest promjena (od 08.12.2026. unos je samo ovdje, GS je arhiva).
  useEffect(() => {
    if (!otvoren) { setPovijest(null); return }
    const polja = [p.do, p.dp, p.ip].filter(Boolean)
    api.povijestPregleda(v.gb)
      .then((l) => setPovijest(l.filter((x) => polja.includes(x.polje))))
      .catch(() => setPovijest([]))
  }, [otvoren, v.gb, p])

  const istek = istekZa(v, p)
  const dana = danaDo(istek)

  const spremi = async () => {
    setRadi(true)
    try {
      const body = { [p.do]: datum || null }
      if (!datum && p.dp) body[p.dp] = null   // obrisano = nema roka (ne vraćaj stari izračun)
      await api.urediPregled(v.gb, body)
      onSpremi(v.gb, body)
      onZatvori()
    } catch (e) { onGreska(e.message) } finally { setRadi(false) }
  }

  if (otvoren) {
    return (
      <td className="pv-cel pv-edit" data-lbl={t(p.txt)}>
        <div className="pv-ed-lbl">{t('pv.vrijediDo')}</div>
        <div className="pv-ed-row">
          <input type="date" className="pv-ed-datum" value={datum || ''} onChange={(e) => setDatum(e.target.value)} autoFocus />
        </div>
        <div className="pv-btns">
          <button className="btn mali" onClick={spremi} disabled={radi}>{t('pv.spremi')}</button>
          <button className="btn sekund mali" onClick={onZatvori}>✕</button>
        </div>
        <div className="pv-povijest">
          <div className="pv-ed-lbl">{t('pv.povijest')}</div>
          {povijest === null ? <div className="pv-dana">…</div>
            : povijest.length === 0 ? <div className="pv-dana">{t('pv.nemaPovijesti')}</div>
            : povijest.slice(0, 8).map((x, i) => (
              <div key={i} className="pv-pov-red">
                <span className="pv-pov-kad">{hrDatum(String(x.kreiran).slice(0, 10))}</span>{' '}
                {x.polje === p.dp ? t('pv.datumProvjere') + ': ' : x.polje === p.ip ? t('pv.interval') + ': ' : ''}
                {x.polje === p.ip ? (x.staro || '—') : (x.staro ? hrDatum(x.staro) : '—')}
                {' → '}
                <b>{x.polje === p.ip ? (x.novo || '—') : (x.novo ? hrDatum(x.novo) : '—')}</b>
                <span className="pv-pov-tko">
                  {' · '}{(x.izvor || '').startsWith('GS') ? t('pv.izGs') : (x.korisnik || '')}
                </span>
              </div>
            ))}
        </div>
      </td>
    )
  }

  return (
    <td className={'pv-cel ' + klasa(dana)} onClick={onOtvori} title={t('pv.uredi')} data-lbl={t(p.txt)}>
      {istek ? (
        <>
          <div className="pv-istek">{hrDatum(istek)}</div>
          <div className="pv-dana">{dana < 0 ? t('pv.isteklo') : `${dana} ${t('pv.dana')}`}</div>
        </>
      ) : <div className="pv-dana">—</div>}
    </td>
  )
}
