import { useEffect, useMemo, useState } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import { jeSamoEvidencija } from '../moduli'
import { praznici, rasponRadnika, statusDana } from '../evidencijaBoje'

const fmt = (n) => {
  const v = Number(n || 0)
  if (!v) return ''
  return v.toLocaleString('hr-HR', { maximumFractionDigits: 2 })
}
const iso = (g, m, d) => `${g}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
const r2 = (n) => Math.round((n || 0) * 100) / 100

// "8" → "08:00", "830" → "08:30", "8:5" → "08:05", "24" → "24:00", "" → ""
function normVrijeme(s) {
  const t = String(s || '').trim()
  if (!t) return ''
  let h, m
  if (t.includes(':')) {
    const [a, b] = t.split(':'); h = parseInt(a, 10); m = parseInt(b || '0', 10)
  } else {
    const c = t.replace(/\D/g, '')
    if (c.length <= 2) { h = parseInt(c, 10); m = 0 }
    else if (c.length === 3) { h = parseInt(c.slice(0, 1), 10); m = parseInt(c.slice(1), 10) }
    else { h = parseInt(c.slice(0, 2), 10); m = parseInt(c.slice(2, 4), 10) }
  }
  if (isNaN(h)) return ''
  if (isNaN(m)) m = 0
  if (h >= 24) return '24:00'   // kraj dana (teren cijeli dan = 00:00–24:00)
  h = Math.max(0, h); m = Math.min(59, Math.max(0, m))
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}
function minute(hhmm) {
  if (!hhmm) return null
  const [h, m] = hhmm.split(':'); return parseInt(h, 10) * 60 + parseInt(m, 10)
}
const PRAG_2H = 2   // dan se broji u "2h+" ako je prekovremenih ≥ ovoliko sati
const SUBOTA = 6    // dow: 6 = subota
const FAKTOR_SUBOTA = 1.5

// Lokalni izračun (isti kao na serveru) za trenutni prikaz. Subota u radioni:
// nema prekovremenih, SVI sati su redovni ×1,5 (tako se i sprema u bazu).
function izracun(od, doo, kod, subota) {
  const a = minute(od), b0 = minute(doo)
  let uk = 0
  if (a != null && b0 != null) { let b = b0; if (b < a) b += 24 * 60; uk = Math.max(0, b - a) / 60 }
  if (kod === 'TER') return { sati: r2(uk), redovni: 0, prekovremeni: 0, teren: r2(uk) }
  if (kod === 'OD') return { sati: 0, redovni: 0, prekovremeni: 0, teren: 0 }
  if (a == null || b0 == null) return { sati: 0, redovni: 0, prekovremeni: 0, teren: 0 }
  if (subota) return { sati: r2(uk), redovni: r2(uk * FAKTOR_SUBOTA), prekovremeni: 0, teren: 0 }
  return { sati: r2(uk), redovni: r2(Math.min(uk, 8)), prekovremeni: r2(Math.max(0, uk - 8)), teren: 0 }
}

// Obračunski sati za jedan dan u RADIONI (kod je prazan): samo REDOVNI sati.
// Subota je u bazi VEĆ ×1,5, pa se ovdje ne množi ponovno. Prekovremeni,
// teren (TER) i izostanci (GO/BO/PD/OD) ne ulaze.
function danObrSati(d) {
  if (!d || d.kod) return 0
  const red = d.redovni || 0
  return red > 0 ? red : 0
}

function zbroji(r) {
  let redovno = 0, prekovremeni = 0, teren = 0, radni_dani = 0, go = 0, bo = 0, pd = 0, prekovremeni_2h = 0
  for (const k in r.dani) {
    const d = r.dani[k]
    redovno += d.redovni || 0; prekovremeni += d.prekovremeni || 0; teren += d.teren || 0
    if ((d.redovni || 0) > 0 || (d.prekovremeni || 0) > 0 || (d.teren || 0) > 0) radni_dani += 1
    if ((d.prekovremeni || 0) >= PRAG_2H) prekovremeni_2h += 1
    if (d.kod === 'GO') go += 1; else if (d.kod === 'BO') bo += 1; else if (d.kod === 'PD') pd += 1
  }
  return { ...r, redovno: r2(redovno), prekovremeni: r2(prekovremeni), teren: r2(teren), radni_dani, prekovremeni_2h, go, bo, pd, ukupno_redovnih: r2(redovno) }
}

export default function EvidencijaRV() {
  const { t } = useT()
  const { korisnik } = useAuth()
  // „Samo radno vrijeme" (plaće): samo gleda — bez upisa i bez kartice privatnih uzimanja.
  const samoCitanje = jeSamoEvidencija(korisnik)
  const danas = new Date()
  const [godina, setGodina] = useState(danas.getFullYear())
  const [mjesec, setMjesec] = useState(danas.getMonth() + 1)   // 1–12
  const [podaci, setPodaci] = useState(null)
  const [greska, setGreska] = useState('')
  const [tab, setTab] = useState('sati')   // 'sati' | 'uzimanja'

  const ucitaj = () => {
    setPodaci(null)
    api.evidencijaMjesec(godina, mjesec).then(setPodaci).catch((e) => { setGreska(e.message); setPodaci({ radnici: [], dana_u_mjesecu: 0 }) })
  }
  useEffect(ucitaj, [godina, mjesec])

  const dani = useMemo(() => {
    const n = podaci?.dana_u_mjesecu || 0
    const praz = praznici(godina)
    return Array.from({ length: n }, (_, i) => {
      const d = i + 1
      const dow = new Date(godina, mjesec - 1, d).getDay()
      const datum = iso(godina, mjesec, d)
      return { d, dow, vikend: dow === 0 || dow === 6, praznik: praz.has(datum), datum }
    })
  }, [podaci, godina, mjesec])
  const danasIso = iso(danas.getFullYear(), danas.getMonth() + 1, danas.getDate())

  // Mjesečni obračunski sati radnika (radiona, subota ×1,5). Samo prikaz.
  const obrSati = (r) => r2(dani.reduce((s, x) => s + danObrSati(r.dani[x.datum]), 0))

  const promijeniMjesec = (delta) => {
    let m = mjesec + delta, g = godina
    if (m < 1) { m = 12; g -= 1 }
    if (m > 12) { m = 1; g += 1 }
    setGodina(g); setMjesec(m)
  }

  const izvoz = async () => {
    try {
      const blob = await api.preuzmiEvidencijuExcel(godina, mjesec)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = `evidencija-${godina}-${String(mjesec).padStart(2, '0')}.xlsx`
      document.body.appendChild(a); a.click(); a.remove()
      URL.revokeObjectURL(url)
    } catch (e) { setGreska(e.message) }
  }

  // Ćelija je spremila → ažuriraj lokalno stanje (bez ponovnog dohvata).
  const naSpremljeno = (korisnik_id, datum, dan) => {
    setPodaci((p) => {
      if (!p) return p
      const radnici = p.radnici.map((r) => {
        if (r.korisnik_id !== korisnik_id) return r
        const dani2 = { ...r.dani }
        const prazan = !dan || (!dan.od && !dan.do && !dan.kod && !(dan.teren > 0))
        if (prazan) delete dani2[datum]; else dani2[datum] = dan
        return zbroji({ ...r, dani: dani2 })
      })
      return { ...p, radnici }
    })
  }

  const akcija = (
    <button className="btn mali" onClick={izvoz} disabled={!podaci?.radnici?.length}>{t('ev.izvoz')}</button>
  )

  return (
    <Layout naslov={t('ev.naslov')} akcija={akcija}>
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}

      <div className="ev-alati">
        <button className="btn mali" onClick={() => promijeniMjesec(-1)} aria-label={t('EvidencijaRV.prethodni')}>‹</button>
        <span className="ev-mjesec">{t('EvidencijaRV.mj' + mjesec)} {godina}</span>
        <button className="btn mali" onClick={() => promijeniMjesec(1)} aria-label={t('EvidencijaRV.sljedeci')}>›</button>
        {!samoCitanje && (
          <div className="ev-tabovi">
            <button className={'ev-tab' + (tab === 'sati' ? ' aktivno' : '')} onClick={() => setTab('sati')}>{t('ev.tabSati')}</button>
            <button className={'ev-tab' + (tab === 'uzimanja' ? ' aktivno' : '')} onClick={() => setTab('uzimanja')}>{t('uzim.naslov')}</button>
          </div>
        )}
        {tab === 'sati' && <span className="ev-legenda">{t('ev.legenda')}</span>}
        {samoCitanje && <span className="ev-legenda">{t('ev.samoCitanje')}</span>}
      </div>

      {podaci === null ? <Spinner /> : (
        podaci.radnici.length === 0 ? <p className="meta">{t('ev.nemaRadnika')}</p> : (
          tab === 'uzimanja' && !samoCitanje ? (
            <Uzimanja godina={godina} mjesec={mjesec} radnici={podaci.radnici} onGreska={setGreska} />
          ) : (
          <>
          <div className="ev-boje">
            <span className="ev-boja ev-st-crveno">{t('EvidencijaRV.bojaCrveno')}</span>
            <span className="ev-boja ev-st-zuto">{t('EvidencijaRV.bojaZuto')}</span>
            <span className="ev-boja ev-st-zeleno">{t('EvidencijaRV.bojaZeleno')}</span>
            <span className="ev-boje-napomena">{t('EvidencijaRV.bojeNapomena')}</span>
          </div>
          <div className="ev-tablica-wrap">
            <table className="ev-tablica">
              <thead>
                <tr>
                  <th className="ev-sticky ev-ime">{t('ev.radnik')}</th>
                  <th title={t('ev.obrPomoc')}>{t('ev.redovno')}</th>
                  <th title={t('ev.prekovremeni')}>{t('ev.prekShort')}</th>
                  <th title={t('ev.prek2hPomoc')}>{t('ev.prek2h')}</th>
                  <th title={t('ev.teren')}>{t('ev.terenShort')}</th>
                  <th title={t('ev.radniDani')}>d</th>
                  <th>GO</th><th>BO</th><th>PD</th>
                  {dani.map((x) => (
                    <th key={x.d} className={'ev-dan' + (x.vikend ? ' ev-vikend' : '')}>
                      <div className="ev-dan-br">{x.d}</div>
                      <div className="ev-dan-dow">{t('EvidencijaRV.dow' + x.dow)}</div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {podaci.radnici.map((r) => {
                  const raspon = rasponRadnika(r.dani)
                  return (
                  <tr key={r.korisnik_id}>
                    <td className="ev-sticky ev-ime" title={r.funkcija ? `${r.ime} — ${r.funkcija}` : r.ime}>
                      {r.ime}
                      {r.funkcija && <span className="ev-funkcija">{r.funkcija}</span>}
                    </td>
                    <td className="ev-zbroj" title={t('ev.obrPomoc')}>{fmt(obrSati(r))}</td>
                    <td className="ev-zbroj">{fmt(r.prekovremeni)}</td>
                    <td className="ev-zbroj">{r.prekovremeni_2h || ''}</td>
                    <td className="ev-zbroj">{fmt(r.teren)}</td>
                    <td className="ev-zbroj">{r.radni_dani || ''}</td>
                    <td className="ev-zbroj">{r.go || ''}</td>
                    <td className="ev-zbroj">{r.bo || ''}</td>
                    <td className="ev-zbroj">{r.pd || ''}</td>
                    {dani.map((x) => (
                      <Celija key={x.d} korisnikId={r.korisnik_id} datum={x.datum}
                        dan={r.dani[x.datum]} vikend={x.vikend} subota={x.dow === SUBOTA} samoCitanje={samoCitanje}
                        danas={danasIso} slobodan={x.vikend || x.praznik} raspon={raspon}
                        onSpremljeno={naSpremljeno} onGreska={setGreska} />
                    ))}
                  </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          </>
          )
        )
      )}
    </Layout>
  )
}

function Uzimanja({ godina, mjesec, radnici, onGreska }) {
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [kid, setKid] = useState('')
  const [opis, setOpis] = useState('')
  const [iznos, setIznos] = useState('')
  const [radi, setRadi] = useState(false)

  const ucitaj = () => {
    api.uzimanjaPopis(godina, mjesec).then(setLista).catch((e) => { onGreska(e.message); setLista([]) })
  }
  useEffect(ucitaj, [godina, mjesec])

  const dodaj = async () => {
    const i = parseFloat(String(iznos).replace(',', '.'))
    if (!kid || !(i > 0)) return
    setRadi(true)
    try {
      await api.uzimanjeDodaj({ korisnik_id: Number(kid), godina, mjesec, opis: opis.trim(), iznos: i })
      setOpis(''); setIznos('')
      ucitaj()
    } catch (e) { onGreska(e.message) } finally { setRadi(false) }
  }

  const obrisi = async (id) => {
    try { await api.uzimanjeObrisi(id); ucitaj() } catch (e) { onGreska(e.message) }
  }

  const ukupno = (lista || []).reduce((s, x) => s + (x.iznos || 0), 0)
  const eur = (v) => (v || 0).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'

  return (
    <div className="karta uzim">
      <div className="naslov-red">
        <h3>{t('uzim.naslov')}</h3>
        {(lista?.length > 0) && <span className="uzim-ukupno">{t('uzim.ukupno')}: {eur(ukupno)}</span>}
      </div>
      <p className="meta">{t('uzim.opis')}</p>

      <div className="uzim-form">
        <select value={kid} onChange={(e) => setKid(e.target.value)}>
          <option value="">{t('uzim.radnik')}</option>
          {radnici.map((r) => <option key={r.korisnik_id} value={r.korisnik_id}>{r.ime}</option>)}
        </select>
        <input value={opis} onChange={(e) => setOpis(e.target.value)} placeholder={t('uzim.opisPolje')} />
        <input value={iznos} onChange={(e) => setIznos(e.target.value)} inputMode="decimal" placeholder={t('uzim.iznos')} className="uzim-iznos" />
        <button className="btn mali" onClick={dodaj} disabled={radi || !kid || !iznos}>{t('uzim.dodaj')}</button>
      </div>

      {lista === null ? <Spinner /> : (
        lista.length === 0 ? <p className="meta">{t('uzim.nema')}</p> : (
          <table className="uzim-tablica">
            <thead><tr><th>{t('ev.radnik')}</th><th>{t('uzim.opisPolje')}</th><th className="uzim-iznos">{t('uzim.iznos')}</th><th></th></tr></thead>
            <tbody>
              {lista.map((u) => (
                <tr key={u.id}>
                  <td>{u.ime}</td>
                  <td>{u.opis || '—'}</td>
                  <td className="uzim-iznos">{eur(u.iznos)}</td>
                  <td><button className="btn sekund mali" onClick={() => obrisi(u.id)} aria-label={t('uzim.obrisi')}>✕</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )
      )}
    </div>
  )
}

function Celija({ korisnikId, datum, dan, vikend, subota, danas, slobodan, raspon, samoCitanje = false, onSpremljeno, onGreska }) {
  const { t } = useT()
  const [od, setOd] = useState(dan?.od || '')
  const [doo, setDoo] = useState(dan?.do || '')
  const [kod, setKod] = useState(dan?.kod || '')
  const [radi, setRadi] = useState(false)

  // Vrijeme (OD/DO) se upisuje za običan dan i za TEREN; za GO/BO/PD/OD se ne upisuje.
  // OD/DO se upisuje za sve osim OD (odjava). GO/BO/PD sada zadržavaju sate.
  const vrijemeAktivno = (k) => k !== 'OD'

  const spremi = async (polja) => {
    const stanje = { od, do: doo, kod, ...polja }
    const cuvaj = vrijemeAktivno(stanje.kod)
    setRadi(true)
    try {
      const dn = await api.spremiEvidenciju({
        korisnik_id: korisnikId, datum,
        od: cuvaj ? stanje.od : '', do: cuvaj ? stanje.do : '',
        teren: 0, kod: stanje.kod || '',
      })
      onSpremljeno(korisnikId, datum, dn)
    } catch (e) { onGreska(e.message) } finally { setRadi(false) }
  }

  const blurVrijeme = (koje, vrij) => {
    const n = normVrijeme(vrij)
    if (koje === 'od') { if (n === (dan?.od || '')) { setOd(n); return } setOd(n); spremi({ od: n }) }
    else { if (n === (dan?.do || '')) { setDoo(n); return } setDoo(n); spremi({ do: n }) }
  }
  const promijeniKod = (v) => { setKod(v); spremi({ kod: v }) }

  const c = izracun(od, doo, kod, subota)
  // Teren bez od/do (npr. uvoz iz Google tablice: cijeli dan = 24 h) — prikaži spremljene sate.
  const terenSati = kod === 'TER' ? (c.teren > 0 ? c.teren : (!od && !doo ? (dan?.teren || 0) : 0)) : 0
  const aktivno = vrijemeAktivno(kod)
  // Boja po problemu s upisom (crveno/žuto/zeleno) — računa se iz TRENUTNOG stanja ćelije.
  const st = statusDana({ od, doo, kod, teren: dan?.teren || 0 }, c.sati,
    { datum, danas, slobodan, pocetak: raspon?.pocetak ?? null, kraj: raspon?.kraj ?? null })
  const cls = 'ev-cel' + (vikend ? ' ev-vikend' : '') + (kod ? ' ev-kod ev-kod-' + kod : '') + (st.boja ? ' ev-st-' + st.boja : '') + (radi ? ' ev-radi' : '')

  return (
    <td className={cls} title={st.razlog && st.razlog !== 'ok' ? t('EvidencijaRV.razlog_' + st.razlog) : undefined}>
      <div className="ev-red1">
        <input className="ev-in" value={aktivno ? od : ''} disabled={!aktivno} readOnly={samoCitanje} placeholder={aktivno ? t('EvidencijaRV.od') : kod}
          onChange={(e) => { if (!samoCitanje) setOd(e.target.value) }} onBlur={(e) => { if (!samoCitanje) blurVrijeme('od', e.target.value) }} />
        <input className="ev-in" value={aktivno ? doo : ''} disabled={!aktivno} readOnly={samoCitanje} placeholder={aktivno ? t('EvidencijaRV.do') : ''}
          onChange={(e) => { if (!samoCitanje) setDoo(e.target.value) }} onBlur={(e) => { if (!samoCitanje) blurVrijeme('do', e.target.value) }} />
      </div>
      <div className="ev-red2">
        <select className="ev-in ev-kodsel-puni" value={kod} title={t('ev.kodPomoc')} disabled={samoCitanje} onChange={(e) => promijeniKod(e.target.value)}>
          <option value="">–</option>
          <option value="TER">TER</option>
          <option value="GO">GO</option>
          <option value="BO">BO</option>
          <option value="PD">PD</option>
          <option value="OD">OD</option>
        </select>
      </div>
      {terenSati > 0 && (
        <div className="ev-calc"><span className="ev-ter">{t('EvidencijaRV.terSati', { sati: fmt(terenSati) })}</span></div>
      )}
      {kod !== 'TER' && kod !== 'OD' && (c.redovni > 0 || c.prekovremeni > 0) && (
        subota
          ? <div className="ev-calc">{fmt(c.sati)}<span className="ev-obr" title={t('EvidencijaRV.subotaNaslov')}> → {fmt(c.redovni)}</span></div>
          : <div className="ev-calc">{fmt(c.redovni)}{c.prekovremeni > 0 && <span className="ev-pre">+{fmt(c.prekovremeni)}</span>}</div>
      )}
    </td>
  )
}
