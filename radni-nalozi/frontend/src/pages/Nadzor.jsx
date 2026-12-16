import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api, medijUrl } from '../api'
import { Spinner, datum } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import ZadnjiVozac from '../ZadnjiVozac'

function msVremena(s) {
  if (!s) return 0
  const imaZonu = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(s)
  return new Date(imaZonu ? s : s + 'Z').getTime()
}
function trajanje(sek) {
  const s = Math.max(0, Math.floor(sek))
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60
  const p = (x) => String(x).padStart(2, '0')
  return h > 0 ? `${h}:${p(m)}:${p(ss)}` : `${m}:${p(ss)}`
}
function trajanjeDugo(sek) {
  const s = Math.max(0, Math.floor(sek))
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
  return h > 0 ? `${h} h ${m} min` : `${m} min`
}
function proteklo(z, sada) {
  const osnova = z.utroseno_sek || 0
  return z.zapoceto ? osnova + Math.max(0, (sada - msVremena(z.zapoceto)) / 1000) : osnova
}
// Vrijeme od zadnje prijave (trenutna sesija) — ne ukupno nakupljeno.
function sesija(z, sada) {
  return z.zapoceto ? Math.max(0, (sada - msVremena(z.zapoceto)) / 1000) : 0
}
function radiSe(n) {
  return n.operacije.some((op) => op.zadaci.some((z) => z.zapoceto))
}
// "Midhun Hari Ankudy" -> "Midhun Hari A."
function kratkoIme(ime) {
  const d = ime.trim().split(/\s+/)
  if (d.length <= 1) return ime
  return d.slice(0, -1).join(' ') + ' ' + d[d.length - 1][0] + '.'
}
// Popis radnika zadatka (podržava novi popis 'radnici' i stari 'zaduzeni').
function radniciZadatka(z) {
  if (z.radnici && z.radnici.length) return z.radnici
  return z.zaduzeni ? [z.zaduzeni] : []
}

// Zajednički dohvat aktivnih naloga + živi sat.
function useNadzor() {
  const [nalozi, setNalozi] = useState(null)
  const [greska, setGreska] = useState('')
  const [sada, setSada] = useState(Date.now())
  const osvjezi = useCallback(() => api.nadzor().then(setNalozi).catch((e) => setGreska(e.message)), [])
  useEffect(() => {
    osvjezi()
    const t = setInterval(osvjezi, 15000)
    return () => clearInterval(t)
  }, [osvjezi])
  useEffect(() => {
    const t = setInterval(() => setSada(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  return { nalozi, greska, sada, osvjezi }
}

// Trenutni (danas aktivan) status radnika ili null (istekao se ne broji).
function statusSada(r) {
  if (!r.odsutnost_vrsta) return null
  const danas = new Date().toISOString().slice(0, 10)
  if (r.odsutnost_do && danas > r.odsutnost_do) return null
  return r.odsutnost_vrsta
}

// Trenutna odsutnost radnika ili null. „Bad Soden" nije odsutnost — radnik radi,
// samo u radioni Bad Soden (WhatsApp #573).
function odsutnostSada(r) {
  const s = statusSada(r)
  return s === 'bad_soden' ? null : s
}

// Oblačić radnika s padajućim izbornikom: dostupan / godišnji / bolovanje (+ razdoblje).
function RadnikChip({ r, onPromjena, smije = true }) {
  const { t } = useT()
  const [otvoren, setOtvoren] = useState(false)
  const [nacin, setNacin] = useState(null)   // null | 'godisnji' | 'bolovanje'
  const [od, setOd] = useState(r.odsutnost_od || '')
  const [doDat, setDoDat] = useState(r.odsutnost_do || '')
  const [radi, setRadi] = useState(false)
  const status = statusSada(r)

  const spremi = async (vrsta, odV, doV) => {
    setRadi(true)
    try {
      await api.postaviOdsutnost(r.id, { vrsta, od: odV || null, do: doV || null })
      setOtvoren(false); setNacin(null)
      onPromjena()
    } catch (_) { /* tiho */ } finally { setRadi(false) }
  }

  const boja = status === 'godisnji' ? 'go' : status === 'bolovanje' ? 'bo' : status === 'odsutan' ? 'od' : status === 'teren' ? 'te' : status === 'bad_soden' ? 'bs' : ''
  const emo = status === 'godisnji' ? '🌴 ' : status === 'bolovanje' ? '🤒 ' : status === 'odsutan' ? '⛔ ' : status === 'teren' ? '🚜 ' : status === 'bad_soden' ? '🏭 ' : ''
  const naslov = status && r.odsutnost_do
    ? t('Nadzor.odsutanDo', { vrsta: t('ods.' + status), datum: r.odsutnost_do }) : (status ? t('ods.' + status) : '')

  return (
    <span className="chip-wrap">
      {/* Odsutnost smiju mijenjati samo voditelj i poslovođa — ostalima je ime samo natpis. */}
      <button type="button" className={'slobodni-chip ' + boja} title={naslov} style={smije ? undefined : { cursor: 'default' }}
        onClick={smije ? () => setOtvoren((o) => !o) : undefined}>
        {emo}{r.ime}
      </button>
      {smije && otvoren && (
        <div className="chip-menu">
          {!nacin ? (
            <>
              <button className="cm-opt" disabled={radi} onClick={() => spremi(null)}>✅ {t('ods.dostupan')}</button>
              <button className="cm-opt" disabled={radi} onClick={() => spremi('teren')}>🚜 {t('ods.teren')}</button>
              <button className="cm-opt" disabled={radi} onClick={() => spremi('bad_soden')}>🏭 {t('ods.bad_soden')}</button>
              <button className="cm-opt" onClick={() => setNacin('godisnji')}>🌴 {t('ods.godisnji')}</button>
              <button className="cm-opt" onClick={() => setNacin('bolovanje')}>🤒 {t('ods.bolovanje')}</button>
              <button className="cm-opt" onClick={() => setNacin('odsutan')}>⛔ {t('ods.odsutan')}</button>
            </>
          ) : (
            <div className="cm-form">
              <div className="cm-naslov">{t('ods.' + nacin)}</div>
              <label>{t('ods.od')}</label>
              <input type="date" value={od} onChange={(e) => setOd(e.target.value)} />
              <label>{t('ods.do')}</label>
              <input type="date" value={doDat} onChange={(e) => setDoDat(e.target.value)} />
              <div className="btn-red" style={{ marginTop: 8 }}>
                <button className="btn mali" disabled={radi} onClick={() => spremi(nacin, od, doDat)}>{radi ? '…' : t('common.spremi')}</button>
                <button className="btn sekund mali" onClick={() => setNacin(null)}>{t('common.odustani')}</button>
              </div>
            </div>
          )}
        </div>
      )}
    </span>
  )
}

// --- Glavni izbornik: tablica tekućih radova (aktivni mjerači) ---------------
export function GlavniIzbornik() {
  const { t } = useT()
  const nav = useNavigate()
  const { nalozi, greska, sada, osvjezi } = useNadzor()
  const { korisnik } = useAuth()
  const smijeOdsutnost = ['voditelj', 'poslovodja'].includes(korisnik?.uloga)
  const [radiId, setRadiId] = useState(0)
  const [radnici, setRadnici] = useState([])

  const ucitajRadnike = useCallback(() => api.korisnici('radnik').then(setRadnici).catch(() => {}), [])
  useEffect(() => { ucitajRadnike() }, [ucitajRadnike])

  if (greska) return <Layout naslov={t('nadzor.izbornik')}><div className="greska">{greska}</div></Layout>
  if (!nalozi) return <Layout naslov={t('nadzor.izbornik')}><Spinner /></Layout>

  // Tko STVARNO radi na zadatku koji teče: samo radnici kojima teče vlastiti mjerač
  // (svaki stisne svoj „Počinjem"), nikad odsutni (godišnji/bolovanje/odsutan).
  // Prije su se ispisivali SVI dodijeljeni pa je odsutni radnik, dodijeljen uz
  // kolegu koji radi, ispadao kao da radi (WhatsApp #368).
  const odsutniIds = new Set(radnici.filter((r) => odsutnostSada(r)).map((r) => r.id))
  const radeNaZadatku = (z) => {
    const mjere = (z.vremena || []).filter((v) => v.zapoceto).map((v) => v.radnik_id)
    const dodijeljeni = radniciZadatka(z)
    // Stari zadaci bez mjerača po radniku → svi dodijeljeni (kao prije).
    const lista = mjere.length
      ? dodijeljeni.filter((r) => mjere.includes(r.id))
          .concat((z.vremena || []).filter((v) => v.zapoceto && v.radnik && !dodijeljeni.some((r) => r.id === v.radnik_id)).map((v) => v.radnik))
      : dodijeljeni
    return lista.filter((r) => !odsutniIds.has(r.id) && !odsutnostSada(r))
  }

  const tekuci = []
  nalozi.forEach((n) => n.operacije.forEach((op) => op.zadaci.forEach((z) => {
    if (z.zapoceto) tekuci.push({ n, op, z })
  })))
  tekuci.sort((a, b) => msVremena(a.z.zapoceto) - msVremena(b.z.zapoceto))

  // "Slobodni" = aktivni serviseri koji trenutno NEMAJU pokrenut mjerač.
  // Prijavljen je onaj tko ima pokrenut mjerač (isti oni koji su u tablici ispod),
  // pa radnici dodijeljeni na pauziranu/nezapočetu operaciju i dalje broje kao slobodni.
  const zauzetiIds = new Set()
  nalozi.forEach((n) => n.operacije.forEach((op) => op.zadaci.forEach((z) => {
    if (z.zapoceto) radeNaZadatku(z).forEach((r) => zauzetiIds.add(r.id))
  })))
  const slobodni = radnici
    .filter((r) => r.aktivan !== false && r.prijavljuje_se !== false && !zauzetiIds.has(r.id))
    .sort((a, b) => a.ime.localeCompare(b.ime, 'hr'))

  const odjavi = async (n, z, e) => {
    e.stopPropagation()
    setRadiId(z.id)
    try { await api.odjavaZadatak(n.id, z.id); osvjezi() }
    catch (_) { /* tiho */ } finally { setRadiId(0) }
  }

  // Odjava SAMO jednog radnika s operacije na kojoj radi više njih (#855) —
  // kolegi mjerač teče dalje. Pita za potvrdu da se slučajnim dodirom ne odjavi.
  const odjaviRadnika = async (n, z, r, e) => {
    e.stopPropagation()
    if (!window.confirm(t('Nadzor.odjaviRadnikaPitanje', { ime: r.ime }))) return
    setRadiId(`${z.id}-${r.id}`)
    try { await api.odjavaZadatak(n.id, z.id, r.id); osvjezi() }
    catch (_) { /* tiho */ } finally { setRadiId(0) }
  }

  return (
    <Layout naslov={t('nadzor.izbornik')}>
      <div className="sekcija-naslov" style={{ marginTop: 0 }}>{t('nadzor.slobodni')} ({slobodni.length})</div>
      {slobodni.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('nadzor.sviZauzeti')}</p></div>
      ) : (
        <div className="slobodni-grid">
          {slobodni.map((r) => <RadnikChip key={r.id} r={r} onPromjena={ucitajRadnike} smije={smijeOdsutnost} />)}
        </div>
      )}
      <div className="sekcija-naslov">{tekuci.length} {t('nadzor.uTijeku')}</div>
      {tekuci.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('nadzor.nemaTekucih')}</p></div>
      ) : (
        <div className="op-tablica" style={{ overflowX: 'auto' }}>
          <div className="tr-head">
            <div>{t('nadzor.vozilo')}</div><div>{t('nadzor.radnik')}</div>
            <div>{t('nadzor.operacija')}</div><div>{t('nadzor.trajanje')}</div><div></div>
          </div>
          {tekuci.map(({ n, op, z }) => (
            <div className="tr-red" key={z.id} onClick={() => nav(`/nalozi/${n.id}`)}>
              <div className="tr-voz">{n.vozilo?.gb}
                {[n.vozilo?.marka, n.vozilo?.model].filter(Boolean).length > 0 && (
                  <span className="tr-voz-ime">{[n.vozilo?.marka, n.vozilo?.model].filter(Boolean).join(' ')}</span>
                )}
              </div>
              <div className="tr-radnik">{(() => {
                const rade = radeNaZadatku(z)
                if (rade.length === 0) return '—'
                if (rade.length === 1) return rade[0].ime
                // Više radnika → uz svako ime gumb × za odjavu samo njega.
                return rade.map((r) => (
                  <div key={r.id} className="tr-radnik-red">
                    <span>{r.ime}</span>
                    <button className="tr-odjava-jednog" title={t('Nadzor.odjaviSamo', { ime: r.ime })}
                      aria-label={t('Nadzor.odjaviSamo', { ime: r.ime })}
                      disabled={radiId === `${z.id}-${r.id}`} onClick={(e) => odjaviRadnika(n, z, r, e)}>
                      {radiId === `${z.id}-${r.id}` ? '…' : '×'}
                    </button>
                  </div>
                ))
              })()}</div>
              <div className="tr-oper"><span className="tr-op">{op.kategorija}:</span> {z.opis}</div>
              <div className="tr-traj">{trajanjeDugo(sesija(z, sada))}</div>
              <div className="tr-akcija">
                <button className="btn mali sekund" disabled={radiId === z.id} onClick={(e) => odjavi(n, z, e)}>
                  {radiId === z.id ? '…' : t(radeNaZadatku(z).length > 1 ? 'Nadzor.odjaviSve' : 'nadzor.odjavi')}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </Layout>
  )
}

// --- Vozila u radu: kartice po aktivnom nalogu -------------------------------
export function VozilaURadu() {
  const { t } = useT()
  const nav = useNavigate()
  const { nalozi, greska, sada } = useNadzor()

  if (greska) return <Layout naslov={t('nadzor.vozilaURadu')}><div className="greska">{greska}</div></Layout>
  if (!nalozi) return <Layout naslov={t('nadzor.vozilaURadu')}><Spinner /></Layout>

  // Prikaži samo naloge koji su stvarno "u radu" (ne otvorene ni završene).
  // Sortiraj: prvo oni na kojima netko trenutno radi (zeleni), pa ostali.
  const uRadu = nalozi
    .filter((n) => n.status === 'u_radu')
    .sort((a, b) => (radiSe(b) ? 1 : 0) - (radiSe(a) ? 1 : 0))

  return (
    <Layout naslov={t('nadzor.vozilaURadu')}>
      {uRadu.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('nadzor.nemaAktivnih')}</p></div>
      ) : (
        <div className="nad-grid">
          {uRadu.map((n) => (
            <KartaNaloga key={n.id} n={n} sada={sada} onClick={() => nav(`/nalozi/${n.id}`)} />
          ))}
        </div>
      )}
      <GotoviKamioni />
    </Layout>
  )
}

// Gotovi kamioni koji još stoje u krugu radione (GPS) — premješteno s „Spremnih
// priključnih vozila" (Toni 25.11.2026.: priključna vozila na jednom mjestu).
function GotoviKamioni() {
  const { t } = useT()
  const nav = useNavigate()
  const [k, setK] = useState(null)
  const [otv, setOtv] = useState(false)
  useEffect(() => { api.spremneSlepe().then((d) => setK(d.kamioni || [])).catch(() => setK(null)) }, [])
  if (!k || k.length === 0) return null
  return (
    <div className="karta" style={{ marginTop: 14 }}>
      <div className="fs-glava" onClick={() => setOtv((o) => !o)} style={{ cursor: 'pointer' }}>
        <strong>{t('Nadzor.gotoviKamioni', { n: k.length })}</strong>
        <span className="meta">{otv ? '▲' : '▼'}</span>
      </div>
      {otv && (
        <>
          <p className="meta" style={{ marginTop: 4 }}>{t('Nadzor.gotoviOpis')}</p>
          {k.map((x) => (
            <div className="sp-red" key={x.gb}>
              <div className="sp-info" onClick={() => x.nalog_id && nav(`/nalozi/${x.nalog_id}`)}>
                <div className="sp-gb">🚚 {x.gb}<ZadnjiVozac gb={x.gb} /></div>
                <div className="meta">{[x.reg, x.tip].filter(Boolean).join(' · ') || '—'}{x.broj ? ` · ${x.broj}` : ''}</div>
              </div>
              <span className="sp-gps">
                {x.udaljenost_m != null
                  ? `📍 ${x.udaljenost_m < 1000 ? `${x.udaljenost_m} m` : `${(x.udaljenost_m / 1000).toFixed(1).replace('.', ',')} km`}`
                  : (x.ima_gps ? t('Nadzor.radiona') : t('Nadzor.nemaGps'))}
              </span>
            </div>
          ))}
        </>
      )}
    </div>
  )
}

function KartaNaloga({ n, sada, onClick }) {
  const { t } = useT()
  const foto = n.vozilo?.slika || (n.fotografije && n.fotografije[0]?.putanja)
  const aktivan = radiSe(n)
  // Postotak dovršenosti: gotove / ukupno operacija (zadataka).
  const zadaci = n.operacije.reduce((a, op) => a.concat(op.zadaci), [])
  const uk = zadaci.length
  const got = zadaci.filter((z) => z.gotovo).length
  const pct = uk ? Math.round((got / uk) * 100) : 0
  return (
    <div className={'nad-karta' + (aktivan ? ' radi' : '')} onClick={onClick}>
      {uk > 0 && (
        <div className="nad-prog">
          <div className="nad-prog-traka"><div className="nad-prog-ispuna" style={{ width: pct + '%' }} /></div>
          <div className="nad-prog-lbl">{t('Nadzor.postotak', { pct, got, uk })}</div>
        </div>
      )}
      <div className="nad-glava">
        <div className="nad-slika">
          {foto ? <img src={medijUrl(foto)} alt={n.vozilo?.gb} /> : <span className="nad-slika-ph">🚚</span>}
        </div>
        <div className="nad-info">
          <div className="nad-gb">{n.vozilo?.gb}</div>
          <ZadnjiVozac gb={n.vozilo?.gb} prefiks="" style={{ display: 'block', fontSize: 12, opacity: 0.85 }} />
          <div className="nad-meta">{datum(n.kreiran)}</div>
          {n.vozilo?.registracija && <div className="nad-meta">{n.vozilo.registracija}</div>}
          {n.voditelj && <div className="nad-vod">{n.voditelj.ime}</div>}
        </div>
      </div>
      <div className="nad-tijelo">
        <div className="nad-red nad-zaglavlje"><div>{t('nadzor.operacija')}</div><div>{t('nadzor.radnik')}</div></div>
        {n.operacije.length === 0 && <div className="nad-prazno">{t('nadzor.nemaOperacija')}</div>}
        {n.operacije.map((op) => op.zadaci.map((z) => {
          const radi = !!z.zapoceto
          return (
            <div className="nad-red" key={z.id}>
              <div className="nad-posao">
                <span className="nad-op">{op.kategorija}</span>
                {z.opis && <span className={'nad-opis ' + (z.gotovo ? 'ok' : 'nije')}>{z.opis}</span>}
              </div>
              <div className="nad-radnik">
                {radniciZadatka(z).map((r) => <span key={r.id} className="nad-ime">{kratkoIme(r.ime)}</span>)}
                {radi && <span className="nad-timer">{trajanje(sesija(z, sada))}</span>}
              </div>
            </div>
          )
        }))}
      </div>
    </div>
  )
}
