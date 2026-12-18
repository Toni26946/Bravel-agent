import { Navigate, Route, Routes } from 'react-router-dom'
import { DEMO, useAuth } from './auth'
import { Spinner } from './ui'
import { jeSamoEvidencija, MODUL_SAMO_EVIDENCIJA } from './moduli'

import Login from './pages/Login'
import DemoUloga from './DemoUloga'
import Profil from './pages/Profil'
import Prijave from './pages/Prijave'
import NovaPrijava from './pages/NovaPrijava'
import PrijavaDetalj from './pages/PrijavaDetalj'
import Nalozi from './pages/Nalozi'
import { GlavniIzbornik, VozilaURadu } from './pages/Nadzor'
import IzasliIzRadione from './pages/IzasliIzRadione'
import PrikljucnaVozila from './pages/PrikljucnaVozila'
import Vozila from './pages/Vozila'
import EvidencijaPrikapcanja from './pages/EvidencijaPrikapcanja'
import Servisi from './pages/Servisi'
import TestoviKocnica from './pages/TestoviKocnica'
import KocniceJavno from './pages/KocniceJavno'
import PostaviLozinku from './pages/PostaviLozinku'
import PrvaLozinka from './pages/PrvaLozinka'
import Valjci from './pages/Valjci'
import Parkiranje from './pages/Parkiranje'
import NoviNalog from './pages/NoviNalog'
import NalogDetalj from './pages/NalogDetalj'
import Zaduzenja from './pages/Zaduzenja'
import ZaduzenjeDetalj from './pages/ZaduzenjeDetalj'
import Vozaci from './pages/Vozaci'
import Poslovodja from './pages/Poslovodja'
import MojUcinak from './pages/MojUcinak'
import Steta from './pages/Steta'
import PregledVozila from './pages/PregledVozila'
import MichelinUgovor from './pages/MichelinUgovor'
import Gume from './pages/Gume'
import Sifrarnik from './pages/Sifrarnik'
import VoziloDetalj from './pages/VoziloDetalj'
import Skladiste, { SkladisteIzdatnice, SkladisteNarudzbe, SkladistePrimke } from './pages/Skladiste'
import SkladisteDashboard from './pages/SkladisteDashboard'
import SkladisteInventura from './pages/SkladisteInventura'
import CijeneDijelova from './pages/CijeneDijelova'
import SkladisteNeizdano from './pages/SkladisteNeizdano'
import SkladisteEvidencijaArtikala from './pages/SkladisteEvidencijaArtikala'
import SkladisteUpute from './pages/SkladisteUpute'
import SkladisteZaPotvrdu from './pages/SkladisteZaPotvrdu'
import EvidencijaRV from './pages/EvidencijaRV'
import Plan from './pages/Plan'
import MojaRadiona from './pages/MojaRadiona'
import Imenik from './pages/Imenik'
import TkoStoRadi from './pages/TkoStoRadi'
import Samostalno from './pages/Samostalno'
import SlobodniVozaci from './pages/SlobodniVozaci'
import AlatRadnika from './pages/AlatRadnika'
import Radiona3D from './pages/Radiona3D'
import { lazy, Suspense } from 'react'
// 🗺 Karta radione (07.12.2026.) — Leaflet se učitava tek kad se karta otvori.
const Karta = lazy(() => import('./pages/Karta'))

function pocetna(korisnik) {
  const uloga = korisnik?.uloga
  // Samo radno vrijeme (gledanje, npr. plaće): jedini ekran je evidencija.
  if (jeSamoEvidencija(korisnik)) return '/evidencija'
  // Samostalni rad (npr. vulkanizer): njegov ekran je „Moj rad".
  if (uloga === 'radnik' && Array.isArray(korisnik?.moduli) && korisnik.moduli.includes('/samostalno')) return '/samostalno'
  if (DEMO && korisnik?.korisnicko_ime === 'demo.vulkanizer') return '/gume'   // demo ekrana Gume
  if (uloga === 'vozac') return '/prijave'
  // Skladištar: njegov ekran su primke otpremnica (Skladište → Primke).
  if (uloga === 'skladistar') return '/skladiste/primke'
  // DEMO (prodaja, Toni 16.12.2026.): na računalu se voditelju odmah otvara Plan radione (široki prikaz);
  // na mobitelu ostaje popis naloga. Živi portal se ne mijenja.
  if (DEMO && uloga === 'voditelj' && korisnik?.ai_poslovodja && window.innerWidth > 760) return '/plan'
  return '/nalozi'
}

function Zasticeno({ uloge, modul, svima = false, children }) {
  const { korisnik, ucitavanje } = useAuth()
  if (ucitavanje) return <Spinner />
  if (!korisnik) return <Navigate to="/prijava" replace />
  // Pristup: dopuštena uloga ILI izričito dodijeljen modul (po korisniku).
  const dodijeljen = modul && Array.isArray(korisnik.moduli) && korisnik.moduli.includes(modul)
  // „Samo radno vrijeme" korisnik ne ulazi nigdje osim u evidenciju (backend ionako odbija).
  if (jeSamoEvidencija(korisnik) && modul !== MODUL_SAMO_EVIDENCIJA && !svima) {
    return <Navigate to="/evidencija" replace />
  }
  if (uloge && !uloge.includes(korisnik.uloga) && !dodijeljen) {
    return <Navigate to={pocetna(korisnik)} replace />
  }
  return children
}

export default function App() {
  const { korisnik, ucitavanje } = useAuth()
  // Poveznica na test kočnica radi BEZ prijave (otvara se iz obavijesti) — ne čeka ni provjeru prijave.
  if (window.location.pathname.startsWith('/kocnice/')) {
    return <Routes><Route path="/kocnice/:oznaka" element={<KocniceJavno />} /></Routes>
  }
  // Postavljanje lozinke s poveznice (novi korisnik) — bez prijave.
  if (window.location.pathname.startsWith('/lozinka/')) {
    return <Routes><Route path="/lozinka/:oznaka" element={<PostaviLozinku />} /></Routes>
  }
  // Valjci su zasebna aplikacija — vlastita prijava, bez izbornika portala.
  if (window.location.pathname.startsWith('/valjci')) return <Valjci />

  if (ucitavanje) return <Spinner />
  // Novi račun s privremenom lozinkom: prije svega ostalog korisnik postavlja svoju.
  if (korisnik?.mora_promijeniti_lozinku) return <PrvaLozinka />

  return (
    <>
    <DemoUloga />
    <Routes>
      <Route path="/prijava" element={korisnik ? <Navigate to={pocetna(korisnik)} replace /> : <Login />} />

      {/* Vozač + voditelj: prijave kvarova */}
      <Route path="/prijave" element={<Zasticeno uloge={['vozac', 'voditelj']}><Prijave /></Zasticeno>} />
      <Route path="/prijave/nova" element={<Zasticeno uloge={['vozac', 'voditelj']}><NovaPrijava /></Zasticeno>} />
      <Route path="/prijave/:id" element={<Zasticeno uloge={['vozac', 'voditelj']}><PrijavaDetalj /></Zasticeno>} />

      {/* Nadzor: Glavni izbornik (tekući radovi) + Vozila u radu */}
      <Route path="/izbornik" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']} modul="/izbornik"><GlavniIzbornik /></Zasticeno>} />
      <Route path="/vozila-u-radu" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']} modul="/vozila-u-radu"><VozilaURadu /></Zasticeno>} />
      <Route path="/izasli" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']} modul="/izasli"><IzasliIzRadione /></Zasticeno>} />
      <Route path="/vozila" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><Vozila /></Zasticeno>} />
      {/* Priključna vozila — gdje je što (25.11.2026.: zamjenjuje Spremna + Slobodna) */}
      <Route path="/prikljucna" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><PrikljucnaVozila /></Zasticeno>} />
      <Route path="/spremne" element={<Navigate to="/prikljucna" replace />} />
      <Route path="/nezaduzena" element={<Navigate to="/prikljucna" replace />} />
      <Route path="/parkiranje" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><Parkiranje /></Zasticeno>} />
      <Route path="/prikapcanje" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><EvidencijaPrikapcanja /></Zasticeno>} />
      <Route path="/servisi" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><Servisi /></Zasticeno>} />
      <Route path="/testovi-kocnica" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><TestoviKocnica /></Zasticeno>} />
      {/* Nalozi: voditelj/poslovođa (svi, kreiranje/uređivanje) + radnik (dodijeljeni) */}
      <Route path="/nalozi" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']} modul="/nalozi"><Nalozi /></Zasticeno>} />
      <Route path="/nalozi/novi" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><NoviNalog /></Zasticeno>} />
      <Route path="/nalozi/:id" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']} modul="/nalozi"><NalogDetalj /></Zasticeno>} />

      {/* Zaduženje kamiona/prikolica: voditelj + poslovođa + skladištar (npr. Akshay) */}
      <Route path="/zaduzenja" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><Zaduzenja /></Zasticeno>} />
      <Route path="/zaduzenja/novo" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><ZaduzenjeDetalj novo /></Zasticeno>} />
      <Route path="/zaduzenja/novo-razduzenje" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><ZaduzenjeDetalj novo vrsta="razduzenje" key="novo-razd" /></Zasticeno>} />
      <Route path="/zaduzenja/:id" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><ZaduzenjeDetalj /></Zasticeno>} />

      {/* Šifrarnik vozača: voditelj + poslovođa */}
      <Route path="/vozaci" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><Vozaci /></Zasticeno>} />

      {/* Slobodni vozači (disponenti): voditelj + poslovođa ILI tko ima modul '/slobodni-vozaci' */}
      <Route path="/slobodni-vozaci" element={<Zasticeno uloge={['voditelj', 'poslovodja']} modul="/slobodni-vozaci"><SlobodniVozaci /></Zasticeno>} />
      <Route path="/alat-radnika" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><AlatRadnika /></Zasticeno>} />

      {/* AI Poslovođa (norme, učinak, postavke): voditelj + poslovođa */}
      <Route path="/poslovodja" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><Poslovodja /></Zasticeno>} />
      <Route path="/moj-ucinak" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']}><MojUcinak /></Zasticeno>} />

      {/* Plan radione — vlasnik (ai_poslovodja) ILI tko ima modul '/plan' */}
      <Route path="/plan" element={<Zasticeno uloge={['voditelj', 'poslovodja']}>{(korisnik?.ai_poslovodja || (Array.isArray(korisnik?.moduli) && korisnik.moduli.includes('/plan'))) ? <Plan /> : <Navigate to={pocetna(korisnik)} replace />}</Zasticeno>} />

      {/* 🗺 Karta radione — vlasnik, voditelj, poslovođa i skladištar (bez novca) */}
      <Route path="/karta" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'skladistar']}><Suspense fallback={null}><Karta /></Suspense></Zasticeno>} />

      {/* 3D radiona s kamerama — vlasnik, voditelj i poslovođa (uz vlastiti popis kartica: samo ako je dodijeljena) */}
      <Route path="/radiona-3d" element={<Zasticeno uloge={['voditelj', 'poslovodja']}>{(korisnik?.ai_poslovodja || !Array.isArray(korisnik?.moduli) || korisnik.moduli.includes('/radiona-3d')) ? <Radiona3D /> : <Navigate to={pocetna(korisnik)} replace />}</Zasticeno>} />

      {/* 👥 Tko što radi — svi prijavljeni (izračun u Flota OS-u) */}
      <Route path="/tko-sto-radi" element={<Zasticeno><TkoStoRadi /></Zasticeno>} />

      {/* Imenik telefona (samo čitanje, iz Flota OS-a) — vlasnik ILI tko ima modul '/imenik' */}
      <Route path="/imenik" element={<Zasticeno>{korisnik?.imenik ? <Imenik /> : <Navigate to={pocetna(korisnik)} replace />}</Zasticeno>} />

      {/* Šteta: voditelj */}
      <Route path="/steta" element={<Zasticeno uloge={['voditelj']}><Steta /></Zasticeno>} />
      <Route path="/pregledi" element={<Zasticeno uloge={['voditelj', 'poslovodja']} modul="/pregledi"><PregledVozila /></Zasticeno>} />
      <Route path="/michelin" element={<Zasticeno uloge={['voditelj', 'poslovodja']} modul="/michelin"><MichelinUgovor /></Zasticeno>} />
      {/* 🛞 Evidencija guma (08.12.2026.) — voditelj/poslovođa + kome je dodijeljen modul (Florijan) */}
      <Route path="/gume" element={<Zasticeno uloge={['voditelj', 'poslovodja']} modul="/gume"><Gume /></Zasticeno>} />

      {/* Skladište: stanje, primke, izdatnice, naručeni dijelovi — skladištar + voditelj + poslovođa */}
      <Route path="/skladiste" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><Skladiste /></Zasticeno>} />
      <Route path="/skladiste/primke" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladistePrimke /></Zasticeno>} />
      <Route path="/skladiste/izdatnice" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteIzdatnice /></Zasticeno>} />
      <Route path="/skladiste/narudzbe" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteNarudzbe /></Zasticeno>} />
      <Route path="/skladiste/dashboard" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteDashboard /></Zasticeno>} />
      <Route path="/skladiste/inventura" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteInventura /></Zasticeno>} />
      <Route path="/skladiste/cijene" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><CijeneDijelova /></Zasticeno>} />
      <Route path="/skladiste/evidencija-artikala" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteEvidencijaArtikala /></Zasticeno>} />
      <Route path="/skladiste/neizdano" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteNeizdano /></Zasticeno>} />
      <Route path="/skladiste/upute" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteUpute /></Zasticeno>} />
      <Route path="/skladiste/za-potvrdu" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']}><SkladisteZaPotvrdu /></Zasticeno>} />


      {/* Evidencija radnog vremena: skladištar + voditelj + poslovođa */}
      <Route path="/evidencija" element={<Zasticeno uloge={['skladistar', 'voditelj', 'poslovodja']} modul={MODUL_SAMO_EVIDENCIJA}><EvidencijaRV /></Zasticeno>} />

      {/* Kamion (detalj + povijest dijelova): voditelj + poslovođa + radnik */}
      <Route path="/vozila/:id" element={<Zasticeno uloge={['voditelj', 'poslovodja', 'radnik']}><VoziloDetalj /></Zasticeno>} />

      {/* Šifrarnik: voditelj */}
      <Route path="/sifrarnik" element={<Zasticeno uloge={['voditelj']}><Sifrarnik /></Zasticeno>} />
      <Route path="/radnici" element={<Zasticeno uloge={['voditelj']}><Sifrarnik pocetniTab="korisnici" /></Zasticeno>} />
      {/* „Moja radiona" više nije za mehaničara — rad ide isključivo preko WhatsApp poveznice. */}
      <Route path="/moja-radiona" element={<Zasticeno uloge={['voditelj', 'poslovodja']}><MojaRadiona /></Zasticeno>} />

      {/* Samostalni rad (vulkanizer i sl.) — SAMO radnik s modulom '/samostalno' */}
      <Route path="/samostalno" element={<Zasticeno>{((korisnik?.uloga === 'radnik' && Array.isArray(korisnik?.moduli) && korisnik.moduli.includes('/samostalno')) || korisnik?.ai_poslovodja) ? <Samostalno /> : <Navigate to={pocetna(korisnik)} replace />}</Zasticeno>} />

      <Route path="/profil" element={<Zasticeno svima><Profil /></Zasticeno>} />

      <Route path="*" element={<Navigate to={korisnik ? pocetna(korisnik) : '/prijava'} replace />} />
    </Routes>
    </>
  )
}
