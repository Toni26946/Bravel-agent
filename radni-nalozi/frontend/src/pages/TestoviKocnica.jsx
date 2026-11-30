import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Prazno, Spinner, useAutoOsvjezi } from '../ui'
import ZadnjiVozac from '../ZadnjiVozac'
import { useT } from '../i18n'

// Testovi kočnica s Cartec valjaka (računalo u radioni šalje svako mjerenje).
// Gore: testovi kojima ne znamo vozilo → pitanje „Test kočnica u HH:MM — koje vozilo?" s gumbima.

const vrijeme = (iso) => { try { return new Date(iso).toLocaleTimeString('hr-HR', { hour: '2-digit', minute: '2-digit' }) } catch { return '' } }
const dan = (iso) => { try { return new Date(iso).toLocaleDateString('hr-HR') } catch { return '' } }
const kN = (n) => (n / 1000).toLocaleString('hr-HR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

const LOSA_RAZLIKA = 25   // % razlike lijevo/desno iznad koje je osovina crvena

// Kotač: tamni pravokutnik; slabija strana kod prevelike razlike je crvena.
function Kotac({ los, prazan }) {
  return (
    <div style={{
      width: 24, height: 58, borderRadius: 7, flex: '0 0 auto',
      background: prazan ? 'transparent' : (los ? 'var(--crveno, #c62828)' : '#1f2937'),
      border: prazan ? '2px dashed #9ca3af' : 'none',
    }} />
  )
}

function Sila({ m, p, strana }) {
  const { t } = useT()
  const kljuc = strana === 'L' ? 'sila_lijevo' : 'sila_desno'
  const drugi = strana === 'L' ? 'sila_desno' : 'sila_lijevo'
  const slabijaRucna = !!p && p.razlika_pct > LOSA_RAZLIKA && p[kljuc] < p[drugi]
  return (
    <div style={{ textAlign: strana === 'L' ? 'right' : 'left', minWidth: 0 }}>
      <div style={{ fontSize: 24, fontWeight: 800, lineHeight: 1.1 }}>
        {m ? kN(m[kljuc]) : '—'}<span style={{ fontSize: 13, fontWeight: 400, color: 'var(--muted)' }}> kN</span>
      </div>
      {p && (
        <div style={{ fontSize: 13, color: slabijaRucna ? 'var(--crveno, #c62828)' : 'var(--muted)', fontWeight: slabijaRucna ? 700 : 400 }}>
          {t('TestoviKocnica.rucnaKn', { kn: kN(p[kljuc]) })}
        </div>
      )}
    </div>
  )
}

// Jedna osovina gledana odozgo: sila lijevo — kotač — osovina s razlikom — kotač — sila desno.
function RedOsovine({ br, m, p }) {
  const { t } = useT()
  const losa = !!m && m.razlika_pct > LOSA_RAZLIKA
  const slabijaL = losa && m.sila_lijevo < m.sila_desno
  const slabijaD = losa && m.sila_desno < m.sila_lijevo
  const losaRucna = !!p && p.razlika_pct > LOSA_RAZLIKA
  return (
    <>
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) auto minmax(96px,1.1fr) auto minmax(0,1fr)', alignItems: 'center', gap: 8, padding: '8px 0 2px' }}>
      <Sila m={m} p={p} strana="L" />
      <Kotac los={slabijaL} prazan={!m} />
      <div style={{ position: 'relative', height: 58, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div style={{ position: 'absolute', left: 0, right: 0, top: '50%', height: 8, marginTop: -4, borderRadius: 4, background: m ? '#9ca3af' : 'transparent', borderTop: m ? 'none' : '2px dashed #9ca3af' }} />
        <div style={{
          position: 'relative', padding: '4px 10px', borderRadius: 999, textAlign: 'center', lineHeight: 1.2, whiteSpace: 'nowrap',
          background: losa ? 'var(--crveno, #c62828)' : (m ? '#e8f5e9' : '#f3f4f6'),
          color: losa ? '#fff' : (m ? '#1b5e20' : '#6b7280'), border: '2px solid #fff',
        }}>
          <div style={{ fontSize: 12 }}>{t('TestoviKocnica.osovinaBr', { br })}</div>
          <div style={{ fontSize: 15, fontWeight: 800 }}>
            {m ? t('TestoviKocnica.razlika', { p: m.razlika_pct.toLocaleString('hr-HR') }) : t('TestoviKocnica.nijeIzmjerena')}
          </div>
        </div>
      </div>
      <Kotac los={slabijaD} prazan={!m} />
      <Sila m={m} p={p} strana="D" />
    </div>
    {/* Ručna kočnica ima svoju razliku lijevo/desno (isti prag kao radna). */}
    <div style={{ textAlign: 'center', minHeight: 6, paddingBottom: 6 }}>
      {p && (
        <span style={{
          display: 'inline-block', padding: '2px 10px', borderRadius: 999, fontSize: 13, fontWeight: 700,
          background: losaRucna ? 'var(--crveno, #c62828)' : '#f3f4f6', color: losaRucna ? '#fff' : '#374151',
        }}>
          {t('TestoviKocnica.rucnaRazlika', { p: p.razlika_pct.toLocaleString('hr-HR') })}
        </span>
      )}
    </div>
    </>
  )
}

// Crtež vozila odozgo: po jedan red za svaku osovinu (i one koje nisu izmjerene, da se vidi da fale).
export function CrtezOsovina({ mjerenja }) {
  const { t } = useT()
  const vazeca = mjerenja.filter((m) => m.vazece)
  if (!vazeca.length) return null
  const radna = {}; const parkirna = {}
  vazeca.forEach((m) => { (m.vrsta === 'parkirna' ? parkirna : radna)[m.osovina] = m })
  const zadnja = Math.max(...vazeca.map((m) => m.osovina))
  const brojevi = Array.from({ length: zadnja }, (_, i) => i + 1)
  return (
    <div style={{ marginTop: 10, maxWidth: 520 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: 0.5 }}>
        <span>{t('TestoviKocnica.lijevo')}</span><span>{t('TestoviKocnica.prednjiKraj')}</span><span>{t('TestoviKocnica.desno')}</span>
      </div>
      {brojevi.map((br) => <RedOsovine key={br} br={br} m={radna[br]} p={parkirna[br]} />)}
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>
        {t('TestoviKocnica.napomenaSila', { limit: LOSA_RAZLIKA })}
      </div>
    </div>
  )
}

export function TablicaMjerenja({ mjerenja, sveVerzije = false }) {
  const { t } = useT()
  const red = sveVerzije ? mjerenja : mjerenja.filter((m) => m.vazece)
  if (!red.length) return null
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14, marginTop: 6 }}>
      <thead>
        <tr style={{ textAlign: 'left', color: 'var(--muted)', fontSize: 12 }}>
          <th>{t('TestoviKocnica.thOsovina')}</th><th>{t('TestoviKocnica.thLijevo')}</th><th>{t('TestoviKocnica.thDesno')}</th><th>{t('TestoviKocnica.thRazlika')}</th><th>{t('TestoviKocnica.thVrijeme')}</th>
        </tr>
      </thead>
      <tbody>
        {red.map((m) => (
          <tr key={m.id} style={{ borderTop: '1px solid var(--rub, #e5e7eb)', opacity: m.vazece ? 1 : 0.5 }}>
            <td>{m.vrsta === 'parkirna' ? '🅿️ ' : ''}{m.osovina}.{!m.vazece && <small>{t('TestoviKocnica.ponovljeno')}</small>}</td>
            <td>{kN(m.sila_lijevo)}</td>
            <td>{kN(m.sila_desno)}</td>
            <td style={{ color: m.razlika_pct > 25 ? 'var(--crveno, #c62828)' : undefined, fontWeight: m.razlika_pct > 25 ? 700 : 400 }}>
              {m.razlika_pct.toLocaleString('hr-HR')} %
            </td>
            <td>{vrijeme(m.vrijeme)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// Samo pregled rezultata (Toni 19.11.2026.: „tu hoću samo rezultate") — mjeri se u
// zasebnoj aplikaciji Valjci (/valjci), tamo se upisuju i vozila.
function KarticaTesta({ test }) {
  const { t } = useT()
  const [povijest, setPovijest] = useState(false)
  const imaPonovljenih = test.mjerenja.some((m) => !m.vazece)
  return (
    <div className="card">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <b>{t('TestoviKocnica.testU', { vrijeme: vrijeme(test.pocetak), dan: dan(test.pocetak) })}</b>
        <span style={{ color: 'var(--muted)', fontSize: 13 }}>{t('TestoviKocnica.osov', { n: test.osovina })}</span>
      </div>
      <div style={{ fontSize: 14, marginTop: 2 }}>
        {test.gb ? <>GB <b>{test.gb}</b><ZadnjiVozac gb={test.gb} /></> : <span style={{ color: 'var(--muted)' }}>{t('TestoviKocnica.voziloNijeUpisano')}</span>}
        {test.nalog && <> · <Link to={`/nalozi/${test.nalog.id}`}>{test.nalog.broj}</Link></>}
      </div>
      <CrtezOsovina mjerenja={test.mjerenja} />
      {povijest && <TablicaMjerenja mjerenja={test.mjerenja} sveVerzije />}
      {imaPonovljenih && (
        <button className="btn ghost" style={{ width: 'auto', margin: '6px 0 0', fontSize: 12, padding: '4px 10px' }} onClick={() => setPovijest(!povijest)}>
          {povijest ? t('TestoviKocnica.sakrijPonovljena') : t('TestoviKocnica.prikaziPonovljena')}
        </button>
      )}
    </div>
  )
}

// Zapis: valjci su radili, a u aplikaciji Valjci nije bilo upisano vozilo (javljeno na WhatsApp).
function Upozorenja({ lista }) {
  const { t } = useT()
  const [sve, setSve] = useState(false)
  if (!lista?.length) return null
  const prikaz = sve ? lista : lista.slice(0, 3)
  return (
    <div className="card" style={{ borderLeft: '4px solid #e65100' }}>
      <b>{t('TestoviKocnica.bezVozila', { n: lista.length })}</b>
      {prikaz.map((z) => (
        <div key={z.id} style={{ fontSize: 13, marginTop: 4 }}>
          {vrijeme(z.vrijeme)} · {dan(z.vrijeme)} — <span style={{ color: 'var(--muted)' }}>{z.rezultat || ''}</span>
        </div>
      ))}
      {lista.length > 3 && (
        <button className="btn ghost" style={{ width: 'auto', margin: '6px 0 0', fontSize: 12, padding: '4px 10px' }} onClick={() => setSve(!sve)}>
          {sve ? t('TestoviKocnica.manje') : t('TestoviKocnica.prikaziSve')}
        </button>
      )}
    </div>
  )
}

export default function TestoviKocnica() {
  const { t } = useT()
  const [testovi, setTestovi] = useState(null)
  const [upozorenja, setUpozorenja] = useState([])
  const [greska, setGreska] = useState('')
  const ucitaj = () => Promise.all([api.testoviKocnica({ status: 'otvoreni' }), api.testoviKocnica({ status: 'vezan' }), api.valjciUpozorenja().catch(() => [])])
    .then(([o, v, z]) => {
      setTestovi([...o, ...v].sort((a, b) => new Date(b.pocetak) - new Date(a.pocetak)))
      setUpozorenja(z || [])
      setGreska('')
    })
    .catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])
  useAutoOsvjezi(ucitaj, 15000)

  return (
    <Layout naslov={t('TestoviKocnica.naslov')} nazad={true}>
      {greska && <div className="card" style={{ color: 'var(--crveno)' }}>{greska}</div>}
      <Upozorenja lista={upozorenja} />
      {!testovi ? <Spinner /> : (
        !testovi.length ? <Prazno emo="🛞" tekst={t('TestoviKocnica.nemaTestova')} /> : testovi.map((x) => <KarticaTesta key={x.id} test={x} />)
      )}
    </Layout>
  )
}
