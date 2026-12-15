import { useEffect, useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

// Skladište prvo — odluka je SKLADIŠTAREVA (Toni 15.12.2026.): na kartici dijela „za naručiti"
// skladištar vidi ima li dijela na stanju (količina, polica) i jednim klikom ga prebaci u
// „Za izdati na vozilo"; na popisu za narudžbu ostaje samo razlika. Mehaničar ovo ne vidi.

const broj = (x) => (x == null ? '—' : String(Math.round(x * 100) / 100).replace('.', ','))
const cij = (x) => Number(x).toFixed(2).replace('.', ',')   // cijena uvijek na dvije decimale (15,70 €)
const ZELENA = 'var(--zelena, #047857)'
const NARANCASTA = 'var(--narancasta, #b45309)'

export default function SkladistePrvo({ n, onGotovo, naGresku }) {
  const { t } = useT()
  const [info, setInfo] = useState(null)
  const [radi, setRadi] = useState(false)

  useEffect(() => {
    let ziv = true
    setInfo(null)
    api.stanjeDijela({ sifra: n.sifra, kataloski: n.kataloski, naziv: n.naziv, kolicina: n.kolicina, nalog_id: n.nalog_id })
      .then((r) => { if (ziv) setInfo(r) }).catch(() => {})
    return () => { ziv = false }
  }, [n.id, n.kolicina, n.sifra, n.kataloski, n.naziv, n.nalog_id])

  // dio nije u šifrarniku ili Apross ne javlja stanje → nema se što reći; skladištar naručuje kao i dosad
  if (!info || !info.sifra || info.ukupno == null) return null
  const jmj = n.jmj || 'kom'
  const police = (info.police || []).map((p) => `${p.regal || '?'}/${p.polica ?? '?'} (${broj(p.kolicina)})`).join(', ')
  const okvir = { marginTop: 6, padding: '6px 8px', borderRadius: 8, border: '1px solid var(--line, #ddd)', fontSize: 13, lineHeight: 1.4 }

  if (!(info.sa_skladista > 0)) {
    return (
      <div className="tok-skladiste-prvo" style={{ ...okvir, color: NARANCASTA }}>
        {info.ukupno > 0 ? t('Tok.kartRezervirano', { n: broj(info.ukupno) }) : t('Tok.kartNema')}
      </div>
    )
  }
  const izdaj = async () => {
    setRadi(true)
    try { await api.narudzbaSaSkladista(n.id, info.sa_skladista); onGotovo && onGotovo(info.sa_skladista) }
    catch (e) { naGresku && naGresku(e.message) } finally { setRadi(false) }
  }
  return (
    <div className="tok-skladiste-prvo" style={okvir}>
      <div>
        <b style={{ color: ZELENA }}>{t('Tok.naStanju', { n: broj(info.slobodno), jmj })}</b>
        {police ? <span className="meta"> · {t('Tok.polica', { p: police })}</span> : null}
      </div>
      {info.cijena != null ? <div className="meta">{t('Tok.cijena', { c: cij(info.cijena), jmj })}</div> : null}
      <button className="btn mali" style={{ marginTop: 6 }} disabled={radi} onClick={izdaj}>
        {radi ? '…' : info.naruciti > 0 ? t('Tok.btnIzdajNaruci', { a: broj(info.sa_skladista), b: broj(info.naruciti) }) : t('Tok.btnIzdaj', { n: broj(info.sa_skladista) })}
      </button>
    </div>
  )
}
