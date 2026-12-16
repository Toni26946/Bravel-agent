// Polje „vozilo po GB-u" u zaduženju (Toni: vozilo = GB, nikad registracija). Upiše se ili odabere
// garažni broj; registracija i naziv vozila dolaze sami iz popisa vozila i samo se prikažu.
// GB kojeg nema u popisu ne blokira — tada se registracija upiše ručno.
import { useT } from './i18n'

export const regKljuc = (s) => (s || '').toString().toUpperCase().replace(/[^A-Z0-9ČĆŽŠĐ]/g, '')
const gbKljuc = (s) => { const x = (s || '').toString().trim(); return x.replace(/^0+/, '') || x }

// GB vozila s tom registracijom (stara zaduženja imaju samo registraciju).
export function gbPoRegistraciji(vozila, reg) {
  const k = regKljuc(reg)
  if (!k) return ''
  const v = (vozila || []).find((x) => regKljuc(x.registracija) === k)
  return v ? v.gb : ''
}

export default function GbPolje({ id, naslov, kategorija, vozila, gb, registracija, onPromjena, zakljucano }) {
  const { t } = useT()
  const popis = (vozila || []).filter((v) => v.kategorija === kategorija)
  const prikaz = gb || gbPoRegistraciji(vozila, registracija) || ''
  const v = prikaz ? (vozila || []).find((x) => gbKljuc(x.gb) === gbKljuc(prikaz)) : null
  const nepoznat = !!(gb || '').trim() && vozila !== null && !v
  const prazno = !(prikaz || '').trim() && !(registracija || '').trim()

  const promijeni = (tekst) => {
    const novi = tekst.trim()
    const nadjen = (vozila || []).find((x) => gbKljuc(x.gb) === gbKljuc(novi))
    onPromjena({ gb: novi, registracija: nadjen ? (nadjen.registracija || '') : (novi ? registracija : '') })
  }

  return (
    <div>
      <label htmlFor={id}>{naslov} <span className="zad-ob">*</span></label>
      <input id={id} className={'pretraga-input gb-polje' + (prazno ? ' zad-prazno-ob' : '')} value={prikaz} list={id + '-popis'}
        inputMode="numeric" autoComplete="off" disabled={zakljucano} placeholder={t('zad.gbPh')}
        onChange={(e) => promijeni(e.target.value)} />
      <datalist id={id + '-popis'}>
        {popis.map((x) => <option key={x.gb} value={x.gb}>{[x.registracija, x.vozilo].filter(Boolean).join(' · ')}</option>)}
      </datalist>
      {v && <div className="gb-polje-opis">{[v.registracija, v.vozilo].filter(Boolean).join(' · ') || '—'}</div>}
      {!v && !gb && registracija && <div className="gb-polje-opis">{registracija}</div>}
      {/* GB nije u popisu ili vozilo u popisu nema registraciju → registracija ručno (ništa ne blokira) */}
      {(nepoznat || (v && !v.registracija)) && (
        <>
          {nepoznat && <div className="gb-polje-opis gb-polje-upoz">⚠ {t('zad.gbNema', { gb })}</div>}
          <input className="pretraga-input" style={{ marginTop: 4 }} value={registracija || ''} disabled={zakljucano}
            placeholder={t('zad.regPh')} aria-label={t('zad.registracija')}
            onChange={(e) => onPromjena({ gb, registracija: e.target.value })} />
        </>
      )}
    </div>
  )
}
