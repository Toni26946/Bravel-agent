import { Fragment, useEffect, useState } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'

// 🛞 MICHELIN UGOVOR (Toni 08.12.2026.: „PREBACI u Radne naloge") — koje je vozilo (GB) u
// Michelinovom ugovoru za gume. RN je glavni izvor; Flota OS podatak čita odavde. Podaci i
// povijest preneseni iz Flote (167 DA / 86 NE). Uređivanje = obrazac ISPOD odabranog retka.

const izvan = (v) => v.status === 'prodano'

export default function MichelinUgovor() {
  const { t } = useT()
  const [d, setD] = useState(null)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [q, setQ] = useState('')
  const [filtar, setFiltar] = useState('sve')       // sve | da | ne | bez
  const [sviStatusi, setSviStatusi] = useState(false)
  const [uredi, setUredi] = useState(null)
  const [povijest, setPovijest] = useState(null)
  const [radi, setRadi] = useState(false)

  const ucitaj = () => api.michelin().then((x) => { setD(x); setGreska('') }).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])

  const otvori = (v) => {
    setPoruka(''); setGreska('')
    if (uredi?.gb === v.gb) { setUredi(null); return }
    const m = v.michelin || {}
    setUredi({ gb: v.gb, ugovor: m.ugovor === true ? 'da' : m.ugovor === false ? 'ne' : '',
      broj: m.broj || '', od: m.od || '', do: m.do || '', napomena: m.napomena || '' })
    setPovijest(null)
    api.povijestMichelin(v.gb).then(setPovijest).catch(() => setPovijest([]))
  }

  const spremi = async () => {
    const u = uredi
    setRadi(true); setGreska(''); setPoruka('')
    try {
      await api.urediMichelin(u.gb, { ugovor: u.ugovor === 'da' ? true : u.ugovor === 'ne' ? false : null,
        broj: u.broj || null, od: u.od || null, do: u.do || null, napomena: u.napomena || null })
      setPoruka(t('mu.spremljeno', { gb: u.gb }))
      setUredi(null)
      await ucitaj()
    } catch (e) { setGreska(e.message) }
    setRadi(false)
  }

  const ug = (v) => (v.michelin || {}).ugovor
  const tr = q.trim().toLowerCase()
  const redci = (d?.vozila || [])
    .filter((v) => sviStatusi || !izvan(v) || ug(v) != null)
    .filter((v) => filtar === 'sve' || (filtar === 'da' && ug(v) === true) || (filtar === 'ne' && ug(v) === false)
      || (filtar === 'bez' && ug(v) == null))
    .filter((v) => !tr || [v.gb, v.vozilo, v.reg, v.vrsta, (v.michelin || {}).broj]
      .some((x) => String(x || '').toLowerCase().includes(tr)))

  const vrsta = (v) => v.vrsta || (v.kategorija === 'kamion' ? t('mu.kamion') : v.kategorija === 'prikolica' ? t('mu.prikolica') : '')
  const status = (v) => (v.status ? t('sv.' + v.status) : '')
  const razdoblje = (m) => [m.broj, (m.od || m.do) ? `${m.od ? hrDatum(m.od) : '…'} – ${m.do ? hrDatum(m.do) : '…'}` : '']
    .filter(Boolean).join(' · ')
  const ugTekst = (u) => (u === true ? t('mu.ukljucen') : u === false ? t('mu.iskljucen') : t('mu.bezOznake'))

  if (d === null && !greska) return <Layout naslov={t('mu.naslov')}><Spinner /></Layout>

  const obrazac = uredi && (
    <div className="mu-obrazac">
      <div className="mu-polja">
        <label>{t('mu.uUgovoru')}
          <select value={uredi.ugovor} onChange={(e) => setUredi({ ...uredi, ugovor: e.target.value })}>
            <option value="da">{t('mu.da')}</option>
            <option value="ne">{t('mu.ne')}</option>
            <option value="">{t('mu.neoznaceno')}</option>
          </select>
        </label>
        <label>{t('mu.brojUgovora')}
          <input value={uredi.broj} placeholder={t('mu.kadSeZna')} onChange={(e) => setUredi({ ...uredi, broj: e.target.value })} />
        </label>
        <label>{t('mu.od')}
          <input type="date" value={uredi.od} onChange={(e) => setUredi({ ...uredi, od: e.target.value })} />
        </label>
        <label>{t('mu.do')}
          <input type="date" value={uredi.do} onChange={(e) => setUredi({ ...uredi, do: e.target.value })} />
        </label>
      </div>
      <input value={uredi.napomena} placeholder={t('mu.napomena')} onChange={(e) => setUredi({ ...uredi, napomena: e.target.value })} />
      <div className="btn-red">
        <button className="btn mali" disabled={radi} onClick={spremi}>{radi ? t('mu.spremam') : t('mu.spremi')}</button>
        <button className="btn mali sekund" disabled={radi} onClick={() => setUredi(null)}>{t('mu.odustani')}</button>
      </div>
      <div className="pv-povijest mu-povijest">
        <div className="pv-ed-lbl">{t('mu.povijest')}</div>
        {povijest === null ? <div className="pv-dana">…</div>
          : povijest.length === 0 ? <div className="pv-dana">{t('mu.nemaPovijesti')}</div>
          : povijest.slice(0, 10).map((x, i) => (
            <div key={i} className="pv-pov-red">
              <span className="pv-pov-kad">{hrDatum(String(x.kreiran).slice(0, 10))}</span>{' '}
              {x.staro ? ugTekst(x.staro.ugovor) : '—'}{' → '}
              <b>{ugTekst((x.novo || {}).ugovor)}</b>
              {x.novo && (x.novo.broj || x.novo.od || x.novo.do) ? ` (${razdoblje(x.novo)})` : ''}
              <span className="pv-pov-tko">{' · '}{x.izvor && x.izvor !== 'ekran' ? t('mu.izFlote') : (x.autor || '')}</span>
            </div>
          ))}
      </div>
    </div>
  )

  return (
    <Layout naslov={t('mu.naslov')}>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('mu.opis')}</p>
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      {poruka && <div className="meta" style={{ color: '#1f8a5b', marginBottom: 8 }}>✓ {poruka}</div>}
      <div className="pv-alati">
        <input className="pv-trazi" placeholder={t('mu.trazi')} value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="mu-filtar" value={filtar} onChange={(e) => setFiltar(e.target.value)}>
          <option value="sve">{t('mu.sva')}</option>
          <option value="da">{t('mu.samoDa')}</option>
          <option value="ne">{t('mu.samoNe')}</option>
          <option value="bez">{t('mu.neoznacena')}</option>
        </select>
        <label className="pv-samo">
          <input type="checkbox" checked={sviStatusi} onChange={(e) => setSviStatusi(e.target.checked)} />
          {t('mu.iProdana')}
        </label>
        <span className="pv-brojilo">{d ? t('mu.brojilo', { da: d.da, ne: d.ne }) : ''} · {redci.length}</span>
      </div>

      <div className="pv-wrap">
        <table className="pv-tablica mu-tablica">
          <thead>
            <tr>
              <th className="pv-th pv-vozilo">{t('mu.gb')}</th>
              <th className="pv-th pv-vozilo">{t('mu.vozilo')}</th>
              <th className="pv-th mu-sir">{t('mu.vrsta')}</th>
              <th className="pv-th mu-sir">{t('mu.status')}</th>
              <th className="pv-th mu-sir">{t('mu.razdoblje')}</th>
              <th className="pv-th">{t('mu.michelin')}</th>
            </tr>
          </thead>
          <tbody>
            {redci.map((v) => {
              const m = v.michelin || {}
              const otv = uredi?.gb === v.gb
              return (
                <Fragment key={v.gb}>
                  <tr className={'mu-red' + (otv ? ' mu-otvoren' : '')} onClick={() => otvori(v)}>
                    <td className="pv-vozilo"><div className="pv-naziv">{v.gb}</div></td>
                    <td className="pv-vozilo">
                      <div>{v.vozilo || '—'}</div>
                      <div className="pv-meta">{v.reg || ''}</div>
                      <div className="pv-meta mu-mob">{[vrsta(v), status(v), razdoblje(m)].filter(Boolean).join(' · ')}</div>
                    </td>
                    <td className="mu-sir pv-meta">{vrsta(v)}</td>
                    <td className="mu-sir pv-meta">{status(v)}</td>
                    <td className="mu-sir pv-meta">{razdoblje(m)}</td>
                    <td className={'mu-oznaka ' + (m.ugovor === true ? 'mu-da' : m.ugovor === false ? 'mu-ne' : '')}>
                      {m.ugovor === true ? t('mu.da') : m.ugovor === false ? t('mu.ne') : '—'}
                    </td>
                  </tr>
                  {otv && <tr className="mu-ispod"><td colSpan={6}>{obrazac}</td></tr>}
                </Fragment>
              )
            })}
            {!redci.length && <tr><td colSpan={6} className="pv-meta">{t('mu.nema')}</td></tr>}
          </tbody>
        </table>
      </div>
    </Layout>
  )
}
