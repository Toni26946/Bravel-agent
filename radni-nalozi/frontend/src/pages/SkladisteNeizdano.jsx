import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { useAuth } from '../auth'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'
import { MobFilteri, useMobitel } from '../mobilno'

// 📦⏳ „Ušlo, nije izašlo" (Toni 09.12.2026.): dijelovi zaprimljeni primkom koji još nisu
// izdani na radni nalog — koliko dana stoje, dobavljač, primka, iznos. Skladištar i voditelji.
// Kad je primka u Aprossu, „nije izdano" = stanje u Aprossu (vidi backend app/neizdano.py).

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
const FILTRI = [0, 7, 30]
// Redoslijed popisa (Veljko 13.12.2026., #756): po danima, iznosu/cijeni, artiklu ili dobavljaču
const usp = (a, b) => String(a || '').localeCompare(String(b || ''), 'hr', { sensitivity: 'base' })
const RASPORED = {
  dani_sil: (a, b) => b.dani - a.dani,
  dani_ras: (a, b) => a.dani - b.dani,
  iznos_sil: (a, b) => (b.iznos ?? -Infinity) - (a.iznos ?? -Infinity),
  iznos_ras: (a, b) => (a.iznos ?? Infinity) - (b.iznos ?? Infinity),
  cijena_sil: (a, b) => (b.cijena ?? -Infinity) - (a.cijena ?? -Infinity),
  cijena_ras: (a, b) => (a.cijena ?? Infinity) - (b.cijena ?? Infinity),
  artikl: (a, b) => usp(a.artikl, b.artikl),
  dobavljac: (a, b) => usp(a.dobavljac, b.dobavljac) || b.dani - a.dani,
  datum_nov: (a, b) => usp(b.datum, a.datum),
}
// Jedinična cijena = iznos ÷ količina koja nije izdana (kad je iznos poznat)
const sCijenom = (r) => ({ ...r, cijena: r.iznos != null && r.neizdano ? r.iznos / r.neizdano : null })

export default function SkladisteNeizdano() {
  const { t } = useT()
  const mob = useMobitel()
  const [dani, setDani] = useState(7)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  const [redoslijed, setRedoslijed] = useState('dani_sil')
  const [dob, setDob] = useState('')
  // Filtar po tome tko je upisao primku (Toni 14.12.2026.). null = nije dirano → zadano: osobi čije se
  // primke vode zasebno otvaraju se NJENE stavke (Toni 18.12.2026.), svima ostalima sve osobe.
  const [osobaRucno, setOsoba] = useState(null)
  const { korisnik } = useAuth()
  const [bezRucno, setBezIzuzetih] = useState(null)   // bez primki osoba čije se primke ne uzimaju u obzir (Toni 17.12.2026.)
  // (zadano uključeno; osobi čije su to primke zadano ISKLJUČENO — ona radi baš s tim stavkama)
  // Osnovno sredstvo (Toni 18.12.2026.): gumb → OBAVEZAN izbor GB-a → stavka prelazi na popis
  // „Za osnovno sredstvo" na vrhu, grupiran po GB-u. Popis je UVIJEK vidljiv (neovisno o filtrima —
  // označena stavka s izuzete primke prije je nestala bez traga). Ništa se samo ne šalje u Apross.
  const [prikaziOs, setPrikaziOs] = useState(true)
  const [zadnjiOs, setZadnjiOs] = useState(null)   // zadnja upravo označena stavka (za „Poništi")
  const [osObr, setOsObr] = useState(null)         // { kljuc, gb, greska } — otvoren upis GB-a
  // Razduži izravno s popisa (Toni 17.12.2026.): GB + količina + tip. Na otvoren nalog tog GB-a;
  // bez otvorenog naloga (i za primke koje se vode zasebno) → izdatnica bez naloga, čeka slanje.
  const [razd, setRazd] = useState(null)             // { kljuc, gb, kol, tip } — otvoren obrazac
  const [razduzeno, setRazduzeno] = useState(null)   // { artikl, gb, bez } — zadnje razduženje
  const [osGb, setOsGb] = useState('')               // zadani GB za osnovno sredstvo (radiona)
  // Skupno razduživanje primki koje se vode zasebno (Toni 18.12.2026.): kućice → isti GB uz više
  // stavki → „Potvrdi sve" (sažetak: broj, iznos, po GB-u) → izdatnice bez naloga; „Poništi sve".
  // Program uz svaku stavku ponudi GB (💡 jak / ❓ slab + razlog); osoba ispravi ili makne (✕).
  // Test na suho 18.12.2026.: slabi prijedlozi točni u < 1 % — zato su jasno označeni.
  // KOMADNO (Toni 18.12.2026.): stavka s više komada ima LINIJE — GB + količina; program količinu
  // bez GB-a podijeli na više vozila, osoba mijenja GB/količinu po liniji ili sve stavi na jedan GB.
  const [ozn, setOzn] = useState(() => new Set())    // označene stavke (ključevi)
  const [skGb, setSkGb] = useState('')
  const [skGreska, setSkGreska] = useState('')
  const [skSazetak, setSkSazetak] = useState(false)  // otvoren sažetak prije razduženja
  const [skRez, setSkRez] = useState(null)           // { n, iznos, vozila, izdatnice, nije, ponisteno }
  const [skRadi, setSkRadi] = useState(false)
  const [skV, setSkV] = useState(0)                  // nakon odbijenog upisa polja se vrate na spremljeno
  useEffect(() => {
    api.neizdano(0).then(setData).catch((e) => setGreska(e.message))
    api.izdatniceBezNaloga().then((d) => setOsGb(d?.os_gb || '')).catch(() => {})
  }, [])

  const kljuc = (r) => `${r.primka_id}-${r.idx}`
  const razduzi = async (r) => {
    const tip = razd?.tip === 'osnovno' ? 'osnovno' : 'dijelovi'
    const gb = (razd?.gb || '').trim() || (tip === 'osnovno' ? osGb : '')
    const kol = parseFloat(String(razd?.kol || '').replace(',', '.'))
    if (!gb || !kol) { setGreska(t('Neizdano.unesiGbKol')); return }
    setGreska('')
    try {
      const p = await api.dodajRazduzenje(r.primka_id, r.idx, { gb, kolicina: kol, tip })
      const zadnje = (p?.stavke?.[r.idx]?.razduzenja || []).slice(-1)[0]
      setRazduzeno({ artikl: r.artikl, gb: zadnje?.gb || gb, bez: !!zadnje?.bez_naloga })
      setRazd(null)
      setData(await api.neizdano(0, skupno))
    } catch (e) { setGreska(e.message) }
  }
  const postaviOs = async (r, os, gb = null) => {
    setGreska('')
    let p
    try {
      p = await api.urediStavku(r.primka_id, r.idx, os ? { os: true, os_gb: gb } : { os: false })
    } catch (e) {
      if (osObr) setOsObr((o) => (o ? { ...o, greska: e.message } : o))   // npr. nepoznat GB — obrazac ostaje otvoren
      else setGreska(e.message)
      return
    }
    const gbN = os ? (p?.stavke?.[r.idx]?.os_gb || gb) : null
    setOsObr(null)
    setData((d) => {
      const bez = (l) => (l || []).filter((x) => kljuc(x) !== kljuc(r))
      return os ? { ...d, redovi: bez(d.redovi), os_redovi: [...bez(d.os_redovi), { ...r, os: true, os_gb: gbN }] }
        : { ...d, os_redovi: bez(d.os_redovi), redovi: [...bez(d.redovi), { ...r, os: false, os_gb: null }] }
    })
    setZadnjiOs(os ? { ...r, os_gb: gbN } : null)
    if (os) setPrikaziOs(true)
    setRazduzeno(null)
  }
  const spremiOs = (r) => {
    const gb = (osObr?.gb || '').trim()
    if (!gb) { setOsObr((o) => ({ ...o, greska: t('Neizdano.osUnesiGb') })); return }
    postaviOs(r, true, gb)
  }
  // Upis GB-a za osnovno sredstvo (isti obrazac u popisu i u „Za osnovno sredstvo").
  const osForma = (r) => (
    <div className="nz-razd nz-osgb">
      <span style={{ fontWeight: 600 }}>🏷 {t('Neizdano.osZaGb')}</span>
      <input value={osObr.gb} placeholder="GB" maxLength={20} autoFocus style={{ width: 80 }} aria-label="GB"
        onChange={(e) => setOsObr((o) => ({ ...o, gb: e.target.value.toUpperCase(), greska: '' }))}
        onKeyDown={(e) => { if (e.key === 'Enter') spremiOs(r) }} />
      <button className="btn mali" onClick={() => spremiOs(r)}>{t('Neizdano.osSpremi')}</button>
      <button className="btn sekund mali" onClick={() => setOsObr(null)} title={t('Neizdano.odustani')} aria-label={t('Neizdano.odustani')}>✕</button>
      {osObr.greska && <span className="nz-osgb-greska" style={{ flexBasis: '100%', color: '#b91c1c', fontWeight: 600 }}>{osObr.greska}</span>}
    </div>
  )
  // Radnje uz stavku (isto na računalu i mobitelu): Razduži + Osnovno sredstvo.
  const mali = { padding: '2px 10px', minHeight: 0, fontSize: 12, whiteSpace: 'nowrap' }
  const radnje = (r, mobitel) => {
    const otvoren = razd?.kljuc === kljuc(r)
    const osOtv = osObr?.kljuc === kljuc(r)
    const stil = mobitel ? undefined : mali
    return (
      <div style={{ marginTop: mobitel ? 6 : 4, display: 'flex', gap: mobitel ? 8 : 6, alignItems: 'center', flexWrap: 'wrap' }}>
        {!otvoren && !osOtv && (
          <button className="btn mali" style={stil}
            onClick={() => { setGreska(''); setOsObr(null); setRazd({ kljuc: kljuc(r), gb: (r.za_gb || [])[0] || '', kol: String(r.neizdano ?? ''), tip: 'dijelovi' }) }}>
            📤 {t('Neizdano.razduzi')}
          </button>
        )}
        {!otvoren && !osOtv && (
          <button className="btn sekund mali" style={stil} title={t('Neizdano.osTitle')}
            onClick={() => { setGreska(''); setRazd(null); setOsObr({ kljuc: kljuc(r), gb: (r.za_gb || [])[0] || '', greska: '' }) }}>
            🏷 {t('Neizdano.osGumb')}
          </button>
        )}
        {osOtv && osForma(r)}
        {otvoren && (
          <div className="nz-razd">
            <input value={razd.gb} placeholder={(razd.tip === 'osnovno' && osGb) || 'GB'} maxLength={20} autoFocus style={{ width: 70 }}
              onChange={(e) => setRazd((p) => ({ ...p, gb: e.target.value.toUpperCase() }))} />
            <input value={razd.kol} type="text" inputMode="decimal" style={{ width: 60 }} aria-label={t('Neizdano.kolicina')}
              onChange={(e) => setRazd((p) => ({ ...p, kol: e.target.value.replace(/[^0-9.,]/g, '') }))}
              onKeyDown={(e) => { if (e.key === 'Enter') razduzi(r) }} />
            <select className={razd.tip === 'osnovno' ? 'sdr-tip os' : 'sdr-tip'} value={razd.tip}
              onChange={(e) => setRazd((p) => ({ ...p, tip: e.target.value }))}>
              <option value="dijelovi">{t('Neizdano.tipDijelovi')}</option>
              <option value="osnovno">{t('Neizdano.tipOsnovno')}</option>
            </select>
            <button className="btn mali" onClick={() => razduzi(r)}>{t('Neizdano.razduzi')}</button>
            <button className="btn sekund mali" onClick={() => setRazd(null)} title={t('Neizdano.odustani')}>✕</button>
          </div>
        )}
      </div>
    )
  }
  const sviRedovi = data?.redovi || []
  const izuzeti = [...new Set(sviRedovi.filter((r) => r.izuzeta).map((r) => r.upisao).filter(Boolean))]
  const mojeZasebne = !!korisnik?.ime && izuzeti.includes(korisnik.ime)
  const bezIzuzetih = bezRucno ?? !mojeZasebne
  const osoba = osobaRucno ?? (mojeZasebne ? korisnik.ime : '')
  // Osnovna sredstva: SVA, bez ijednog filtra (ni „bez primki", ni dani, ni dobavljač).
  const osRedovi = (data?.os_redovi || []).map(sCijenom).sort(RASPORED.datum_nov)
  // Grupe po GB-u; stavke kojima GB još nije upisan su prve (traže „Dodaj GB").
  const osGrupe = Object.entries(osRedovi.reduce((m, r) => { const g = r.os_gb || ''; (m[g] = m[g] || []).push(r); return m }, {}))
    .sort((a, b) => (a[0] === '' ? -1 : b[0] === '' ? 1 : a[0].localeCompare(b[0], 'hr', { numeric: true })))
  const svi = bezIzuzetih ? sviRedovi.filter((r) => !r.izuzeta) : sviRedovi
  const qn = norm(q.trim())
  const vidljivi = svi
    .filter((r) => !dani || r.dani > dani)
    .filter((r) => !dob || (r.dobavljac || '') === dob)
    .filter((r) => !osoba || (r.upisao || '') === osoba)
    .filter((r) => !qn || norm([r.artikl, r.sifra, r.dobavljac, r.broj_otpremnice, r.apross_primka, r.upisao, ...(r.za_gb || [])].join(' ')).includes(qn))
    .map(sCijenom)
    .sort(RASPORED[redoslijed] || RASPORED.dani_sil)
  // Dobavljači za padajući izbornik: broj stavki unutar odabranog razdoblja (dani)
  const dobavljaci = Object.entries(svi.filter((r) => !dani || r.dani > dani)
    .reduce((m, r) => { const k = r.dobavljac || ''; m[k] = (m[k] || 0) + 1; return m }, {}))
    .sort((a, b) => usp(a[0], b[0]))
  const osobe = Object.entries(svi.filter((r) => !dani || r.dani > dani)
    .reduce((m, r) => { const k = r.upisao || ''; m[k] = (m[k] || 0) + 1; return m }, {}))
    .sort((a, b) => usp(a[0], b[0]))
  // Osnovna sredstva se ne broje u zbroj (nisu u popisu).
  const brojStavki = vidljivi.length
  const iznos = vidljivi.reduce((s, r) => s + (r.iznos || 0), 0)
  const brojZa = (g) => svi.filter((r) => !g || r.dani > g).length

  // --- skupno razduživanje (samo stavke s primki koje se vode zasebno, kad su prikazane) ---
  const skupno = izuzeti.length > 0 && !bezIzuzetih
  const zasebne = skupno ? vidljivi.filter((r) => r.izuzeta) : []
  const oznRedovi = zasebne.filter((r) => ozn.has(kljuc(r)))
  // Linije uz stavku: što je osoba upisala (GB + količina), pa programovi prijedlozi za ostatak;
  // količina bez ijednog GB-a je prazna linija (osoba upiše GB).
  const zaokr = (n) => Math.round(n * 10000) / 10000
  const linije = (r) => {
    const up = (r.raspored || []).map((x) => ({ gb: String(x.gb), kol: x.kolicina, p: null }))
    const pr = (r.prijedlozi || []).map((x) => ({ gb: String(x.gb), kol: x.kolicina, p: x }))
    const ost = zaokr((r.neizdano || 0) - [...up, ...pr].reduce((z, l) => z + l.kol, 0))
    return [...up, ...pr, ...(ost > 0 ? [{ gb: '', kol: ost, p: null, prazna: true }] : [])]
  }
  const upisane = (L) => L.filter((l) => !l.p && !l.prazna)
  // Sve linije s GB-om (jedna linija = jedna izdatnica pri razduženju).
  const sveLinije = zasebne.flatMap((r) => linije(r).filter((l) => l.gb)
    .map((l) => ({ ...l, r, iznos: r.cijena != null ? l.kol * r.cijena : 0 })))
  const redoviOd = (L) => [...new Set(L.map((l) => l.r))]
  const sGb = redoviOd(sveLinije)
  const jaki = sveLinije.filter((l) => l.p?.jak)
  const slabi = sveLinije.filter((l) => l.p && !l.p.jak)
  const bezSlabih = sveLinije.filter((l) => !l.p || l.p.jak)
  const zbroj = (l) => l.reduce((z, r) => z + (r.iznos || 0), 0)
  const poGb = Object.entries(sveLinije.reduce((m, l) => {
    const g = l.gb; m[g] = m[g] || { n: 0, iznos: 0, slabih: 0 }; m[g].n += 1; m[g].iznos += l.iznos || 0
    if (l.p && !l.p.jak) m[g].slabih += 1
    return m
  }, {})).sort((a, b) => a[0].localeCompare(b[0], 'hr', { numeric: true }))
  const samo = (l) => l.map((r) => ({ primka_id: r.primka_id, idx: r.idx }))
  const prebaci = (r) => setOzn((st) => { const n = new Set(st); if (n.has(kljuc(r))) n.delete(kljuc(r)); else n.add(kljuc(r)); return n })
  const osvjezi = async () => setData(await api.neizdano(0, skupno))
  const upisiGb = async (lista, gb, dodatno = {}) => {
    setSkGreska('')
    setSkRadi(true)
    try {
      // Prazan GB = osoba je maknula i upis i prijedlog (uz te stavke se više ne nudi).
      await api.gbSkupno({ gb, stavke: samo(lista), ...(gb ? {} : { bez_prijedloga: true }), ...dodatno })
      await osvjezi()
      return true
    } catch (e) { setSkGreska(e.message); setSkV((v) => v + 1); return false } finally { setSkRadi(false) }
  }
  // Količina po GB-u uz jednu stavku: sprema se samo ono što je osoba upisala (ne prijedlozi).
  const spremiRaspored = async (r, upisano, dodatno = {}) => {
    setSkGreska('')
    setSkRadi(true)
    try {
      await api.rasporedStavke({ primka_id: r.primka_id, idx: r.idx, raspored: upisano.map((l) => ({ gb: l.gb, kolicina: l.kol })), ...dodatno })
      await osvjezi()
      return true
    } catch (e) { setSkGreska(e.message); setSkV((v) => v + 1); return false } finally { setSkRadi(false) }
  }
  // ✕ uz liniju. Jedina linija: makni GB i prijedlog (stavka ostaje prazna). Više linija:
  // prijedlog = „nije to vozilo" (program ponudi iduće), upis = makni samo tu liniju.
  const makniLiniju = (r, i) => {
    const L = linije(r)
    const l = L[i]
    if (L.filter((x) => !x.prazna).length <= 1) return upisiGb([r], '')
    if (l.p) return spremiRaspored(r, upisane(L), { bez_gb: [l.gb] })
    return spremiRaspored(r, upisane(L).filter((x) => x !== l))
  }
  // Promjena GB-a ili količine na liniji → ta linija postaje upis; ostale linije ostaju kakve jesu.
  const promijeniLiniju = (r, i, gbNovi, kolNova) => {
    const L = linije(r)
    const l = L[i]
    const gb = String(gbNovi || '').trim().toUpperCase()
    const ostale = upisane(L).filter((x) => x !== l)
    const najvise = zaokr((r.neizdano || 0) - ostale.reduce((z, x) => z + x.kol, 0))
    const kol = Math.min(kolNova, najvise)
    if (!gb || !(kol > 0)) return l.gb ? makniLiniju(r, i) : null
    const odbijen = l.p && gb !== l.gb.toUpperCase() ? { bez_gb: [l.gb] } : {}
    return spremiRaspored(r, [...ostale, { gb, kol }], odbijen)
  }
  const upisiOznacenima = async () => {
    const gb = skGb.trim()
    if (!oznRedovi.length) { setSkGreska(t('Neizdano.skOznaci')); return }
    if (!gb) { setSkGreska(t('Neizdano.osUnesiGb')); return }
    if (await upisiGb(oznRedovi, gb)) { setOzn(new Set()); setSkGb('') }
  }
  const potvrdiSve = async (lista = sveLinije) => {
    setSkGreska('')
    setSkRadi(true)
    try {
      // Jedna linija (GB + količina) = jedna izdatnica bez naloga.
      const rez = await api.razduziSkupno({ stavke: lista.map((l) => ({ primka_id: l.r.primka_id, idx: l.r.idx, gb: l.gb, kolicina: l.kol })) })
      const ok = rez?.razduzeno || []
      setSkRez({ n: new Set(ok.map((x) => `${x.primka_id}-${x.idx}`)).size, iznos: ok.reduce((z, x) => z + (x.iznos || 0), 0), vozila: new Set(ok.map((x) => x.gb)).size,
        izdatnice: ok.map((x) => x.izdatnica_id), nije: (rez?.greske || []).length })
      setSkSazetak(false)
      setRazduzeno(null)
      await osvjezi()
    } catch (e) { setSkGreska(e.message); setSkSazetak(false) } finally { setSkRadi(false) }
  }
  const ponistiSkupno = async () => {
    setSkGreska('')
    setSkRadi(true)
    try {
      const rez = await api.ponistiSkupno({ izdatnice: skRez.izdatnice })
      setSkRez({ ponisteno: rez?.ponisteno || 0 })
      await osvjezi()
    } catch (e) { setSkGreska(e.message) } finally { setSkRadi(false) }
  }
  // Zašto program predlaže baš taj GB (jedan redak uz polje).
  const kratkiDatum = (d) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.` : '')
  const razlog = (p) => t(`Neizdano.prRazlog_${p.vrsta}`, {
    gb: p.gb, datum: kratkiDatum(p.datum), nalog: p.nalog || '', posao: (p.posao || '').toLowerCase() })
  // Prijedlozi se računaju samo kad su zasebne stavke prikazane (ostalima ne trebaju).
  useEffect(() => {
    if (skupno && data && data.prijedlozi === false) api.neizdano(0, true).then(setData).catch(() => {})
  }, [skupno, data])
  // GB uz stavku — jedna ili više linija: upisano ili prijedlog (💡 jak / ❓ slab, sivo), uz stavku s
  // više komada i količina. Ispravak se sprema na Enter ili izlaskom iz polja; Enter na prijedlogu
  // ga potvrđuje; ✕ miče liniju. „Sve na GB …" stavlja cijelu količinu na GB prve linije.
  const kolTekst = (n) => String(n).replace('.', ',')
  const gbPolje = (r) => {
    const L = linije(r)
    const vise = (r.neizdano || 0) > 1
    const prviGb = L.find((l) => l.gb)?.gb
    return (
      <span className="nz-sk-linije">
        {L.map((l, i) => {
          const p = l.p
          const k = `${kljuc(r)}|${i}|${l.gb}|${l.kol}|${p ? 'p' : 'u'}|${skV}`
          return (
            <span className="nz-sk-polje" key={k}>
              {p && <span className="nz-sk-znak" title={t(p.jak ? 'Neizdano.prJak' : 'Neizdano.prSlab')} aria-label={t(p.jak ? 'Neizdano.prJak' : 'Neizdano.prSlab')}>{p.jak ? '💡' : '❓'}</span>}
              <input className={'nz-sk-gb' + (p ? ' nz-sk-prijedlog' + (p.jak ? ' jak' : '') : '')} defaultValue={l.gb}
                placeholder="GB" maxLength={20} aria-label={t('Neizdano.skGbStavke')} disabled={skRadi}
                onKeyDown={(e) => {
                  if (e.key !== 'Enter') return
                  const v = e.target.value.trim().toUpperCase()
                  if (p && v && v === l.gb.toUpperCase()) promijeniLiniju(r, i, v, l.kol)   // potvrda prijedloga
                  else e.target.blur()
                }}
                onBlur={(e) => { const v = e.target.value.trim().toUpperCase(); if (v !== l.gb.toUpperCase()) promijeniLiniju(r, i, v, l.kol) }} />
              {vise && <span className="nz-sk-puta">×</span>}
              {vise && (l.gb ? (
                <input className="nz-sk-kol" defaultValue={kolTekst(l.kol)} type="text" inputMode="decimal" maxLength={8}
                  aria-label={t('Neizdano.kmKolicina')} title={t('Neizdano.kmKolicina')} disabled={skRadi}
                  onKeyDown={(e) => { if (e.key === 'Enter') e.target.blur() }}
                  onBlur={(e) => {
                    const n = parseFloat(e.target.value.replace(',', '.'))
                    if (Number.isNaN(n)) { setSkV((v) => v + 1); return }
                    if (n !== l.kol) promijeniLiniju(r, i, l.gb, n)
                  }} />
              ) : <span className="nz-sk-kol-tekst">{kolTekst(l.kol)}</span>)}
              {l.gb && (
                <button type="button" className="nz-sk-makni" disabled={skRadi} onClick={() => makniLiniju(r, i)}
                  title={t('Neizdano.prMakni')} aria-label={t('Neizdano.prMakni')}>✕</button>
              )}
              {p && <span className="nz-sk-razlog">{razlog(p)}</span>}
            </span>
          )
        })}
        {vise && L.length > 1 && prviGb && (
          <button type="button" className="nz-sk-svi" disabled={skRadi} title={t('Neizdano.kmSviNaTitle')}
            onClick={() => upisiGb([r], prviGb)}>⇉ {t('Neizdano.kmSviNa', { gb: prviGb })}</button>
        )}
      </span>
    )
  }
  const kucica = (r) => (
    <input type="checkbox" className="nz-sk-kucica" checked={ozn.has(kljuc(r))} onChange={() => prebaci(r)} aria-label={t('Neizdano.skOznaciRed')} />
  )

  return (
    <Layout naslov={t('Neizdano.naslov')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('Neizdano.opis')}</p>
      {data && !data.apross && <p className="meta" style={{ color: '#b45309' }}>{t('Neizdano.bezAprossa')}</p>}
      <MobFilteri aktivno={dani !== 7 || !!dob || !!osoba || redoslijed !== 'dani_sil' || (izuzeti.length > 0 && !bezIzuzetih)}
        sazetak={[dani ? t('Neizdano.starije', { d: dani, n: brojZa(dani) }) : t('Neizdano.sve', { n: brojZa(0) }), dob, osoba].filter(Boolean).join(' · ')}>
      <div className="btn-red" style={{ flexWrap: 'wrap', marginBottom: 8 }}>
        {FILTRI.map((g) => (
          <button key={g} className={'btn mali' + (dani === g ? '' : ' sekund')} onClick={() => setDani(g)}>
            {g ? t('Neizdano.starije', { d: g, n: brojZa(g) }) : t('Neizdano.sve', { n: brojZa(0) })}
          </button>
        ))}
      </div>
      <div className="btn-red" style={{ flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.poredaj')}
          <select value={redoslijed} onChange={(e) => setRedoslijed(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            {Object.keys(RASPORED).map((k) => <option key={k} value={k}>{t('Neizdano.r_' + k)}</option>)}
          </select>
        </label>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.dobavljac')}:
          <select value={dob} onChange={(e) => setDob(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            <option value="">{t('Neizdano.sviDobavljaci')}</option>
            {dob && !dobavljaci.some(([d]) => d === dob) && <option value={dob}>{dob} (0)</option>}
            {dobavljaci.filter(([d]) => d).map(([d, n]) => <option key={d} value={d}>{d} ({n})</option>)}
          </select>
        </label>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.upisao')}:
          <select value={osoba} onChange={(e) => setOsoba(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            <option value="">{t('Neizdano.sveOsobe')}</option>
            {osoba && !osobe.some(([o]) => o === osoba) && <option value={osoba}>{osoba} (0)</option>}
            {osobe.filter(([o]) => o).map(([o, n]) => <option key={o} value={o}>{o} ({n})</option>)}
          </select>
        </label>
        {izuzeti.length > 0 && (
          <label className="pos-toggle meta" style={{ flex: '1 1 220px' }}>
            <input type="checkbox" checked={bezIzuzetih} onChange={(e) => setBezIzuzetih(e.target.checked)} />
            {t('Neizdano.bezPrimki', { tko: izuzeti.join(', ') })}
          </label>
        )}
      </div>
      </MobFilteri>
      {zadnjiOs && (
        <div className="karta nz-os-poruka" role="status" style={{ padding: '8px 12px', margin: '0 0 8px', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', background: '#fff7e6', border: '1px solid #f5c26b' }}>
          <span style={{ flex: '1 1 220px', minWidth: 0 }}>🏷 {t('Neizdano.osOznaceno', { artikl: zadnjiOs.artikl || '', gb: zadnjiOs.os_gb || '—' })}</span>
          <button className="btn sekund mali" onClick={() => postaviOs(zadnjiOs, false)}>↩ {t('Neizdano.osPonisti')}</button>
          <button className="btn sekund mali" onClick={() => setZadnjiOs(null)} title={t('Neizdano.osZatvori')} aria-label={t('Neizdano.osZatvori')}>✕</button>
        </div>
      )}
      {osRedovi.length > 0 && (
        <div className="karta nz-os" style={{ padding: '8px 12px', margin: '0 0 8px', background: '#f1f3f7' }}>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <b style={{ flex: '1 1 200px', minWidth: 0 }}>🏷 {t('Neizdano.osNaslov', { n: osRedovi.length })}</b>
            <button className="btn sekund mali" onClick={() => setPrikaziOs((v) => !v)}>
              {prikaziOs ? t('Neizdano.osSakrij') : t('Neizdano.osPrikazi')}
            </button>
          </div>
          {prikaziOs && (
            <>
              <p className="meta" style={{ margin: '6px 0 4px' }}>{t('Neizdano.osOpis')}</p>
              {osGrupe.map(([gb, lista]) => (
                <div key={gb || '-'} className="nz-os-grupa" style={{ borderTop: '1px solid #d9dee8', padding: '8px 0 2px' }}>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
                    <b style={{ fontSize: 16, color: gb ? undefined : '#b45309' }}>{gb ? `GB ${gb}` : `⚠ ${t('Neizdano.osBezGb')}`}</b>
                    <span className="meta">({lista.length}) · {eur(lista.reduce((z, r) => z + (r.iznos || 0), 0))}</span>
                  </div>
                  {lista.map((r) => (
                    <div key={kljuc(r)} className="nz-os-red" style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', padding: '6px 0 6px 10px' }}>
                      <div style={{ flex: '1 1 240px', minWidth: 0 }}>
                        <div style={{ fontWeight: 600 }}>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</div>
                        <div className="meta">
                          {broj(r.neizdano)} {r.jedinica}{r.iznos != null ? <> · <b style={{ color: 'var(--tekst)' }}>{eur(r.iznos)}</b></> : ''}
                          {' · '}{r.dobavljac || '—'}
                        </div>
                        <div className="meta">
                          <Link to={`/skladiste/primke?primka=${r.primka_id}`} style={{ color: 'var(--plava)', fontWeight: 600 }}>📥 {r.broj_otpremnice || `#${r.primka_id}`}</Link>
                          {' · '}{hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}
                          {r.upisao ? ` · ${t('Neizdano.upisao')}: ${r.upisao}` : ''}
                        </div>
                      </div>
                      {osObr?.kljuc === kljuc(r) ? osForma(r) : (
                        <>
                          <button className={r.os_gb ? 'btn sekund mali' : 'btn mali'}
                            onClick={() => { setGreska(''); setRazd(null); setOsObr({ kljuc: kljuc(r), gb: r.os_gb || '', greska: '' }) }}>
                            {r.os_gb ? t('Neizdano.osPromijeniGb') : `➕ ${t('Neizdano.osDodajGb')}`}
                          </button>
                          <button className="btn sekund mali" onClick={() => postaviOs(r, false)}>↩ {t('Neizdano.osPonisti')}</button>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              ))}
            </>
          )}
        </div>
      )}
      {razduzeno && (
        <div className="karta" style={{ padding: '8px 12px', margin: '0 0 8px', display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', background: '#f4f8ff' }}>
          <span style={{ flex: '1 1 200px', minWidth: 0 }}>
            📤 {t(razduzeno.bez ? 'Neizdano.razduzenoBez' : 'Neizdano.razduzenoNalog', { artikl: razduzeno.artikl || '', gb: razduzeno.gb })}
          </span>
          {razduzeno.bez && <Link className="btn sekund mali" to="/skladiste/izdatnice?bez=1">{t('Neizdano.otvoriIzdatnice')}</Link>}
        </div>
      )}
      {skRez && (
        <div className="karta nz-sk-poruka" role="status" style={{ padding: '8px 12px', margin: '0 0 8px', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', background: '#eefaf0', border: '1px solid #9ad5a6' }}>
          <span style={{ flex: '1 1 220px', minWidth: 0 }}>
            {skRez.ponisteno != null ? `↩ ${t('Neizdano.skPonisteno', { n: skRez.ponisteno })}`
              : `✅ ${t('Neizdano.skGotovo', { n: skRez.n, v: skRez.vozila, iznos: eur(skRez.iznos) })}`}
            {skRez.nije > 0 && <b style={{ color: '#b45309' }}> {t('Neizdano.skNije', { n: skRez.nije })}</b>}
          </span>
          {skRez.ponisteno == null && skRez.n > 0 && <button className="btn sekund mali" disabled={skRadi} onClick={ponistiSkupno}>↩ {t('Neizdano.skPonisti')}</button>}
          {skRez.ponisteno == null && skRez.n > 0 && <Link className="btn sekund mali" to="/skladiste/izdatnice?bez=1">{t('Neizdano.otvoriIzdatnice')}</Link>}
          <button className="btn sekund mali" onClick={() => setSkRez(null)} title={t('Neizdano.osZatvori')} aria-label={t('Neizdano.osZatvori')}>✕</button>
        </div>
      )}
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Neizdano.trazi')} style={{ marginBottom: 6 }} />
      {skupno && zasebne.length > 0 && (
        <div className="karta nz-skupno">
          <div className="nz-sk-red">
            <b>☑ {t('Neizdano.skOznaceno', { n: oznRedovi.length, iznos: eur(zbroj(oznRedovi)) })}</b>
            <input value={skGb} placeholder="GB" maxLength={20} aria-label="GB" className="nz-sk-gb"
              onChange={(e) => { setSkGb(e.target.value.toUpperCase()); setSkGreska('') }}
              onKeyDown={(e) => { if (e.key === 'Enter') upisiOznacenima() }} />
            <button className="btn mali" disabled={skRadi} onClick={upisiOznacenima}>{t(mob ? 'Neizdano.skUpisiGbKratko' : 'Neizdano.skUpisiGb')}</button>
          </div>
          <div className="nz-sk-red">
            <span style={{ flex: '1 1 110px', minWidth: 0 }}>{t(mob ? 'Neizdano.skSGbKratko' : 'Neizdano.skSGb', { n: sGb.length, m: zasebne.length, iznos: eur(zbroj(sveLinije)) })}</span>
            <button className="btn sekund mali" onClick={() => setOzn(oznRedovi.length === zasebne.length ? new Set() : new Set(zasebne.map(kljuc)))}>
              {oznRedovi.length === zasebne.length ? t(mob ? 'Neizdano.skOdznaciKratko' : 'Neizdano.skOdznaci') : t(mob ? 'Neizdano.skOznaciSveKratko' : 'Neizdano.skOznaciSve', { n: zasebne.length })}
            </button>
            <button className="btn mali nz-sk-potvrdi" disabled={skRadi || sGb.length === 0} onClick={() => { setSkGreska(''); setSkSazetak(true) }}>
              ✅ {t('Neizdano.skPotvrdi', { n: sGb.length })}
            </button>
          </div>
          {(jaki.length > 0 || slabi.length > 0) && (
            <div className="nz-sk-red nz-sk-prijedlozi">
              <span style={{ flex: '1 1 110px', minWidth: 0 }}>{t(mob ? 'Neizdano.prBrojKratko' : 'Neizdano.prBroj', { j: jaki.length, s: slabi.length })}</span>
              {slabi.length > 0 && (
                <button className="btn sekund mali nz-sk-makni-slabe" disabled={skRadi} onClick={() => upisiGb(redoviOd(slabi), '', { zadrzi_upis: true })}>
                  ✕ {t(mob ? 'Neizdano.prMakniSlabeKratko' : 'Neizdano.prMakniSlabe', { n: slabi.length })}
                </button>
              )}
            </div>
          )}
          {skGreska && <div className="nz-sk-greska" style={{ color: '#b91c1c', fontWeight: 600 }}>{skGreska}</div>}
        </div>
      )}
      {data === null ? (greska ? null : <Spinner />) : vidljivi.length === 0 ? <p className="meta">{t('Neizdano.nema')}</p> : (
        <>
          <p style={{ margin: '4px 0 6px' }}>{t('Neizdano.ukupno', { n: brojStavki })} <b>{eur(iznos)}</b></p>
          {mob ? (
            // Mobitel: kartica po stavci umjesto široke tablice (bez vodoravnog pomicanja)
            <div className="nz-kartice">
              {vidljivi.map((r) => (
                <div key={`${r.primka_id}-${r.idx}`} className="karta" style={{ padding: '10px 12px', marginBottom: 8,  }}>
                  <div style={{ display: 'flex', gap: 10, alignItems: 'baseline' }}>
                    {skupno && r.izuzeta && kucica(r)}
                    <b style={{ fontSize: 18, minWidth: 34, color: r.dani > 30 ? '#b91c1c' : r.dani > 7 ? '#b45309' : undefined }}>{r.dani}d</b>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</div>
                      <div className="meta">
                        {broj(r.neizdano)} {r.jedinica}{r.neizdano !== r.primljeno ? ` / ${broj(r.primljeno)}` : ''}
                        {r.iznos != null ? <> · <b style={{ color: 'var(--tekst)' }}>{eur(r.iznos)}</b></> : ''}
                      </div>
                      <div className="meta">{r.dobavljac || '—'}</div>
                      <div className="meta">
                        <Link to={`/skladiste/primke?primka=${r.primka_id}`} style={{ color: 'var(--plava)', fontWeight: 600 }}>📥 {r.broj_otpremnice || `#${r.primka_id}`}</Link>
                        {' · '}{hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}
                        {r.upisao ? ` · ${t('Neizdano.upisao')}: ${r.upisao}` : ''}
                        {((r.za_gb || []).length > 0 || r.skladiste) ? ` · ${[...(r.za_gb || []).map((g) => `GB ${g}`), r.skladiste ? t('Neizdano.skladiste') : ''].filter(Boolean).join(', ')}` : ''}
                      </div>
                      {skupno && r.izuzeta && <div className="nz-sk-mob"><span className="meta">{t('Neizdano.skZaGb')}</span>{gbPolje(r)}</div>}
                      {radnje(r, true)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="skl-tablica">
              <thead>
                <tr>
                  {skupno && <th style={{ width: 28 }}></th>}
                  <th className="num">{t('Neizdano.dana')}</th>
                  <th>{t('Neizdano.artikl')}</th>
                  <th className="num">{t('Neizdano.nijeIzdano')}</th>
                  <th className="num">{t('Neizdano.iznos')}</th>
                  <th>{t('Neizdano.dobavljac')}</th>
                  <th>{t('Neizdano.primka')}</th>
                  <th>{t('Neizdano.upisao')}</th>
                  <th>{t('Neizdano.za')}</th>
                </tr>
              </thead>
              <tbody>
                {vidljivi.map((r) => (
                  <tr key={`${r.primka_id}-${r.idx}`} className={skupno && ozn.has(kljuc(r)) ? 'nz-sk-ozn' : undefined}>
                    {skupno && <td>{r.izuzeta ? kucica(r) : null}</td>}
                    <td className="num" style={{ fontWeight: 700, color: r.dani > 30 ? '#b91c1c' : r.dani > 7 ? '#b45309' : undefined }}>{r.dani}</td>
                    <td>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}
                      {/* Gumbi su ispod naziva (ne u novom stupcu) da tablica ne postane šira od ekrana. */}
                      {radnje(r, false)}
                    </td>
                    <td className="num" style={{ whiteSpace: 'nowrap' }}>
                      {broj(r.neizdano)} {r.jedinica}
                      {r.neizdano !== r.primljeno && <span className="meta"> / {broj(r.primljeno)}</span>}
                    </td>
                    <td className="num" style={{ whiteSpace: 'nowrap' }}>{eur(r.iznos)}</td>
                    <td>{r.dobavljac || '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <Link to={`/skladiste/primke?primka=${r.primka_id}`}>{r.broj_otpremnice || `#${r.primka_id}`}</Link>
                      <span className="meta"> · {hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}</span>
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>{r.upisao || '—'}</td>
                    <td style={skupno && r.izuzeta ? { minWidth: 150, maxWidth: 250 } : { whiteSpace: 'nowrap' }}>
                      {skupno && r.izuzeta ? gbPolje(r)
                        : ([...(r.za_gb || []).map((g) => `GB ${g}`), r.skladiste ? t('Neizdano.skladiste') : ''].filter(Boolean).join(', ') || '—')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </>
      )}
      {skSazetak && (
        <div className="modal-pokrov" onClick={() => !skRadi && setSkSazetak(false)}>
          <div className="modal-kutija nz-sk-sazetak" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
            <h3 style={{ margin: '0 0 6px' }}>✅ {t('Neizdano.skSazNaslov')}</h3>
            <p style={{ margin: '0 0 8px', fontSize: 17 }}>
              <b>{t('Neizdano.skSazBroj', { n: sGb.length, v: poGb.length })}</b> · <b>{eur(zbroj(sveLinije))}</b>
            </p>
            <div style={{ maxHeight: '40vh', overflow: 'auto', border: '1px solid #e5e7eb', borderRadius: 8 }}>
              <table className="skl-tablica" style={{ width: '100%' }}>
                <tbody>
                  {poGb.map(([g, x]) => (
                    <tr key={g}><td><b>GB {g}</b></td><td className="num">{t('Neizdano.skSazStavki', { n: x.n })}{x.slabih > 0 ? <span className="meta"> · ❓ {x.slabih}</span> : ''}</td><td className="num">{eur(x.iznos)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(jaki.length > 0 || slabi.length > 0) && (
              <p className="nz-sk-saz-prijedlozi" style={{ margin: '8px 0 0' }}>
                {t('Neizdano.prSazBroj', { u: sveLinije.length - jaki.length - slabi.length, j: jaki.length, s: slabi.length })}
                {slabi.length > 0 && <b style={{ color: '#b45309' }}> {t('Neizdano.prSazUpozorenje')}</b>}
              </p>
            )}
            <p className="meta" style={{ margin: '8px 0' }}>{t('Neizdano.skSazOpis')}</p>
            {zasebne.length > sGb.length && <p className="meta" style={{ margin: '0 0 8px' }}>{t('Neizdano.skSazBez', { n: zasebne.length - sGb.length })}</p>}
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button className="btn" style={{ flex: '1 1 160px' }} disabled={skRadi} onClick={() => potvrdiSve(sveLinije)}>✅ {t('Neizdano.skRazduzi')} ({sGb.length})</button>
              {slabi.length > 0 && bezSlabih.length > 0 && (
                <button className="btn sekund nz-sk-bez-slabih" style={{ flex: '1 1 160px' }} disabled={skRadi} onClick={() => potvrdiSve(bezSlabih)}>
                  {t('Neizdano.prBezSlabih', { n: redoviOd(bezSlabih).length })}
                </button>
              )}
              <button className="btn sekund" style={{ flex: '1 1 120px' }} disabled={skRadi} onClick={() => setSkSazetak(false)}>{t('Neizdano.odustani')}</button>
            </div>
          </div>
        </div>
      )}
    </Layout>
  )
}
