import Layout from '../Layout'
import { useT } from '../i18n'

// 📘 Upute za skladištara — korak po korak, za mobitel (Toni 14.12.2026.; Anamarija zamjenjuje Akshaya).
// Tekstovi su u prijevodi/SkladisteUpute.js (HR + EN). Prva sekcija je otvorena, ostale se otvaraju klikom.
const SEKCIJE = [
  ['ritam', 4], ['primka', 7], ['vozilo', 4], ['nabava', 5], ['neizdano', 3], ['stanje', 2], ['pomoc', 2],
]

export default function SkladisteUpute() {
  const { t } = useT()
  return (
    <Layout naslov={t('SklUpute.naslov')}>
      <p className="meta" style={{ marginTop: 0 }}>{t('SklUpute.uvod')}</p>
      {SEKCIJE.map(([id, n], i) => (
        <details key={id} open={i === 0} className="karta" style={{ padding: '10px 12px', marginBottom: 8 }}>
          <summary style={{ fontWeight: 700, fontSize: 16, cursor: 'pointer' }}>{t(`SklUpute.${id}.n`)}</summary>
          <ol style={{ margin: '8px 0 0', paddingLeft: 20, lineHeight: 1.5 }}>
            {Array.from({ length: n }, (_, k) => <li key={k} style={{ marginBottom: 6 }}>{t(`SklUpute.${id}.${k + 1}`)}</li>)}
          </ol>
        </details>
      ))}
    </Layout>
  )
}
