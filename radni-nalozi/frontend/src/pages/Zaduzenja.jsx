import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner, Prazno, datum } from '../ui'
import { useT } from '../i18n'

// Popis zaduženja kamiona/prikolica (primopredajni obrasci).
export default function Zaduzenja() {
  const { t } = useT()
  const nav = useNavigate()
  const [redovi, setRedovi] = useState(null)
  const [q, setQ] = useState('')

  const ucitaj = () => api.zaduzenja().then(setRedovi).catch(() => setRedovi([]))
  useEffect(() => { ucitaj() }, [])

  const upit = q.trim().toLowerCase()
  const filt = (redovi || []).filter((z) => {
    if (!upit) return true
    return [z.kamion_registracija, z.prikolica_registracija, z.vozac, z.preuzeo]
      .some((v) => (v || '').toString().toLowerCase().includes(upit))
  })

  // Zaduženja koja već imaju razduženje (vozilo vraćeno).
  const razduzena = new Set((redovi || []).filter((z) => z.vrsta === 'razduzenje' && z.zaduzenje_id).map((z) => z.zaduzenje_id))

  // Na mobitelu dva gumba ne stanu u zaglavlje (istisnu naslov) — tamo su na vrhu stranice (.zad-akcije-mob).
  const gumbi = (
    <>
      <button className="btn mali" onClick={() => nav('/zaduzenja/novo')}>+ {t('zad.novo')}</button>
      <button className="btn mali sekund" onClick={() => nav('/zaduzenja/novo-razduzenje')}>↩️ {t('zad.novoRazduzenje')}</button>
    </>
  )
  const akcija = <div className="mob-skrij" style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>{gumbi}</div>

  return (
    <Layout naslov={t('tab.zaduzenja')} akcija={akcija}>
      <div className="zad-akcije-mob">{gumbi}</div>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('zad.opis')}</p>
      <input
        className="pretraga-input"
        style={{ marginBottom: 10 }}
        placeholder={t('zad.trazi')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {redovi === null ? <Spinner /> : filt.length === 0 ? (
        <Prazno emo="🧾" tekst={upit ? t('zad.nemaRezultata') : t('zad.nema')} />
      ) : (
        <div className="karta tab-klizi">
          <table className="di-tab">
            <thead>
              <tr>
                <th>{t('zad.datum')}</th>
                <th>{t('zad.vrsta')}</th>
                <th>{t('zad.kamion')}</th>
                <th>{t('zad.prikolica')}</th>
                <th>{t('zad.vozac')}</th>
                <th>{t('zad.status')}</th>
              </tr>
            </thead>
            <tbody>
              {filt.map((z) => (
                <tr key={z.id} className="klik-red" onClick={() => nav(`/zaduzenja/${z.id}`)}>
                  <td>{datum(z.datum)}</td>
                  <td>
                    {z.vrsta === 'razduzenje'
                      ? <span className="zad-znak zad-razd">↩️ {t('zad.razduzenje')}</span>
                      : <span>{t('zad.naslov')}{razduzena.has(z.id) && <span className="zad-znak zad-ok" style={{ marginLeft: 6 }}>{t('zad.razduzeno')}</span>}</span>}
                  </td>
                  <td><strong>🚚 {z.kamion_registracija || '—'}</strong></td>
                  <td>🛻 {z.prikolica_registracija || '—'}</td>
                  <td>{z.vozac || z.preuzeo || '—'}</td>
                  <td>
                    <span className={'zad-znak ' + (z.status === 'zavrseno' ? 'zad-ok' : 'zad-tijek')}>
                      {z.status === 'zavrseno' ? t('zad.zavrseno') : t('zad.uTijeku')}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Layout>
  )
}
