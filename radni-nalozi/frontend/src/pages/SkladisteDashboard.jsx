import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { useAuth } from '../auth'
import { Spinner } from '../ui'
import { useT } from '../i18n'

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null || n === '' || isNaN(Number(n)) ? (n ?? '') : Number(n).toLocaleString('hr-HR'))
const iso = (d) => d.toISOString().slice(0, 10)
const danasISO = () => iso(new Date())
const prijeDana = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d) }

// Preseti razdoblja → {od, do}. 'sve' = bez filtra, 'prilagodjeno' = ručni Od/Do.
function rasponZa(kljuc) {
  const d = new Date()
  const danas = iso(d)
  if (kljuc === 'sve') return { od: '', do: '' }
  if (kljuc === '7') return { od: prijeDana(7), do: danas }
  if (kljuc === '14') return { od: prijeDana(14), do: danas }
  if (kljuc === '30') return { od: prijeDana(30), do: danas }
  if (kljuc === 'mjesec') return { od: iso(new Date(d.getFullYear(), d.getMonth(), 1)), do: danas }
  if (kljuc === 'tjedan') {
    const p = new Date(d); p.setDate(p.getDate() - ((p.getDay() + 6) % 7)); return { od: iso(p), do: danas }
  }
  return null
}

// Raspored „za vozilo / skladište" (s primke) naspram razduženja:
//  - po vozilu: naručeno / razduženo na taj GB
//  - kasni (crveno) samo ako dio za neko VOZILO još nije razdužen (roba za skladište ne kasni)
//  - predloženi GB za Razduži = prvo vozilo kojem još fali
function rasporedStanje(zaRaw, razd, gotov, dana) {
  const za = (zaRaw || []).map((z) => ({ gb: z.skladiste ? null : String(z.gb || '').toUpperCase() || null, skladiste: !!z.skladiste, kolicina: parseFloat(z.kolicina) || 0 }))
  // Razduženja „sa skladišta" (nalog → 📦 Sa skladišta) troše skladišnu količinu, ne GB-ovu.
  const naGb = (gb) => razd.filter((r) => !r.sa_skladista && String(r.gb || '').toUpperCase() === gb).reduce((a, r) => a + (parseFloat(r.kolicina) || 0), 0)
  const izSkladista = razd.filter((r) => r.sa_skladista).reduce((a, r) => a + (parseFloat(r.kolicina) || 0), 0)
  const stavkeZa = za.map((z) => (z.gb ? { ...z, razduzeno: naGb(z.gb), fali: Math.max(0, Math.round((z.kolicina - naGb(z.gb)) * 1000) / 1000) } : { ...z, razduzeno: izSkladista, fali: 0 }))
  const imaVozila = stavkeZa.some((z) => z.gb)
  const faliVozilima = stavkeZa.reduce((a, z) => a + z.fali, 0)
  const kasni = za.length ? (imaVozila && faliVozilima > 0 && dana > 6) : (!gotov && dana > 6)
  const prijedlog = stavkeZa.find((z) => z.gb && z.fali > 0)
  return { za: stavkeZa, kasni, prijedlogGb: prijedlog ? prijedlog.gb : '', prijedlogKol: prijedlog ? prijedlog.fali : null }
}

export default function SkladisteDashboard() {
  const { t } = useT()
  const [primke, setPrimke] = useState(null)
  const [narucitelji, setNarucitelji] = useState([])
  const [greska, setGreska] = useState('')
  const [razdoblje, setRazdoblje] = useState('sve')   // zadano: prikaži sve (inače se stare primke sakriju)
  const [od, setOd] = useState('')
  const [doDat, setDoDat] = useState('')
  const [samoStari, setSamoStari] = useState(false)
  const [filterGb, setFilterGb] = useState('')   // samo dijelovi naručeni za to vozilo (ili na njega razduženi)
  const { korisnik } = useAuth()
  const [bezRucno, setBezIzuzetih] = useState(null)   // bez primki osoba čije se primke ne uzimaju u obzir (Toni 17.12.2026.)
  // (zadano uključeno; osobi čije su to primke zadano ISKLJUČENO — ona radi baš s tim stavkama)
  const [unio, setUnio] = useState('')   // samo primke koje je unijela ta osoba (Toni 17.12.2026.)
  const [sort, setSort] = useState('dana')   // dana | naziv | iznos | preostalo | dobavljac
  const [unos, setUnos] = useState({})   // { "pid:idx": {gb, kol, tip} }
  // Izdatnica bez naloga (Toni 17.12.2026.): kad GB nema otvoren nalog (i za primke koje se vode
  // zasebno) razduženje čeka slanje na Skladište → Izdatnice. osGb = zadani GB za osnovno sredstvo.
  const [osGb, setOsGb] = useState('')
  const [bezNaloga, setBezNaloga] = useState(null)   // { gb } — zadnje razduženje koje čeka slanje
  const [pridruzi, setPridruzi] = useState(null)   // { gb, ops:[...] } — prozorčić „Pridruži operaciji"

  const odaberiRazdoblje = (kljuc) => {
    setRazdoblje(kljuc)
    const r = rasponZa(kljuc)
    if (r) { setOd(r.od); setDoDat(r.do) }
  }

  const ucitaj = () => api.primke().then(setPrimke).catch((e) => setGreska(e.message))
  useEffect(() => {
    ucitaj(); api.narucitelji().then(setNarucitelji).catch(() => {})
    api.izdatniceBezNaloga().then((d) => setOsGb(d?.os_gb || '')).catch(() => {})
  }, [])

  if (primke === null) return <Layout naslov={t('skl.dashNaslov')}><Spinner /></Layout>

  const danas = new Date()
  const dijelovi = []
  const izuzeti = [...new Set(primke.filter((p) => p.izuzeta).map((p) => p.kreirao?.ime).filter(Boolean))]
  const bezIzuzetih = bezRucno ?? !izuzeti.includes(korisnik?.ime)
  for (const p of primke) {
    if (bezIzuzetih && p.izuzeta) continue
    const datum = p.datum || (p.kreiran ? p.kreiran.slice(0, 10) : null)
    if (od && datum && datum < od) continue
    if (doDat && datum && datum > doDat) continue
    ;(p.stavke || []).forEach((s, idx) => {
      const prim = parseFloat(s.kolicina) || 0
      const razd = s.razduzenja || []
      const poslano = razd.reduce((a, r) => a + (parseFloat(r.kolicina) || 0), 0)
      const preostalo = Math.round((prim - poslano) * 1000) / 1000
      const gotov = prim > 0 && preostalo <= 0
      const dana = datum ? Math.floor((danas - new Date(datum)) / 86400000) : 0
      const cij = s.cijena == null || s.cijena === '' ? null : parseFloat(s.cijena)
      dijelovi.push({ pid: p.id, idx, artikl: s.artikl, sifra: s.sifra ?? null, jedinica: s.jedinica || t('SkladisteDashboard.kom'), cijena: cij,
        iznos: cij == null ? null : Math.round(cij * prim * 100) / 100,
        prim, razd, preostalo, gotov, dana, datum, dobavljac: p.dobavljac, brojOtp: p.broj_otpremnice, narucioId: s.narucio_id,
        kreirao: p.kreirao?.ime || null,   // tko je napravio primku (Toni 04.12.2026.)
        ...rasporedStanje(s.za, razd, gotov, dana),
        // Osnovno sredstvo (Toni 17.12.2026.): izdaje se u Aprossu — ne čeka razduživanje i ne kasni
        os: !!s.os, ...(s.os ? { kasni: false } : {}) })
    })
  }
  // Tko je unio primku → broj dijelova (unutar razdoblja i kvačice „Bez primki: …")
  const unositelji = Object.entries(dijelovi.reduce((m, x) => { if (x.kreirao) m[x.kreirao] = (m[x.kreirao] || 0) + 1; return m }, {}))
    .sort((a, b) => a[0].localeCompare(b[0], 'hr'))
  let vidljivi = dijelovi
  if (unio) vidljivi = vidljivi.filter((x) => x.kreirao === unio)
  if (samoStari) vidljivi = vidljivi.filter((x) => x.kasni)
  const gbQ = filterGb.trim().toUpperCase()
  if (gbQ) vidljivi = vidljivi.filter((x) => x.za.some((z) => z.gb === gbQ) || x.razd.some((r) => String(r.gb || '').toUpperCase() === gbQ))
  const usporedba = {
    dana: (a, b) => b.dana - a.dana,
    naziv: (a, b) => (a.artikl || '').localeCompare(b.artikl || '', 'hr'),
    iznos: (a, b) => (b.iznos || 0) - (a.iznos || 0),
    preostalo: (a, b) => b.preostalo - a.preostalo,
    dobavljac: (a, b) => (a.dobavljac || '').localeCompare(b.dobavljac || '', 'hr'),
  }[sort] || ((a, b) => b.dana - a.dana)
  // gotovi (potrošeni) uvijek na dno; unutar grupe po odabranom sortiranju
  vidljivi.sort((a, b) => (a.gotov ? 1 : 0) - (b.gotov ? 1 : 0) || usporedba(a, b))

  const kljuc = (x) => `${x.pid}:${x.idx}`
  const setU = (x, polje, v) => setUnos((p) => ({ ...p, [kljuc(x)]: { ...(p[kljuc(x)] || {}), [polje]: v } }))

  const razduzi = async (x) => {
    const u = unos[kljuc(x)] || {}
    const tip = u.tip === 'osnovno' ? 'osnovno' : 'dijelovi'
    // prazno → vozilo za koje je dio naručen (a još fali); osnovno sredstvo bez vozila → radiona
    const gb = (u.gb || '').trim() || x.prijedlogGb || (tip === 'osnovno' ? osGb : '')
    const kol = parseFloat(String(u.kol || '').replace(',', '.'))
    if (!gb || !kol) { setGreska(t('skl.unesiGbKol')); return }
    setGreska('')
    try {
      const p = await api.dodajRazduzenje(x.pid, x.idx, { gb, kolicina: kol, tip })
      setUnos((p) => ({ ...p, [kljuc(x)]: { gb: '', kol: '' } }))
      const zadnje = (p?.stavke?.[x.idx]?.razduzenja || []).slice(-1)[0]
      setBezNaloga(zadnje?.bez_naloga ? { gb: zadnje.gb } : null)
      ucitaj()
      // Dio je razdužen na GB — ima li taj GB operacija koje čekaju dijelove?
      try {
        const ops = await api.cekaDijelove(gb)
        if (Array.isArray(ops) && ops.length) setPridruzi({ gb, ops })
      } catch (_) { /* nije kritično */ }
    } catch (e) { setGreska(e.message) }
  }
  const dioStigao = async (zadatakId) => {
    try {
      await api.dioStigao(zadatakId)
      setPridruzi((p) => p ? { ...p, ops: p.ops.filter((o) => o.zadatak_id !== zadatakId) } : p)
    } catch (e) { setGreska(e.message) }
  }
  const makniRazd = async (x, ri) => {
    setGreska('')
    try { await api.obrisiRazduzenje(x.pid, x.idx, ri); ucitaj() } catch (e) { setGreska(e.message) }
  }
  const postaviNarucio = async (x, idRaw) => {
    const id = idRaw ? parseInt(idRaw, 10) : null
    setGreska('')
    // Optimistički: odmah prikaži odabir i zadrži ga (bez ponovnog učitavanja
    // cijele liste — to je uzrokovalo treptaj/„vraćanje" na „Naručio…").
    setPrimke((prev) => (prev || []).map((p) => (
      p.id !== x.pid ? p : { ...p, stavke: (p.stavke || []).map((s, i) => (i === x.idx ? { ...s, narucio_id: id } : s)) }
    )))
    try {
      await api.urediStavku(x.pid, x.idx, { narucio_id: id })
    } catch (e) {
      setGreska(e.message)
      ucitaj()   // na grešci vrati stvarno stanje
    }
  }
  // Oznaka „osnovno sredstvo" na stavci (stavi / makni) — odmah na ekranu, pa spremi.
  const postaviOs = async (x, os) => {
    setGreska('')
    setPrimke((prev) => (prev || []).map((p) => (
      p.id !== x.pid ? p : { ...p, stavke: (p.stavke || []).map((s, i) => (i === x.idx ? { ...s, os } : s)) }
    )))
    try {
      await api.urediStavku(x.pid, x.idx, { os })
    } catch (e) {
      setGreska(e.message)
      ucitaj()
    }
  }

  return (
    <Layout naslov={t('skl.dashNaslov')}>
      {greska && <div className="greska">{greska}</div>}

      {pridruzi && (
        <div className="modal-pokrov" onClick={() => setPridruzi(null)}>
          <div className="modal-kutija" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ marginTop: 0 }}>{t('SkladisteDashboard.dijeloviStigli', { gb: pridruzi.gb })}</h3>
            {pridruzi.ops.length === 0 ? (
              <p className="meta">{t('SkladisteDashboard.nemaVise')}</p>
            ) : (
              <>
                <p className="meta">{t('SkladisteDashboard.pridruzi')}</p>
                {pridruzi.ops.map((o) => (
                  <div key={o.zadatak_id} className="karta" style={{ marginBottom: 8 }}>
                    <div><strong>{o.kategorija || ''}</strong> — {o.opis}</div>
                    <div className="meta">
                      {o.mehanicar ? `🧑‍🔧 ${o.mehanicar}` : t('SkladisteDashboard.bezMehanicara')}
                      {o.dio ? t('SkladisteDashboard.naruceno', { dio: o.dio }) : ''}
                    </div>
                    <div className="btn-red" style={{ marginTop: 6 }}>
                      <button className="btn mali" onClick={() => dioStigao(o.zadatak_id)}>{t('SkladisteDashboard.dioStigao')}</button>
                    </div>
                  </div>
                ))}
              </>
            )}
            <div className="btn-red" style={{ marginTop: 8 }}>
              <button className="btn sekund mali" onClick={() => setPridruzi(null)}>{t('SkladisteDashboard.zatvoriNijedna')}</button>
            </div>
          </div>
        </div>
      )}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end' }}>
        <div style={{ flex: '1 1 180px' }}>
          <label style={{ marginTop: 0 }}>{t('skl.razdoblje')}</label>
          <select style={{ width: '100%' }} value={razdoblje} onChange={(e) => odaberiRazdoblje(e.target.value)}>
            <option value="sve">{t('skl.rSve')}</option>
            <option value="7">{t('skl.r7')}</option>
            <option value="14">{t('skl.r14')}</option>
            <option value="30">{t('skl.r30')}</option>
            <option value="mjesec">{t('skl.rMjesec')}</option>
            <option value="tjedan">{t('skl.rTjedan')}</option>
            <option value="prilagodjeno">{t('skl.rPrilagodjeno')}</option>
          </select>
        </div>
        <div style={{ flex: '1 1 180px' }}>
          <label style={{ marginTop: 0 }}>{t('skl.sortiraj')}</label>
          <select style={{ width: '100%' }} value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="dana">{t('skl.sNajstariji')}</option>
            <option value="naziv">{t('skl.sNaziv')}</option>
            <option value="iznos">{t('skl.sIznos')}</option>
            <option value="preostalo">{t('skl.sPreostalo')}</option>
            <option value="dobavljac">{t('skl.sDobavljac')}</option>
          </select>
        </div>
        <div style={{ flex: '1 1 130px' }}>
          <label style={{ marginTop: 0 }}>{t('SkladisteDashboard.zaGbFilter')}</label>
          <input style={{ width: '100%' }} value={filterGb} placeholder="GB" maxLength={20}
            onChange={(e) => setFilterGb(e.target.value.toUpperCase())} />
        </div>
        <div style={{ flex: '1 1 180px' }}>
          <label style={{ marginTop: 0 }}>{t('SkladisteDashboard.unio')}</label>
          <select style={{ width: '100%' }} value={unio} onChange={(e) => setUnio(e.target.value)}>
            <option value="">{t('SkladisteDashboard.unioSvi')}</option>
            {unio && !unositelji.some(([o]) => o === unio) && <option value={unio}>{unio} (0)</option>}
            {unositelji.map(([o, n]) => <option key={o} value={o}>{o} ({n})</option>)}
          </select>
        </div>
        <label className="pos-toggle" style={{ flex: '1 1 220px', marginTop: 0, paddingBottom: 8 }}>
          <input type="checkbox" checked={samoStari} onChange={(e) => setSamoStari(e.target.checked)} />
          {t('skl.stari6')}
        </label>
        {izuzeti.length > 0 && (
          <label className="pos-toggle" style={{ flex: '1 1 220px', marginTop: 0, paddingBottom: 8 }}>
            <input type="checkbox" checked={bezIzuzetih} onChange={(e) => setBezIzuzetih(e.target.checked)} />
            {t('SkladisteDashboard.bezPrimki', { tko: izuzeti.join(', ') })}
          </label>
        )}
      </div>

      {razdoblje === 'prilagodjeno' && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end', marginTop: 8 }}>
          <div style={{ flex: '1 1 130px' }}>
            <label style={{ marginTop: 0 }}>{t('skl.od')}</label>
            <input type="date" value={od} onChange={(e) => setOd(e.target.value)} />
          </div>
          <div style={{ flex: '1 1 130px' }}>
            <label style={{ marginTop: 0 }}>{t('skl.do')}</label>
            <input type="date" value={doDat} onChange={(e) => setDoDat(e.target.value)} />
          </div>
        </div>
      )}

      {bezNaloga && (
        <div className="karta" style={{ padding: '8px 12px', margin: '8px 0 0', display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', background: '#f4f8ff' }}>
          <span style={{ flex: '1 1 220px', minWidth: 0 }}>📋 {t('SkladisteDashboard.bezNalogaInfo', { gb: bezNaloga.gb })}</span>
          <Link className="btn sekund mali" to="/skladiste/izdatnice?bez=1">{t('SkladisteDashboard.bezNalogaOtvori')}</Link>
        </div>
      )}

      <p className="meta" style={{ marginTop: 8 }}>{t('skl.dijelova', { n: vidljivi.length })}</p>

      {vidljivi.length === 0 ? (
        <p className="meta">{t('skl.nemaDijelova')}</p>
      ) : vidljivi.map((x) => {
        const cls = x.os ? ' os' : (x.gotov ? ' gotov' : (x.kasni ? ' kasni' : ''))
        const u = unos[kljuc(x)] || {}
        const narIme = narucitelji.find((n) => n.id === x.narucioId)?.ime
        return (
          <div key={kljuc(x)} className={'skl-dio-red' + cls}>
            <div className="sdr-glava">
              <span className="sdr-naziv" title={x.artikl}>{x.sifra != null && <span className="sdr-sifra">{x.sifra}</span>}{x.artikl}</span>
              <span className="sdr-meta">
                {x.os ? '' : (x.gotov ? '✓ ' + t('skl.ugradjeno') : `${t('skl.preostalo')}: ${broj(x.preostalo)} ${x.jedinica}`) + ' · '}
                {`${t('skl.primljeno')} ${broj(x.prim)}`}
                {x.cijena != null ? ` · ${eur(x.cijena)}/${x.jedinica}` : ''}
                {x.iznos != null ? ` · ${t('skl.iznos')} ${eur(x.iznos)}` : ''}
                {x.datum ? ` · ${x.os ? x.datum.split('-').reverse().join('.') + '.' : t('skl.prijeDana', { n: x.dana })}` : ''}
                {x.brojOtp ? ` · ${x.brojOtp}` : ''}
                {x.kreirao ? ` · 👤 ${x.kreirao}` : ''}
              </span>
            </div>
            {x.os && (
              <>
                <span className="sdr-chip sdr-oschip">🏷 {t('SkladisteDashboard.osChip')}</span>
                <button className="btn sekund mali sdr-btn" onClick={() => postaviOs(x, false)}>↩ {t('SkladisteDashboard.nijeOs')}</button>
              </>
            )}
            {!x.gotov && !x.os && (
              <>
                <input className="sdr-gb" value={u.gb || ''} onChange={(e) => setU(x, 'gb', e.target.value)}
                  placeholder={x.prijedlogGb || (u.tip === 'osnovno' && osGb) || t('skl.gb')} />
                <input className="sdr-kol" type="text" inputMode="decimal" value={u.kol || ''}
                  onChange={(e) => setU(x, 'kol', e.target.value.replace(/[^0-9.,]/g, ''))} placeholder={String(x.prijedlogKol ?? x.preostalo)} />
                <select className={'sdr-tip' + (u.tip === 'osnovno' ? ' os' : '')} value={u.tip === 'osnovno' ? 'osnovno' : 'dijelovi'}
                  title={t('SkladisteDashboard.tipTitle')} onChange={(e) => setU(x, 'tip', e.target.value)}>
                  <option value="dijelovi">{t('SkladisteDashboard.tipDijelovi')}</option>
                  <option value="osnovno">{t('SkladisteDashboard.tipOsnovno')}</option>
                </select>
              </>
            )}
            {!x.os && (
              <div className="sdr-narwrap">
                <select className="sdr-nar" value={x.narucioId || ''} title={t('skl.narucio')}
                  onChange={(e) => postaviNarucio(x, e.target.value)}>
                  <option value="">{t('skl.narucio')}…</option>
                  {narucitelji.map((n) => <option key={n.id} value={n.id}>{n.ime}</option>)}
                </select>
              </div>
            )}
            {!x.gotov && !x.os && (
              <>
                <button className="btn mali sdr-btn" onClick={() => razduzi(x)}>{t('skl.razduzi')}</button>
                {x.razd.length === 0 && (
                  <button className="btn sekund mali sdr-btn" title={t('SkladisteDashboard.osTitle')} onClick={() => postaviOs(x, true)}>🏷 {t('SkladisteDashboard.osGumb')}</button>
                )}
              </>
            )}
            {(x.razd.length > 0 || (!x.os && (narIme || x.za.length > 0))) && (
              <div className="sdr-razd">
                {(x.os ? [] : x.za).map((z, zi) => (z.skladiste
                  ? <span key={'z' + zi} className="sdr-chip sdr-narchip" title={t('SkladisteDashboard.zaGbTitle')}>📦 {z.razduzeno > 0
                      ? t('SkladisteDashboard.skladisteOstalo', { o: broj(Math.max(0, z.kolicina - z.razduzeno)), n: broj(z.kolicina) })
                      : t('SkladisteDashboard.zaSkladiste', { n: broj(z.kolicina) })}</span>
                  : <span key={'z' + zi} className={'sdr-chip sdr-narchip' + (z.fali > 0 ? '' : ' sdr-zagotov')} title={t('SkladisteDashboard.zaGbTitle')}>
                      {z.fali > 0 ? '🎯' : '✓'} {t('SkladisteDashboard.zaGb', { gb: z.gb, r: broj(z.razduzeno), n: broj(z.kolicina) })}
                    </span>))}
                {x.razd.map((r, ri) => (
                  <span key={ri} className="sdr-chip">{r.sa_skladista ? '📦→' : ''}{t('skl.gb')} {r.gb}: {broj(r.kolicina)}
                    {r.nalog_id ? <Link to={`/nalozi/${r.nalog_id}`} title={t('SkladisteDashboard.naNalogu')} style={{ marginLeft: 4 }}>📋</Link> : null}
                    {r.bez_naloga ? <Link to="/skladiste/izdatnice?bez=1" title={t('SkladisteDashboard.bezNalogaChip')} style={{ marginLeft: 4 }}>📤</Link> : null}
                    <button className="sdr-chip-x" onClick={() => makniRazd(x, ri)} title="✕">✕</button>
                  </span>
                ))}
                {narIme && !x.os && <span className="sdr-chip sdr-narchip" title={t('skl.narucio')}>👤 {narIme}</span>}
              </div>
            )}
          </div>
        )
      })}
    </Layout>
  )
}
