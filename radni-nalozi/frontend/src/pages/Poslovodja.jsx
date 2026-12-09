import { useEffect, useMemo, useState } from 'react'
import { Navigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { useAuth } from '../auth'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import ZadnjiVozac from '../ZadnjiVozac'

// Tekst s **podebljanim** dijelovima (prijevodi čuvaju cijele rečenice).
function Jako({ tekst }) {
  return tekst.split('**').map((d, i) => (i % 2 ? <strong key={i}>{d}</strong> : <span key={i}>{d}</span>))
}

// AI Poslovođa — Faza 1: Učinak (shadow), Norme (cijene posla), Postavke.
export default function Poslovodja() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const voditelj = korisnik?.uloga === 'voditelj'
  const [tab, setTab] = useState('ucinak')

  // AI Poslovođa je (za sad) vidljiva samo vlasniku.
  if (korisnik && !korisnik.ai_poslovodja) return <Navigate to="/" replace />

  return (
    <Layout naslov={t('tab.poslovodja')}>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('pos.opis')}</p>
      <div className="pos-tabovi no-print" style={{ marginBottom: 10 }}>
        <button className={'pos-tab' + (tab === 'ucinak' ? ' akt' : '')} onClick={() => setTab('ucinak')}>📊 {t('pos.ucinak')}</button>
        <button className={'pos-tab' + (tab === 'ljestvica' ? ' akt' : '')} onClick={() => setTab('ljestvica')}>🏆 {t('pos.ljestvica')}</button>
        <button className={'pos-tab' + (tab === 'klik' ? ' akt' : '')} onClick={() => setTab('klik')}>{t('Poslovodja.tabKlik')}</button>
        <button className={'pos-tab' + (tab === 'sumnjivo' ? ' akt' : '')} onClick={() => setTab('sumnjivo')}>{t('Poslovodja.tabSumnjivo')}</button>
        <button className={'pos-tab' + (tab === 'norme' ? ' akt' : '')} onClick={() => setTab('norme')}>💶 {t('pos.norme')}</button>
        <button className={'pos-tab' + (tab === 'postavke' ? ' akt' : '')} onClick={() => setTab('postavke')}>⚙️ {t('pos.postavke')}</button>
      </div>
      {tab === 'ucinak' && <Ucinak t={t} />}
      {tab === 'ljestvica' && <Ljestvica t={t} />}
      {tab === 'klik' && <KlikBonus voditelj={voditelj} />}
      {tab === 'sumnjivo' && <SumnjivoBrzi />}
      {tab === 'norme' && <Norme t={t} voditelj={voditelj} />}
      {tab === 'postavke' && <Postavke t={t} voditelj={voditelj} />}
    </Layout>
  )
}

function Ucinak({ t }) {
  const [dana, setDana] = useState(30)
  const [d, setD] = useState(null)
  const ucitaj = (n = dana) => { setD(null); api.ucinak(n).then(setD).catch(() => setD({ redovi: [] })) }
  useEffect(() => { ucitaj(dana) }, [dana])
  const eur = (x) => (x || 0).toLocaleString('hr-HR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })

  return (
    <div>
      <div className="vz-filteri" style={{ marginBottom: 8 }}>
        {[30, 90, 180].map((n) => (
          <button key={n} className={'vz-fil' + (dana === n ? ' akt' : '')} onClick={() => setDana(n)}>{n} {t('pos.dana')}</button>
        ))}
      </div>
      {d && d.shadow && <div className="pos-shadow">🧪 {t('pos.shadowObavijest')}</div>}
      {d === null ? <Spinner /> : d.redovi.length === 0 ? (
        <p className="meta">{t('pos.nemaUcinka')}</p>
      ) : (
        <>
          {d.eur_po_normi === 0 && <div className="pos-upozorenje">⚠️ {t('pos.nemaEur')}</div>}
          <div className="karta">
            <table className="di-tab">
              <thead>
                <tr>
                  <th>#</th><th>{t('pos.radnik')}</th><th>{t('pos.poslova')}</th>
                  <th>{t('pos.normaSati')}</th><th>{t('pos.zarada')}</th>
                </tr>
              </thead>
              <tbody>
                {d.redovi.map((r, i) => (
                  <tr key={r.radnik}>
                    <td>{i + 1}</td>
                    <td><strong>{r.radnik}</strong></td>
                    <td>{r.broj_poslova}</td>
                    <td>{r.norma_sati.toLocaleString('hr-HR')} h</td>
                    <td>{d.eur_po_normi > 0 ? eur(r.procijenjena_zarada) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.bez_norme > 0 && <p className="meta">{t('pos.bezNorme', { n: d.bez_norme })}</p>}
        </>
      )}
    </div>
  )
}

function Ljestvica({ t }) {
  const [dana, setDana] = useState(7)
  const [d, setD] = useState(null)
  useEffect(() => { setD(null); api.ljestvica(dana).then(setD).catch(() => setD({ redovi: [] })) }, [dana])
  const eur = (x) => (x || 0).toLocaleString('hr-HR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
  const medalja = (i) => (i === 0 ? '🥇' : i === 1 ? '🥈' : i === 2 ? '🥉' : i + 1)
  return (
    <div>
      <div className="vz-filteri" style={{ marginBottom: 8 }}>
        {[7, 30, 90].map((n) => (
          <button key={n} className={'vz-fil' + (dana === n ? ' akt' : '')} onClick={() => setDana(n)}>{n} {t('pos.dana')}</button>
        ))}
      </div>
      {d === null ? <Spinner /> : d.redovi.length === 0 ? (
        <p className="meta">{t('pos.ljestvicaPrazno')}</p>
      ) : (
        <>
          {d.eur_po_normi === 0 && <div className="pos-upozorenje">⚠️ {t('pos.nemaEur')}</div>}
          <div className="karta">
            <table className="di-tab">
              <thead>
                <tr><th>#</th><th>{t('pos.radnik')}</th><th>{t('pos.poslova')}</th><th>{t('pos.zarada')}</th></tr>
              </thead>
              <tbody>
                {d.redovi.map((r, i) => (
                  <tr key={r.radnik_id} className={i < 3 ? 'lj-top' : ''}>
                    <td style={{ fontSize: i < 3 ? 18 : 14 }}>{medalja(i)}</td>
                    <td><strong>{r.ime}</strong></td>
                    <td>{r.broj_poslova}</td>
                    <td className="pos-cijena">{eur(r.zarada_eur)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="meta" style={{ marginTop: 8 }}>{t('pos.ljestvicaNapo')}</p>
        </>
      )}
    </div>
  )
}

function KlikBonus({ voditelj }) {
  const { t } = useT()
  const [dana, setDana] = useState(30)
  const [d, setD] = useState(null)
  const [pool, setPool] = useState('')
  const [poruka, setPoruka] = useState('')
  const ucitaj = (n = dana) => {
    setD(null)
    api.klikBonus(n).then((x) => { setD(x); setPool(x.pool_eur || 0) }).catch(() => setD({ redovi: [] }))
  }
  useEffect(() => { ucitaj(dana) }, [dana])
  const eur = (x) => (x || 0).toLocaleString('hr-HR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
  const spremiPool = async () => {
    await api.klikPostavke({ pool: Number(pool) || 0 })
    setPoruka(t('Poslovodja.spremljeno')); setTimeout(() => setPoruka(''), 2000); ucitaj(dana)
  }
  return (
    <div>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>
        <Jako tekst={t('Poslovodja.klikOpis', { cutoff: d?.cutoff || '07:00', deadline: d?.deadline || '07:10' })} />
      </p>
      <div className="vz-filteri" style={{ marginBottom: 8 }}>
        {[30, 90, 180].map((n) => (
          <button key={n} className={'vz-fil' + (dana === n ? ' akt' : '')} onClick={() => setDana(n)}>{n} {t('pos.dana')}</button>
        ))}
      </div>
      {voditelj && (
        <div className="btn-red no-print" style={{ marginBottom: 8, gap: 8, alignItems: 'center' }}>
          <span className="meta">{t('Poslovodja.mjesecniPool')}</span>
          <input className="pos-min" type="number" min="0" step="50" value={pool} onChange={(e) => setPool(e.target.value)} style={{ width: 120 }} />
          <button className="btn sekund mali" onClick={spremiPool}>{t('Poslovodja.spremiPool')}</button>
          {poruka && <span className="uspjeh">{poruka}</span>}
        </div>
      )}
      <div className="pos-shadow">{t('Poslovodja.shadowKlik')}</div>
      {d === null ? <Spinner /> : d.redovi.length === 0 ? (
        <p className="meta">{t('Poslovodja.nemaPodataka')}</p>
      ) : (
        <div className="karta">
          <table className="di-tab">
            <thead>
              <tr><th>#</th><th>{t('pos.radnik')}</th><th>{t('Poslovodja.thJutara')}</th><th>{t('Poslovodja.thNaVrijeme')}</th><th>{t('Poslovodja.thPrekrsaji')}</th><th>%</th><th>{t('Poslovodja.thBonus')}</th></tr>
            </thead>
            <tbody>
              {d.redovi.map((r) => (
                <tr key={r.radnik_id} className={r.prekrsaji === 0 ? 'lj-top' : ''}>
                  <td>{r.mjesto}</td>
                  <td><strong>{r.ime}</strong></td>
                  <td>{r.ocekivano}</td>
                  <td>{r.na_vrijeme}</td>
                  <td style={r.prekrsaji > 0 ? { color: '#b3261e', fontWeight: 700 } : null}>{r.prekrsaji}</td>
                  <td>{r.postotak}%</td>
                  <td className="pos-cijena">{d.pool_eur > 0 ? eur(r.bonus_eur) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function SumnjivoBrzi() {
  const { t } = useT()
  const [dana, setDana] = useState(1)
  const [prag, setPrag] = useState(120)
  const [d, setD] = useState(null)
  useEffect(() => { setD(null); api.sumnjivoBrzi(dana, prag).then(setD).catch(() => setD({ redovi: [] })) }, [dana, prag])
  const mmss = (s) => { s = Math.max(0, Math.floor(s)); const m = Math.floor(s / 60), x = s % 60; return (m > 0 ? m + ' min ' : '') + x + ' s' }
  const vrijeme = (iso) => { try { return new Date(iso).toLocaleString('hr-HR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) } catch { return '—' } }
  return (
    <div>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>
        {t('Poslovodja.sumnjivoOpis')}
      </p>
      <div className="vz-filteri" style={{ marginBottom: 8 }}>
        {[1, 3, 7, 30].map((n) => (
          <button key={n} className={'vz-fil' + (dana === n ? ' akt' : '')} onClick={() => setDana(n)}>{n === 1 ? t('Poslovodja.danas') : t('Poslovodja.nDana', { n })}</button>
        ))}
      </div>
      <div className="vz-filteri" style={{ marginBottom: 8 }}>
        <span className="meta" style={{ alignSelf: 'center', marginRight: 4 }}>{t('Poslovodja.prag')}</span>
        {[60, 120, 300, 600].map((s) => (
          <button key={s} className={'vz-fil' + (prag === s ? ' akt' : '')} onClick={() => setPrag(s)}>{s < 120 ? s + ' s' : (s / 60) + ' min'}</button>
        ))}
      </div>
      {d === null ? <Spinner /> : d.redovi.length === 0 ? (
        <p className="meta">{t('Poslovodja.nemaSumnjivih')}</p>
      ) : (
        <div className="karta">
          <table className="di-tab">
            <thead>
              <tr><th>GB</th><th>{t('nadzor.operacija')}</th><th>{t('Poslovodja.thMehanicar')}</th><th>{t('nadzor.trajanje')}</th><th>{t('pos.normaMin')}</th><th>{t('Poslovodja.thKraj')}</th></tr>
            </thead>
            <tbody>
              {d.redovi.map((r) => (
                <tr key={r.zadatak_id}>
                  <td><strong>{r.gb || '—'}</strong>{r.registracija ? <div className="meta">{r.registracija}</div> : null}<ZadnjiVozac gb={r.gb} prefiks="" style={{ display: 'block', fontSize: 12 }} /></td>
                  <td>{r.kategorija}{r.opis ? <div className="meta">{r.opis}</div> : null}</td>
                  <td>{(r.mehanicari || []).join(', ') || '—'}</td>
                  <td style={{ color: '#b3261e', fontWeight: 700, whiteSpace: 'nowrap' }}>{mmss(r.trajanje_sek)}{!r.pokrenuo && <div className="meta">{t('Poslovodja.bezPocinjem')}</div>}</td>
                  <td className="meta" style={{ whiteSpace: 'nowrap' }}>{r.norma_min ? r.norma_min + ' min' : '—'}</td>
                  <td className="meta" style={{ whiteSpace: 'nowrap' }}>{vrijeme(r.kraj)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="meta" style={{ marginTop: 8 }}>{t('Poslovodja.sumnjivoNapomena')}</p>
    </div>
  )
}

function Norme({ t, voditelj }) {
  const [redovi, setRedovi] = useState(null)
  const [q, setQ] = useState('')
  const [radi, setRadi] = useState(false)
  const ucitaj = () => api.norme().then(setRedovi).catch(() => setRedovi([]))
  useEffect(() => { ucitaj() }, [])

  const filt = useMemo(() => {
    const u = q.trim().toLowerCase()
    return (redovi || []).filter((n) => !u || n.kategorija.toLowerCase().includes(u))
  }, [redovi, q])

  const preracunaj = async () => {
    if (!window.confirm(t('pos.potvrdiPreracun'))) return
    setRadi(true)
    try { await api.preracunajNorme(); ucitaj() } finally { setRadi(false) }
  }

  return (
    <div>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('pos.normeOpis')}</p>
      <p className="meta mob-skrij" style={{ marginTop: -4 }}>{t('pos.cijenaOpis')}</p>
      <div className="btn-red no-print" style={{ marginBottom: 8, gap: 8 }}>
        <input className="pretraga-input" placeholder={t('pos.traziNorma')} value={q} onChange={(e) => setQ(e.target.value)} />
        {voditelj && <button className="btn sekund mali" disabled={radi} onClick={preracunaj}>🔄 {t('pos.preracunaj')}</button>}
      </div>
      {redovi === null ? <Spinner /> : (
        <div className="karta">
          <table className="di-tab">
            <thead>
              <tr>
                <th>{t('pos.kategorija')}</th><th>{t('pos.uzoraka')}</th>
                <th>{t('pos.medijan')}</th><th>{t('pos.normaMin')}</th>
                <th>{t('pos.cijena')}</th>
                {voditelj && <th className="no-print"></th>}
              </tr>
            </thead>
            <tbody>
              {filt.map((n) => (
                <NormaRed key={n.id} n={n} voditelj={voditelj} onPromjena={ucitaj} t={t} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function NormaRed({ n, voditelj, onPromjena, t }) {
  const [v, setV] = useState(n.norma_min)
  const [radi, setRadi] = useState(false)
  const promijenjeno = v !== n.norma_min
  const spremi = async () => {
    setRadi(true)
    try { await api.azurirajNormu(n.id, { norma_min: Number(v) }); onPromjena() } finally { setRadi(false) }
  }
  const vratiAuto = async () => { setRadi(true); try { await api.azurirajNormu(n.id, { rucno: false }); onPromjena() } finally { setRadi(false) } }
  return (
    <tr className={n.broj_uzoraka < 15 ? 'pos-malo' : ''}>
      <td>{n.kategorija}{n.rucno && <span className="pos-znak">{t('pos.rucno')}</span>}</td>
      <td>{n.broj_uzoraka}{n.broj_uzoraka < 15 && <span className="pos-slab" title={t('pos.slabOpis')}>⚠</span>}</td>
      <td className="meta">{n.medijan_min ?? '—'}{n.p60_min ? ` / ${n.p60_min}` : ''}</td>
      <td>
        {voditelj ? (
          <input className="pos-min" type="number" min="0" value={v} onChange={(e) => setV(e.target.value)} />
        ) : (<strong>{n.norma_min}</strong>)} <span className="meta">min</span>
      </td>
      <td className="pos-cijena">{(n.cijena_eur || 0).toLocaleString('hr-HR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 })}</td>
      {voditelj && (
        <td className="no-print" style={{ whiteSpace: 'nowrap' }}>
          {promijenjeno && <button className="ikonbtn" disabled={radi} onClick={spremi} title={t('pos.spremi')}>✓</button>}
          {n.rucno && <button className="ikonbtn" disabled={radi} onClick={vratiAuto} title={t('pos.vratiAuto')}>↩️</button>}
        </td>
      )}
    </tr>
  )
}

function Postavke({ t, voditelj }) {
  const [p, setP] = useState(null)
  const [poruka, setPoruka] = useState('')
  const [info, setInfo] = useState(null)
  const [rekRadi, setRekRadi] = useState(false)
  const [rekPoruka, setRekPoruka] = useState('')
  useEffect(() => { api.poslovodjaPostavke().then(setP).catch(() => setP({ eur_po_normi: 0, osnovica: 0, shadow: true })) }, [])
  useEffect(() => { api.obracunInfo().then(setInfo).catch(() => setInfo(null)) }, [])
  const spremi = async (izmjene) => {
    const az = await api.azurirajPoslovodjaPostavke(izmjene)
    setP(az); setPoruka(t('pos.spremljeno')); setTimeout(() => setPoruka(''), 2000)
  }
  const rekalibriraj = async () => {
    setRekRadi(true); setRekPoruka('')
    try {
      const r = await api.rekalibriraj()
      if (r.ok && r.valjana) {
        setRekPoruka(t('pos.rekOk', { stopa: r.stopa, n: r.poklopljeno }))
        const [np, ni] = await Promise.all([api.poslovodjaPostavke(), api.obracunInfo()])
        setP(np); setInfo(ni)
      } else {
        setRekPoruka(t('pos.rekLose'))
      }
    } catch { setRekPoruka(t('pos.rekLose')) }
    finally { setRekRadi(false); setTimeout(() => setRekPoruka(''), 6000) }
  }
  if (!p) return <Spinner />
  return (
    <div className="karta" style={{ maxWidth: 460 }}>
      <label style={{ marginTop: 0 }}>{t('pos.eurPoNormi')}</label>
      <input key={p.eur_po_normi} className="pretraga-input" type="number" min="0" step="0.5" defaultValue={p.eur_po_normi}
        disabled={!voditelj} onBlur={(e) => voditelj && spremi({ eur_po_normi: Number(e.target.value) })} />
      <p className="meta" style={{ marginTop: 4 }}>{t('pos.eurOpis')}</p>

      <div className="pos-rekalib">
        <div className="meta" style={{ marginBottom: 6 }}>
          {info && info.zadnji_sync
            ? t('pos.obracunZadnji', { datum: info.zadnji_sync, stopa: info.stopa, n: info.poklopljeno })
            : t('pos.obracunNema')}
        </div>
        {voditelj && (
          <button className="btn sekund mali" disabled={rekRadi} onClick={rekalibriraj}>
            🔄 {t('pos.rekalibriraj')}
          </button>
        )}
        {rekPoruka && <div className="meta" style={{ marginTop: 6 }}>{rekPoruka}</div>}
      </div>

      <label style={{ marginTop: 10 }}>{t('pos.osnovica')}</label>
      <input className="pretraga-input" type="number" min="0" step="10" defaultValue={p.osnovica}
        disabled={!voditelj} onBlur={(e) => voditelj && spremi({ osnovica: Number(e.target.value) })} />
      <p className="meta" style={{ marginTop: 4 }}>{t('pos.osnovicaOpis')}</p>

      <label className="pos-toggle" style={{ marginTop: 12 }}>
        <input type="checkbox" checked={p.shadow} disabled={!voditelj}
          onChange={(e) => voditelj && spremi({ shadow: e.target.checked })} />
        <span>{t('pos.shadowMode')}</span>
      </label>
      <p className="meta" style={{ marginTop: 4 }}>{t('pos.shadowOpis')}</p>
      {poruka && <div className="uspjeh" style={{ marginTop: 8 }}>{poruka}</div>}
    </div>
  )
}
