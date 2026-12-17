import { useT } from './i18n'

// Tok dijelova (Toni 15.12.2026.): čim se u nalog upiše dio, sustav po KATALOŠKOM broju
// provjeri skladište i odmah kaže ima li ga (količina, polica), koliko košta i treba li slika.
// `info` = odgovor /narudzbe/stanje-dijela. Stanje skladišta vide skladištar, poslovođa i voditelj
// (na Nabavi i, od 17.12.2026., na samom nalogu); prije je to bio SAMO skladištar na Nabavi
// (Toni 15.12.2026.); u nalogu (`samoSlika`) prikazuje se jedino treba li slika i — uredu — cijena.
// Mehaničaru server ne šalje ni stanje ni cijenu.

const broj = (x) => (x == null ? '—' : String(Math.round(x * 100) / 100).replace('.', ','))
const cij = (x) => Number(x).toFixed(2).replace('.', ',')   // cijena uvijek na dvije decimale (15,70 €)
const ZELENA = 'var(--zelena, #047857)'
const NARANCASTA = 'var(--narancasta, #b45309)'

export default function ProvjeraDijela({ info, jmj = 'kom', imaSliku = false, kataloski = '', samoSlika = false }) {
  const { t } = useT()
  if (!info) return null
  const rez = (info.rezervirano || []).reduce((s, x) => s + (x.kolicina || 0), 0)
  const police = (info.police || []).map((p) => `${p.regal || '?'}/${p.polica ?? '?'} (${broj(p.kolicina)})`).join(', ')
  const vec = (info.naruceno || []).some((x) => x.ovaj_nalog)
  const imaKat = !!String(kataloski || '').trim()

  let stanje
  if (info.sifra && info.slobodno > 0) {
    stanje = (
      <div>
        <b style={{ color: ZELENA }}>{t('Tok.naStanju', { n: broj(info.slobodno), jmj })}</b>
        {police ? <span className="meta"> · {t('Tok.polica', { p: police })}</span> : null}
        {rez > 0 ? <span className="meta"> · {t('Tok.rezervirano', { n: broj(rez) })}</span> : null}
      </div>
    )
  } else if (info.sifra && info.ukupno > 0) {
    stanje = <div style={{ color: NARANCASTA }}>{t('Tok.sveRezervirano', { n: broj(info.ukupno) })}</div>
  } else if (info.sifra && info.ukupno != null) {
    stanje = <div style={{ color: NARANCASTA }}>{t('Tok.nemaNaStanju')}</div>
  } else if (info.sifra || (imaKat && !info.apross)) {
    stanje = <div className="meta">{t('Tok.skladisteNedostupno')}</div>
  } else if (imaKat) {
    stanje = <div style={{ color: NARANCASTA }}>{t('Tok.nijeUSifrarniku')}</div>
  } else {
    stanje = <div className="meta">{t('Tok.upisiKat')}</div>
  }

  if (samoSlika && info.cijena == null && !info.slika_obavezna && !info.potrosno) return null
  return (
    <div className="tok-provjera" style={{ marginTop: 8, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--line, #ddd)', fontSize: 13, lineHeight: 1.45 }}>
      {samoSlika ? null : stanje}
      {!samoSlika && info.artikl_naziv ? <div className="meta">{t('Tok.artikl', { n: info.artikl_naziv })}{info.sifra ? ` · ${info.sifra}` : ''}</div> : null}
      {!samoSlika && info.sa_skladista > 0 && info.naruciti > 0 ? <div className="meta">{t('Tok.samoRazlika', { n: broj(info.naruciti), jmj })}</div> : null}
      {info.cijena != null ? <div className="meta">{t('Tok.cijena', { c: cij(info.cijena), jmj })}</div> : null}
      {info.slika_obavezna
        ? (imaSliku
          ? <div style={{ color: ZELENA }}>{t('Tok.slikaOk')}</div>
          : <div style={{ color: NARANCASTA, fontWeight: 700 }}>{t(info.slika_razlog === 'skupo' ? 'Tok.slikaSkupo' : 'Tok.slikaNepoznato', { p: info.slika_prag })}</div>)
        : info.potrosno ? <div className="meta">{t('Tok.potrosno')}</div> : null}
      {!samoSlika && vec ? <div className="meta">{t('Tok.vecNaNalogu')}</div> : null}
    </div>
  )
}
