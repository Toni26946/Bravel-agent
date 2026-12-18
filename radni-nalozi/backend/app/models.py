"""ORM modeli — korisnici, vozila, prijave kvarova, radni nalozi i prateće tablice."""
from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Enumeracije
# ---------------------------------------------------------------------------
class Uloga(str, enum.Enum):
    vozac = "vozac"
    voditelj = "voditelj"
    radnik = "radnik"
    poslovodja = "poslovodja"  # ograničeni voditelj: kreira/uređuje naloge, vidi tekuće radove
    skladistar = "skladistar"  # skladište: fotografira otpremnice dobavljača → unos (ne radi na nalozima)


class Hitnost(str, enum.Enum):
    niska = "niska"
    srednja = "srednja"
    visoka = "visoka"


class StatusPrijave(str, enum.Enum):
    nova = "nova"              # čeka voditelja
    u_obradi = "u_obradi"      # voditelj otvorio nalog iz nje
    zatvorena = "zatvorena"    # odbijena / riješena bez naloga


class Prioritet(str, enum.Enum):
    nizak = "nizak"
    srednji = "srednji"
    visok = "visok"
    hitan = "hitan"


class StatusNaloga(str, enum.Enum):
    otvoren = "otvoren"
    u_radu = "u_radu"
    ceka_dijelove = "ceka_dijelove"
    gotov = "gotov"
    zatvoren = "zatvoren"


class TipFotografije(str, enum.Enum):
    prije = "prije"
    poslije = "poslije"
    ostalo = "ostalo"


class StatusVozila(str, enum.Enum):
    """Ručno postavljen operativni status vozila u matičnom popisu (mjerodavno)."""
    aktivno = "aktivno"          # u pogonu / prikopčano
    u_radionici = "u_radionici"  # trenutno u radionici
    pokvareno = "pokvareno"      # neispravno / čeka popravak
    prodano = "prodano"          # izašlo iz flote
    nezaduzeno = "nezaduzeno"    # slobodno / nije prikopčano ni na jedan kamion
    spremno = "spremno"          # popravljena, ispravna, spremna za kamion (uz lokaciju parkinga)
    u_najmu = "u_najmu"          # iznajmljeno drugoj firmi (Veljko 26.11.2026., #432)


def je_prikljucno_vozilo(kategorija: str | None) -> bool:
    """Priključno vozilo = prikolica, šlepa i sve ostalo vučeno — dakle sve osim
    kamiona. Neklasificirano (None/prazno) se NE smatra priključnim (izbjegavamo
    lažne unose). Isto pravilo koristi i SQL filtar `kategorija != "kamion"`."""
    return bool(kategorija) and kategorija != "kamion"


# ---------------------------------------------------------------------------
# Poveznica nalog <-> radnik (dodjele)
# ---------------------------------------------------------------------------
class Dodjela(Base):
    __tablename__ = "dodjele"
    __table_args__ = (UniqueConstraint("nalog_id", "radnik_id", name="uq_dodjela"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"), index=True)
    dodijeljeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog"] = relationship(back_populates="dodjele")
    radnik: Mapped["Korisnik"] = relationship()


# ---------------------------------------------------------------------------
# Korisnik
# ---------------------------------------------------------------------------
class Korisnik(Base):
    __tablename__ = "korisnici"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ime: Mapped[str] = mapped_column(String(120))
    korisnicko_ime: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    lozinka_hash: Mapped[str] = mapped_column(String(255))
    # Šifrirana (Fernet) kopija lozinke koju je postavio portal — vidi je SAMO vlasnik
    # (lozinke_vidljive.py). None = nepoznata (korisnik ju je sam promijenio ili stari račun).
    lozinka_vidljiva: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Privremena lozinka koju je složio portal (novi račun) → pri prvoj prijavi korisnik MORA
    # postaviti svoju (17.12.2026.). Stari računi: NULL/False = ne traži se.
    mora_promijeniti_lozinku: Mapped[bool | None] = mapped_column(Boolean, default=False, nullable=True)
    uloga: Mapped[Uloga] = mapped_column(Enum(Uloga), index=True)
    telefon: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Gmail adresa za prijavu preko Googlea (Toni 18.12.2026.) — mala slova, jedna adresa = jedan
    # račun. Upisuje je voditelj (Šifrarnik → Radnici). None = prijava samo korisničkim imenom i lozinkom.
    google_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Slobodan naziv funkcije uz ime (npr. "vozač u radioni") — samo za prikaz;
    # ne mijenja ulogu ni ponašanje (radnik i dalje ide u evidenciju).
    funkcija: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Sakriveni moduli (kartice izbornika) za ovog korisnika — popis putanja npr.
    # ["/zaduzenja","/steta"]. Prazno/None = sve po ulozi. Samo skriva (ne daje više).
    moduli: Mapped[list | None] = mapped_column(JSON, nullable=True)
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    # Prijavljuje li se radnik na operacije (serviser=True). Skladištar/uprava i sl.
    # koji ne rade na nalozima → False (ne pojavljuje se u prijavama/dodjelama).
    prijavljuje_se: Mapped[bool] = mapped_column(Boolean, default=True)
    # Može li biti "naručitelj" dijela na skladišnom dashboardu (bira voditelj).
    narucitelj: Mapped[bool] = mapped_column(Boolean, default=False)
    # Ne-mehaničar (npr. skladištar Akshay) kojeg se SMIJE dodijeliti na nalog kao
    # mehaničara — pojavljuje se u popisu radnika naloga/plana i prima poveznicu.
    radi_na_nalozima: Mapped[bool] = mapped_column(Boolean, default=False)
    # Vodi li se u evidenciji radnog vremena radione (i u izvozu za obračun). Pristup portalu
    # NIJE isto što i radnik radione (Toni 17.12.2026.): ured/uprava s ulogom skladištara ili
    # voditelja ovdje ima False. None = još nije označeno → vidi evidencija_radnici.u_evidenciji.
    u_evidenciji: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Skupine poslova koje majstor smije dobiti AUTOMATSKI (ključevi iz skupine.py,
    # odvojeni zarezom; npr. "pranje" ili "motor,podvozje"). None = još nije postavljeno.
    # Tekst, ne JSON (Postgres DISTINCT nad json stupcem puca).
    skupine_poslova: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Odsutnost radnika: godišnji/bolovanje za razdoblje (za prikaz statusa/boje).
    odsutnost_vrsta: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 'godisnji' | 'bolovanje'
    odsutnost_od: Mapped[date | None] = mapped_column(Date, nullable=True)
    odsutnost_do: Mapped[date | None] = mapped_column(Date, nullable=True)
    push_subscription: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Jezik koji je korisnik odabrao (aplikacija / mehaničarska poveznica) — na njemu mu idu
    # i push/WhatsApp obavijesti (Toni 07.12.2026.). None = hrvatski.
    jezik: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # Kad je korisnik zadnji put otvorio aplikaciju (kartica „Tko što radi", 08.12.2026.).
    zadnje_viden: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------------------
# Vozilo (kamion)
# ---------------------------------------------------------------------------
class Vozilo(Base):
    __tablename__ = "vozila"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    gb: Mapped[str] = mapped_column(String(40), unique=True, index=True)  # garažni broj
    registracija: Mapped[str | None] = mapped_column(String(40), nullable=True)
    marka: Mapped[str | None] = mapped_column(String(60), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    slika: Mapped[str | None] = mapped_column(String(300), nullable=True)  # web putanja fotografije kamiona
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class VrstaDogadaja(str, enum.Enum):
    prikaceno = "prikaceno"   # prikolica spojena na kamion
    otkaceno = "otkaceno"     # prikolica otkačena / slobodna


class DnevnikPrikapcanja(Base):
    """Vlastiti dnevnik prikapčanja/otkapčanja priključnih vozila (evidencija).

    Naša baza istine: koja je prikolica kad prikačena na koji kamion (i tko vozi)
    ili otkačena. „Slobodna/nezadužena" = zadnji događaj je otkačeno."""
    __tablename__ = "dnevnik_prikapcanja"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prikolica_gb: Mapped[str] = mapped_column(String(40), index=True)
    kamion_gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    vozac: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vrsta: Mapped[VrstaDogadaja] = mapped_column(Enum(VrstaDogadaja), index=True)
    lokacija: Mapped[str | None] = mapped_column(String(300), nullable=True)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    vrijeme: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)


class Parking(Base):
    """Fiksni popis parkinga (mjesta gdje šlepe stoje) — voditelj ga uređuje.
    Lokacija spremne šlepe bira se iz ovog popisa (da se ne upisuju imena/vozači)."""
    __tablename__ = "parkinzi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    naziv: Mapped[str] = mapped_column(String(120), unique=True)
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RegistarVozila(Base):
    """Matični popis SVIH vozila iz flote s ručno postavljenim statusom.

    Popis vozila (gb/reg/tip/kategorija) se sinkronizira iz Flota OS-a, ali
    `status` postavlja radionica ručno i on je JEDINI mjerodavan izvor
    („sveto pismo") — npr. kartica „Nezadužena" prikazuje vozila sa statusom
    `nezaduzeno`. Ključ je garažni broj (stalan)."""
    __tablename__ = "registar_vozila"

    gb: Mapped[str] = mapped_column(String(40), primary_key=True)
    registracija: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tip: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kategorija: Mapped[str | None] = mapped_column(String(30), nullable=True)  # kamion/prikolica/…
    status: Mapped[StatusVozila] = mapped_column(Enum(StatusVozila), default=StatusVozila.aktivno, index=True)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Matični podaci o vozilu. Od 24.11.2026. GLAVNI izvor = Flota OS (šifrarnik Garažni
    # brojevi) — sinkronizacija ih prepisuje kad ih Flota ima; prazno iz Flote ne briše.
    # "vrsta" = dizalica/tegljač/šlepa/prikolica.
    vrsta: Mapped[str | None] = mapped_column(String(40), nullable=True)
    vozilo: Mapped[str | None] = mapped_column(String(80), nullable=True)       # marka/model (npr. VOLVO FH 460)
    prva_registracija: Mapped[str | None] = mapped_column(String(10), nullable=True)
    firma: Mapped[str | None] = mapped_column(String(60), nullable=True)
    iznos_registracije: Mapped[str | None] = mapped_column(String(20), nullable=True)
    norma: Mapped[str | None] = mapped_column(String(20), nullable=True)        # EURO 5/6
    broj_sasije: Mapped[str | None] = mapped_column(String(40), nullable=True)
    opis: Mapped[str | None] = mapped_column(Text, nullable=True)               # slobodna napomena/opis vozila
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    azurirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    # Zadnja sinkronizacija popisnih polja iz Flote (ne dira ručni status).
    sinkroniziran: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Ručno postavljen status → sinkronizacija ga više ne mijenja (ručno pobjeđuje).
    rucno: Mapped[bool] = mapped_column(Boolean, default=False)
    # Upisano u Radnim nalozima, a Flota (šifrarnik Garažni brojevi) ga još nema → šalje se
    # pri svakoj sinkronizaciji dok ne uspije (Toni 26.11.2026.: popis sinkroniziran s Flotom).
    flota_ceka: Mapped[bool] = mapped_column(Boolean, default=False)
    # Sirovi operativni status iz Mobilisisa (za usporedbu/prijedlog).
    mobilisis_status: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Gdje je vozilo (šlepa) parkirano — za spremne šlepe (nema GPS-a, upisuje se ručno).
    lokacija: Mapped[str | None] = mapped_column(String(300), nullable=True)
    spreman_od: Mapped[date | None] = mapped_column(Date, nullable=True)  # kad je označeno „Spremno"
    # Zadnji dnevni podsjetnik za upis spremnosti/lokacije (da se ne šalje više puta dnevno).
    podsjetnik_zadnji: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Servis: datum zadnjeg servisa (iz razduženja servisnih dijelova) i prag km
    # do idućeg servisa (pretpostavljen po tipu: dizalica/šumar 40k, tegljač 45k, serija 75k).
    servis_zadnji: Mapped[date | None] = mapped_column(Date, nullable=True)
    servis_prag_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Vremenski interval servisa u mjesecima (prazno = 12 mj); podešava se na ekranu Servisi.
    servis_int_mj: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Km uvjet (Faza 2): brojčanik na dan zadnjeg servisa i trenutni brojčanik (iz Mobilisisa).
    servis_km: Mapped[int | None] = mapped_column(Integer, nullable=True)      # km na datum servisa
    km_trenutni: Mapped[int | None] = mapped_column(Integer, nullable=True)    # zadnji poznati km
    km_azuriran: Mapped[date | None] = mapped_column(Date, nullable=True)      # datum zadnjeg km-a
    # Periodične zakonske provjere po vozilu (kartica „Pregledi vozila"). Za svaku
    # se vodi datum zadnje provjere + interval (mj.); idući rok = datum + interval.
    periodicki_datum: Mapped[date | None] = mapped_column(Date, nullable=True)
    periodicki_int: Mapped[int | None] = mapped_column(Integer, nullable=True)   # mj. (obično 3 ili 6)
    taho_datum: Mapped[date | None] = mapped_column(Date, nullable=True)         # baždarenje tahografa
    taho_int: Mapped[int | None] = mapped_column(Integer, nullable=True)         # mj. (obično 24)
    pp_datum: Mapped[date | None] = mapped_column(Date, nullable=True)           # PP aparati
    pp_int: Mapped[int | None] = mapped_column(Integer, nullable=True)           # mj. (obično 12)
    registracija_istek: Mapped[date | None] = mapped_column(Date, nullable=True) # istek registracije
    # „Vrijedi do" — rok upisan izravno (s potvrde tehničkog/servisa). Toni 25.11.2026.:
    # tehnički piše različite datume, pa „datum + 3 mj." nije dobar. Ako je upisan,
    # on JE rok; inače (stari zapisi) rok = datum + interval.
    periodicki_do: Mapped[date | None] = mapped_column(Date, nullable=True)
    taho_do: Mapped[date | None] = mapped_column(Date, nullable=True)
    pp_do: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Vozač trenutno dodijeljen ovom vozilu (uvoz iz GS „VOZACI DODJELJENI KAMIONIMA", po GB).
    vozac: Mapped[str | None] = mapped_column(String(120), nullable=True)


class PovijestPregleda(Base):
    """Svaka promjena datuma na kartici „Pregledi vozila" (staro → novo, tko, kada, otkud).
    Toni 08.12.2026.: GS „PERIODIČKI/BAŽDAR TAHO/PP APARATI" se više ne vodi — unos je
    samo ovdje, pa povijest mora ostati vidljiva (GS je bio jedino mjesto gdje se vidjelo)."""
    __tablename__ = "povijest_pregleda"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    gb: Mapped[str] = mapped_column(String(40), index=True)
    polje: Mapped[str] = mapped_column(String(40))            # npr. periodicki_do, registracija_istek
    staro: Mapped[str | None] = mapped_column(String(20), nullable=True)
    novo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    izvor: Mapped[str | None] = mapped_column(String(80), nullable=True)   # „ekran" | „GS …"
    korisnik_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MichelinUgovor(Base):
    """🛞 Michelin ugovor za gume po vozilu (GB). Toni 08.12.2026.: evidencija je PREBAČENA iz
    Flota OS-a u Radne naloge — RN je glavni izvor (Vozila → Michelin ugovor), Flota ga čita odavde.
    `gb` je bez vodećih nula („045" → „45"), kao u Floti."""
    __tablename__ = "michelin_ugovor"

    gb: Mapped[str] = mapped_column(String(40), primary_key=True)
    ugovor: Mapped[bool | None] = mapped_column(Boolean, nullable=True)   # True DA · False NE · None neoznačeno
    broj: Mapped[str | None] = mapped_column(String(60), nullable=True)
    od: Mapped[date | None] = mapped_column(Date, nullable=True)
    do: Mapped[date | None] = mapped_column(Date, nullable=True)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    autor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MichelinPovijest(Base):
    """Svaka promjena Michelin zapisa (staro → novo kao JSON, tko, kada, otkud: „ekran" ili
    „Flota OS (prijenos …)" za povijest prenesenu iz Flote)."""
    __tablename__ = "michelin_povijest"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    gb: Mapped[str] = mapped_column(String(40), index=True)
    staro: Mapped[str | None] = mapped_column(Text, nullable=True)
    novo: Mapped[str | None] = mapped_column(Text, nullable=True)
    autor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    izvor: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------------------
# Prijava kvara (vozač)
# ---------------------------------------------------------------------------
class Prijava(Base):
    __tablename__ = "prijave"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vozilo_id: Mapped[int] = mapped_column(ForeignKey("vozila.id"), index=True)
    prijavio_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"), index=True)
    opis: Mapped[str] = mapped_column(Text)
    hitnost: Mapped[Hitnost] = mapped_column(Enum(Hitnost), default=Hitnost.srednja)
    status: Mapped[StatusPrijave] = mapped_column(Enum(StatusPrijave), default=StatusPrijave.nova, index=True)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id"), nullable=True)
    kreirana: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    vozilo: Mapped["Vozilo"] = relationship()
    prijavio: Mapped["Korisnik"] = relationship()
    fotografije: Mapped[list["Fotografija"]] = relationship(
        back_populates="prijava", cascade="all, delete-orphan",
        primaryjoin="Prijava.id==Fotografija.prijava_id",
    )


# ---------------------------------------------------------------------------
# Radni nalog
# ---------------------------------------------------------------------------
class Nalog(Base):
    __tablename__ = "nalozi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broj: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    vozilo_id: Mapped[int] = mapped_column(ForeignKey("vozila.id"), index=True)
    prijava_id: Mapped[int | None] = mapped_column(ForeignKey("prijave.id"), nullable=True)
    naslov: Mapped[str] = mapped_column(String(200))
    opis: Mapped[str | None] = mapped_column(Text, nullable=True)
    prioritet: Mapped[Prioritet] = mapped_column(Enum(Prioritet), default=Prioritet.srednji, index=True)
    status: Mapped[StatusNaloga] = mapped_column(Enum(StatusNaloga), default=StatusNaloga.otvoren, index=True)
    kreirao_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    vozac_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    voditelj_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    rok: Mapped[date | None] = mapped_column(Date, nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    zatvoren: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Flota OS: je li već javljeno da je vozilo izašlo iz radione dok je nalog u radu
    izvan_radione_javljeno: Mapped[bool] = mapped_column(Boolean, default=False)
    # Parkiranje nezadužene šlepe: kad se završi, voditelj upiše gdje je parkirana.
    parking_obavijest_poslano: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    parking_zadnji_podsjetnik: Mapped[date | None] = mapped_column(Date, nullable=True)
    parking_otvoreno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    parking_rijeseno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    parking_lokacija: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Zadnje mjerenje kočnica na valjcima za ovaj nalog — oznaka „🛞 valjci" (Toni 19.11.2026.).
    valjci: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Plan radione (pregled za vlasnika): ručni redoslijed i oznaka hitno.
    plan_rang: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_hitno: Mapped[bool] = mapped_column(Boolean, default=False)
    # Ručna oznaka „vozilo JE u radioni" kad GPS pokazuje krivu poziciju (WhatsApp #587):
    # zadaci tog vozila u redu radnika se ne guraju iza („📍 vani"), mogu na bilo koje mjesto.
    u_radioni_rucno: Mapped[bool] = mapped_column(Boolean, default=False)
    # Popis prioriteta (zasebno od HITNO): pozicija na listi, 0 = najhitniji (prioritet 1).
    # None = nije na listi prioriteta. U kartici „Radnici" se nalozi s liste oboje po trećinama.
    prioritet_rang: Mapped[int | None] = mapped_column(Integer, nullable=True)

    vozilo: Mapped["Vozilo"] = relationship()
    kreirao: Mapped["Korisnik"] = relationship(foreign_keys=[kreirao_id])
    vozac: Mapped["Korisnik | None"] = relationship(foreign_keys=[vozac_id])
    voditelj: Mapped["Korisnik | None"] = relationship(foreign_keys=[voditelj_id])
    operacije: Mapped[list["Operacija"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan",
        order_by="Operacija.redoslijed",
    )
    dodjele: Mapped[list["Dodjela"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan"
    )
    radni_sati: Mapped[list["RadniSat"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan"
    )
    dijelovi: Mapped[list["Dio"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan"
    )
    fotografije: Mapped[list["Fotografija"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan",
        primaryjoin="Nalog.id==Fotografija.nalog_id",
    )
    povijest: Mapped[list["PovijestStatusa"]] = relationship(
        back_populates="nalog", cascade="all, delete-orphan"
    )

    @property
    def dodijeljeni(self) -> list["Korisnik"]:
        return [d.radnik for d in self.dodjele]


# ---------------------------------------------------------------------------
# Radni sati (mehaničar upisuje utrošeno vrijeme)
# ---------------------------------------------------------------------------
class RadniSat(Base):
    __tablename__ = "radni_sati"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    opis: Mapped[str | None] = mapped_column(Text, nullable=True)
    sati: Mapped[float] = mapped_column(Float)
    datum: Mapped[date] = mapped_column(Date, default=date.today)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog"] = relationship(back_populates="radni_sati")
    radnik: Mapped["Korisnik"] = relationship()


# ---------------------------------------------------------------------------
# Dijelovi (ugrađeni)
# ---------------------------------------------------------------------------
class Dio(Base):
    __tablename__ = "dijelovi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True)
    naziv: Mapped[str] = mapped_column(String(200))
    kolicina: Mapped[float] = mapped_column(Float, default=1)
    jedinica: Mapped[str] = mapped_column(String(20), default="kom")
    cijena: Mapped[float | None] = mapped_column(Float, nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog"] = relationship(back_populates="dijelovi")


# ---------------------------------------------------------------------------
# Fotografija (uz prijavu ili nalog)
# ---------------------------------------------------------------------------
class Fotografija(Base):
    __tablename__ = "fotografije"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), nullable=True, index=True)
    prijava_id: Mapped[int | None] = mapped_column(ForeignKey("prijave.id", ondelete="CASCADE"), nullable=True, index=True)
    steta_id: Mapped[int | None] = mapped_column(ForeignKey("stete.id", ondelete="CASCADE"), nullable=True, index=True)
    putanja: Mapped[str] = mapped_column(String(300))
    tip: Mapped[TipFotografije] = mapped_column(Enum(TipFotografije), default=TipFotografije.ostalo)
    # Kratki opis slike vozila na nalogu (npr. „oštećen branik"; Veljko 13.12.2026., #757)
    opis: Mapped[str | None] = mapped_column(Text, nullable=True)
    postavio_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog | None"] = relationship(
        back_populates="fotografije", primaryjoin="Nalog.id==Fotografija.nalog_id",
    )
    prijava: Mapped["Prijava | None"] = relationship(
        back_populates="fotografije", primaryjoin="Prijava.id==Fotografija.prijava_id",
    )
    steta: Mapped["Steta | None"] = relationship(
        back_populates="fotografije", primaryjoin="Steta.id==Fotografija.steta_id",
    )


# ---------------------------------------------------------------------------
# Povijest promjena statusa naloga (audit)
# ---------------------------------------------------------------------------
class PovijestStatusa(Base):
    __tablename__ = "povijest_statusa"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True)
    stari_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    novi_status: Mapped[str] = mapped_column(String(30))
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    promijenio_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog"] = relationship(back_populates="povijest")
    promijenio: Mapped["Korisnik"] = relationship()


# ---------------------------------------------------------------------------
# Šteta (evidencija oštećenja koja su napravili vozači + AI procjena troška)
# ---------------------------------------------------------------------------
class Steta(Base):
    __tablename__ = "stete"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vozilo_id: Mapped[int | None] = mapped_column(ForeignKey("vozila.id"), nullable=True, index=True)
    vozac_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True, index=True)
    opis: Mapped[str] = mapped_column(Text)  # što je potrgano
    procjena: Mapped[float] = mapped_column(Float, default=0)  # procijenjeni trošak (EUR)
    obrazlozenje: Mapped[str | None] = mapped_column(Text, nullable=True)  # AI obrazloženje
    stavke: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{naziv, cijena}]
    kreirao_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    vozilo: Mapped["Vozilo | None"] = relationship()
    vozac: Mapped["Korisnik | None"] = relationship(foreign_keys=[vozac_id])
    kreirao: Mapped["Korisnik"] = relationship(foreign_keys=[kreirao_id])
    fotografije: Mapped[list["Fotografija"]] = relationship(
        back_populates="steta", cascade="all, delete-orphan",
        primaryjoin="Steta.id==Fotografija.steta_id",
    )


# ---------------------------------------------------------------------------
# Primka robe — skladištar fotografira otpremnicu dobavljača, AI izvuče stavke
# ---------------------------------------------------------------------------
class Primka(Base):
    __tablename__ = "primke"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dobavljac: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Šifra poslovnog partnera u Aprossu — dobavljač mora biti POSTOJEĆI partner (Toni 03.12.2026.),
    # a ne naziv kako ga je AI pročitao. `dobavljac` je tada točan Apross naziv.
    dobavljac_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broj_otpremnice: Mapped[str | None] = mapped_column(String(100), nullable=True)
    datum: Mapped[date | None] = mapped_column(Date, nullable=True)   # datum otpremnice
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    foto_putanja: Mapped[str | None] = mapped_column(String(300), nullable=True)  # prva stranica (naslovna)
    fotografije: Mapped[list | None] = mapped_column(JSON, nullable=True)  # sve stranice otpremnice [web putanje]
    # [{artikl, kolicina, jedinica, cijena, narucio_id, razduzenja:[{gb, kolicina}]}]
    stavke: Mapped[list | None] = mapped_column(JSON, nullable=True)
    apross_broj: Mapped[int | None] = mapped_column(Integer, nullable=True)  # ERP broj primke kad je poslana u Apross
    # Storno / odobrenje (povrat robe dobavljaču): Apross API prima samo primke s pozitivnom
    # količinom, pa skladištar povrat upiše u Apross ručno i ovdje označi da je obrađeno (08.12.2026.).
    storno_obradjen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    storno_obradio_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Duplikat druge primke (isti dokument upisan dvaput): id izvorne primke. Ne briše se,
    # samo se ne broji u „Ušlo, nije izašlo" (14.12.2026.).
    duplikat_od_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kreirao_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    kreirao: Mapped["Korisnik"] = relationship(foreign_keys=[kreirao_id])

    @property
    def izuzeta(self) -> bool:
        """Primka osobe čije se primke ne uzimaju u obzir (`cijene.BEZ_PRIMKI_KORISNIKA`; Toni
        16. i 17.12.2026.) — popisi je po zadanom skrivaju, uz kvačicu da se prikaže."""
        from .cijene import BEZ_PRIMKI_KORISNIKA
        k = self.kreirao
        return bool(k and (k.korisnicko_ime or "").strip().lower() in BEZ_PRIMKI_KORISNIKA)

    @property
    def je_storno(self) -> bool:
        """Storno račun / odobrenje / povrat: negativna količina ili riječ na dokumentu."""
        for s in (self.stavke or []):
            try:
                if float(s.get("kolicina") or 0) < 0:
                    return True
            except (TypeError, ValueError, AttributeError):
                continue
        tekst = f"{self.broj_otpremnice or ''} {self.napomena or ''}".upper()
        return any(r in tekst for r in ("STORNO", "ODOBRENJE", "POVRAT ROBE", "GUTSCHRIFT", "CREDIT NOTE"))


# ---------------------------------------------------------------------------
# Izdatnica — utrošeni dio na radnom nalogu, vezan na vozilo (mjesto troška).
# Puni „trošak dijelova po vozilu"; kasnije se šalje u Apross kad dobiju endpoint.
# ---------------------------------------------------------------------------
class Izdatnica(Base):
    __tablename__ = "izdatnice"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Prazno = izdatnica BEZ NALOGA (Toni 17.12.2026.): vezana samo uz GB; u Apross ne ide sama,
    # nego je skladištar označi i pošalje sa Skladište → Izdatnice → „Bez naloga".
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True, nullable=True)
    vozilo_gb: Mapped[str] = mapped_column(String(40), index=True)   # snimka GB vozila naloga (bez naloga: upisani GB)
    artikl_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)  # Apross šifra
    artikl_naziv: Mapped[str] = mapped_column(String(200))
    kataloski: Mapped[str | None] = mapped_column(String(100), nullable=True)
    jmj: Mapped[str] = mapped_column(String(20), default="kom")
    kolicina: Mapped[float] = mapped_column(Float, default=1)
    cijena: Mapped[float | None] = mapped_column(Float, nullable=True)   # jedinična (EUR)
    # Otkud cijena kad nije s primke ni ručno (08.12.2026.): popis | kocka | primke (izdatnica_cijena.py)
    cijena_izvor: Mapped[str | None] = mapped_column(String(20), nullable=True)
    apross_broj: Mapped[int | None] = mapped_column(Integer, nullable=True)  # ERP broj izdatnice
    # Zadnja greška automatskog slanja u Apross (prazno = nije bilo greške).
    apross_greska: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Ako je dio „ugrađen" s primke (naručen za ovaj GB): koja primka i stavka.
    primka_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    primka_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Tip izdatnice (Toni 03.12.2026.): „dijelovi" = utrošeni rezervni dijelovi,
    # „osnovno" = osnovno sredstvo. Različiti tipovi idu u Apross kao zasebne izdatnice.
    tip: Mapped[str] = mapped_column(String(20), default="dijelovi")
    kreirao_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    nalog: Mapped["Nalog | None"] = relationship()
    kreirao: Mapped["Korisnik"] = relationship(foreign_keys=[kreirao_id])


# ---------------------------------------------------------------------------
# NarudzbaDio — dio koji treba NARUČITI, upisan iz radnog naloga.
# Skladištar ih vidi skupno u kartici „Narudžbe" i označava naručeno/stiglo.
# status: trazeno → naruceno → stiglo   (ili: za_izdati → izdano, kad dio već postoji na skladištu)
# ---------------------------------------------------------------------------
class NarudzbaDio(Base):
    __tablename__ = "narudzbe_dijelovi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Brza narudžba (07.12.2026.): dio za SKLADIŠTE ili za GB bez otvorenog naloga nema nalog.
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True, nullable=True)
    vozilo_gb: Mapped[str] = mapped_column(String(40), index=True)   # snimka GB vozila naloga ("" = skladište)
    naziv: Mapped[str] = mapped_column(String(200))                  # što treba naručiti
    kataloski: Mapped[str | None] = mapped_column(String(100), nullable=True)
    kolicina: Mapped[float] = mapped_column(Float, default=1)
    jmj: Mapped[str] = mapped_column(String(20), default="kom")
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    fotografije: Mapped[list | None] = mapped_column(JSON, nullable=True)  # slike dijela [web putanje]
    status: Mapped[str] = mapped_column(String(20), default="trazeno", index=True)  # trazeno|naruceno|djelomicno|stiglo|za_izdati|izdano
    trazio_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    trazeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    naruceno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stiglo: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    obradio_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)  # skladištar
    # Primka (i stavka) po kojoj je dio stigao — veza narudžba → primka → ugrađeno → izdatnica.
    primka_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    primka_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Posao na nalogu koji stoji zbog ovog dijela (upisan s kartice „⏸ Posao čeka dio").
    zadatak_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Brza narudžba skladištara (Toni 07.12.2026.): kod koga, kako, do kada.
    dobavljac: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dobavljac_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)   # Apross partner
    nacin: Mapped[str | None] = mapped_column(String(10), nullable=True)          # tel|mail|wa|web
    rok: Mapped[date | None] = mapped_column(Date, nullable=True)                 # očekivana isporuka
    sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)             # Apross šifra artikla
    skladiste: Mapped[bool] = mapped_column(Boolean, default=False)               # za skladište, ne za vozilo
    kolicina_stiglo: Mapped[float | None] = mapped_column(Float, nullable=True)   # djelomično stiglo
    kasni_javljeno: Mapped[date | None] = mapped_column(Date, nullable=True)      # zadnji podsjetnik „kasni"
    # Tok dijelova (Toni 15.12.2026.): dio koji VEĆ POSTOJI na skladištu ne ide na popis za
    # narudžbu nego čeka izdavanje (status „za_izdati"); skladištar ga jednim klikom izda →
    # izdatnica na nalogu (status „izdano", veza ovdje).
    izdatnica_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Naručivanje po dobavljaču (Toni 17.12.2026.): kad je skladištar otvorio/kopirao nacrt upita
    # za ovaj dio (program upit NE šalje sam — ovo je samo oznaka „upit poslan dd.mm.").
    upit_poslan: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    nalog: Mapped["Nalog"] = relationship()
    trazio: Mapped["Korisnik"] = relationship(foreign_keys=[trazio_id])
    obradio: Mapped["Korisnik"] = relationship(foreign_keys=[obradio_id])


# ---------------------------------------------------------------------------
# DobavljacKontakt — e-mail adresa dobavljača za nacrt upita (Toni 17.12.2026.). Upiše se
# jednom (skladištar ili iz Tonijevog popisa) i pamti; ključ = normalizirani naziv dobavljača.
# Program na tu adresu NIŠTA ne šalje — služi samo za „Otvori u mailu" (mailto:).
# ---------------------------------------------------------------------------
class ZalihaPrag(Base):
    """„Inače držimo" po artiklu — ispravak skladištara za prijedlog „zaliha ispod uobičajene"
    (Toni 17.12.2026.). Bez retka se računa iz potrošnje zadnja 3 mjeseca; 0 = ne predlaži."""
    __tablename__ = "zaliha_pragovi"

    sifra: Mapped[int] = mapped_column(Integer, primary_key=True)          # Apross šifra artikla
    drzimo: Mapped[float] = mapped_column(Float, default=0)
    naziv: Mapped[str | None] = mapped_column(String(200), nullable=True)
    kataloski: Mapped[str | None] = mapped_column(String(120), nullable=True)
    jmj: Mapped[str | None] = mapped_column(String(20), nullable=True)
    azurirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class DobavljacKontakt(Base):
    __tablename__ = "dobavljaci_kontakti"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kljuc: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    naziv: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    azurirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


# ---------------------------------------------------------------------------
# PonudaDio — ponuda za dio s popisa za narudžbu (Toni 15.12.2026.): od dobavljača
# (upisana ili uvezena) ili cijena nađena u web trgovini (Allegro…, s linkom). Sustav
# uz dio pokazuje NAJJEFTINIJU (cijena × količina + dostava); skladištar je potvrđuje
# jednim klikom → dio postaje „naručeno" kod tog dobavljača. Upiti se NE šalju iz
# programa i ništa se ne kupuje automatski.
# ---------------------------------------------------------------------------
class PonudaDio(Base):
    __tablename__ = "ponude_dijelovi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    narudzba_id: Mapped[int] = mapped_column(ForeignKey("narudzbe_dijelovi.id", ondelete="CASCADE"), index=True)
    dobavljac: Mapped[str] = mapped_column(String(200))
    cijena: Mapped[float] = mapped_column(Float)                          # jedinična, EUR bez PDV-a
    dostava: Mapped[float | None] = mapped_column(Float, nullable=True)   # dostava ukupno (EUR)
    rok_dana: Mapped[int | None] = mapped_column(Integer, nullable=True)  # isporuka za koliko dana
    link: Mapped[str | None] = mapped_column(String(600), nullable=True)
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    izvor: Mapped[str] = mapped_column(String(12), default="dobavljac")   # dobavljac | web
    odabrana: Mapped[bool] = mapped_column(Boolean, default=False)        # po njoj je naručeno
    upisao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    upisao: Mapped["Korisnik"] = relationship(foreign_keys=[upisao_id])


# ---------------------------------------------------------------------------
# ArtiklCijena — jedinična nabavna cijena po šifri artikla, uvezena iz APROSS
# izvoza „Kocka stanja" (Stanje NC ÷ Stanje robno). Dok APROSS API ne daje
# cijenu (Leo: komplicirano zbog različitih cijena), ovo puni vrijednost zaliha.
# ---------------------------------------------------------------------------
class ArtiklCijena(Base):
    __tablename__ = "artikl_cijene"

    sifra: Mapped[int] = mapped_column(Integer, primary_key=True)   # APROSS šifra artikla
    naziv: Mapped[str | None] = mapped_column(String(200), nullable=True)
    jmj: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cijena: Mapped[float] = mapped_column(Float, default=0)         # jedinična nabavna (EUR)
    azurirano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


# ---------------------------------------------------------------------------
# Cjenik dobavljača (Nabava → Cijene dijelova, 08.12.2026.) — uvezen iz Excela/CSV-a/PDF-a
# (npr. ugovorni cjenik Ciaka). Uz povijest cijena iz primki služi za usporedbu dobavljača.
# Jedan uvoz = isti `uvoz_id`; brisanjem uvoza nestaju sve njegove stavke.
# ---------------------------------------------------------------------------
class CjenikStavka(Base):
    __tablename__ = "cjenik_stavke"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uvoz_id: Mapped[str] = mapped_column(String(40), index=True)
    dobavljac: Mapped[str] = mapped_column(String(200))
    dobavljac_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)   # Apross partner
    kat: Mapped[str] = mapped_column(String(100), index=True)       # normaliziran kataloški broj
    kat_izvorni: Mapped[str | None] = mapped_column(String(100), nullable=True)
    naziv: Mapped[str | None] = mapped_column(String(300), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cijena: Mapped[float | None] = mapped_column(Float, nullable=True)   # cjenik / VPC bez PDV-a (EUR)
    rabat: Mapped[float | None] = mapped_column(Float, nullable=True)    # %
    neto: Mapped[float] = mapped_column(Float)                           # cijena nakon rabata, bez PDV-a
    jmj: Mapped[str | None] = mapped_column(String(20), nullable=True)
    vrijedi_od: Mapped[date | None] = mapped_column(Date, nullable=True)
    izvor: Mapped[str | None] = mapped_column(String(300), nullable=True)   # ime datoteke
    uvezao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    uvezeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


# Uvezena povijest nabave (Apross „artikli po dobavljačima", Toni 08.12.2026.) — podloga za
# pregovaranje s dobavljačima. POVJERLJIVO: nikad se ne prikazuje ni šalje dobavljačima.
# Izvoz ima ukupnu vrijednost retka (NV ulaza); ako nema količine, jedinična cijena je PROCJENA.
class NabavaStavka(Base):
    __tablename__ = "nabava_stavke"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uvoz_id: Mapped[str] = mapped_column(String(40), index=True)
    datum: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    dobavljac: Mapped[str] = mapped_column(String(200))
    dobavljac_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artikl_sifra: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)   # Apross šifra
    naziv: Mapped[str | None] = mapped_column(String(300), nullable=True)
    kat: Mapped[str | None] = mapped_column(String(100), nullable=True)      # normaliziran, ako je u nazivu
    vrijednost: Mapped[float] = mapped_column(Float)                          # NV retka bez PDV-a
    kolicina: Mapped[float | None] = mapped_column(Float, nullable=True)
    cijena: Mapped[float] = mapped_column(Float)                              # jedinična (EUR)
    procjena: Mapped[bool] = mapped_column(Boolean, default=False)            # cijena procijenjena (nema količine)
    obradio: Mapped[str | None] = mapped_column(String(120), nullable=True)   # tko je primku obradio u Aprossu
    izvor: Mapped[str | None] = mapped_column(String(300), nullable=True)
    uvezao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    uvezeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# Zamjenski brojevi: dva kataloška broja (ili ključa dijela) su ISTI dio kod različitih
# dobavljača — korisnik ih spoji na ekranu „Cijene dijelova" pa se cijene uspoređuju.
class ZamjenskiBroj(Base):
    __tablename__ = "zamjenski_brojevi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kljuc_a: Mapped[str] = mapped_column(String(120), index=True)
    kljuc_b: Mapped[str] = mapped_column(String(120), index=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------------------
# Povijest zamjene dijelova po kamionu (kada i zašto se dio mijenjao)
# ---------------------------------------------------------------------------
class ZamjenaDijela(Base):
    __tablename__ = "zamjene_dijelova"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vozilo_id: Mapped[int] = mapped_column(ForeignKey("vozila.id", ondelete="CASCADE"), index=True)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="SET NULL"), nullable=True, index=True)
    naziv: Mapped[str] = mapped_column(String(200))  # naziv dijela
    razlog: Mapped[str | None] = mapped_column(Text, nullable=True)  # zašto / što se desilo
    datum: Mapped[date] = mapped_column(Date, default=date.today)
    kilometraza: Mapped[int | None] = mapped_column(Integer, nullable=True)
    promijenio_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    vozilo: Mapped["Vozilo"] = relationship()
    nalog: Mapped["Nalog | None"] = relationship()
    promijenio: Mapped["Korisnik"] = relationship()


# ---------------------------------------------------------------------------
# Servisna povijest po vozilu (uvezeno iz evidencije radione)
# ---------------------------------------------------------------------------
class PovijestRada(Base):
    __tablename__ = "povijest_rada"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vozilo_id: Mapped[int] = mapped_column(ForeignKey("vozila.id", ondelete="CASCADE"), index=True)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="SET NULL"), nullable=True, index=True)
    datum: Mapped[date] = mapped_column(Date, index=True)
    radnik: Mapped[str | None] = mapped_column(String(160), nullable=True)   # ime radnika (tekst iz evidencije)
    operacija: Mapped[str | None] = mapped_column(String(160), nullable=True)  # kategorija posla (opcionalno)
    opis: Mapped[str | None] = mapped_column(Text, nullable=True)             # opis posla (opcionalno)
    minute: Mapped[int | None] = mapped_column(Integer, nullable=True)        # trajanje u minutama (opcionalno)
    izvor: Mapped[str | None] = mapped_column(String(40), nullable=True)      # oznaka izvora uvoza
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    vozilo: Mapped["Vozilo"] = relationship()


# ---------------------------------------------------------------------------
# Operacija (kategorija posla na nalogu: motor, pneumatika, bojanje…)
# ---------------------------------------------------------------------------
class Operacija(Base):
    __tablename__ = "operacije"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nalog_id: Mapped[int] = mapped_column(ForeignKey("nalozi.id", ondelete="CASCADE"), index=True)
    kategorija: Mapped[str] = mapped_column(String(80))
    redoslijed: Mapped[int] = mapped_column(Integer, default=0)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    nalog: Mapped["Nalog"] = relationship(back_populates="operacije")
    zadaci: Mapped[list["Zadatak"]] = relationship(
        back_populates="operacija", cascade="all, delete-orphan",
        order_by="Zadatak.redoslijed",
    )


# Više radnika može raditi na istom zadatku (M:N).
zadatak_radnici = Table(
    "zadatak_radnici",
    Base.metadata,
    Column("zadatak_id", ForeignKey("zadaci.id", ondelete="CASCADE"), primary_key=True),
    Column("radnik_id", ForeignKey("korisnici.id", ondelete="CASCADE"), primary_key=True),
)


# ---------------------------------------------------------------------------
# Zadatak (stavka unutar operacije, s oznakom gotovo)
# ---------------------------------------------------------------------------
class Zaduzenje(Base):
    """Zaduženje kamiona i prikolice — primopredajni obrazac s popisom opreme.

    Kad se kamion (i prikolica) zadužuje vozaču, prolazi se kroz popis dokumenata
    i opreme (iz obrasca „ZADUŽENJE KAMIONA"). Za svaku stavku bilježi se je li
    predana (+/-), količina i napomena. Zaglavlje: registracije, datum i tko je
    odradio/predao/preuzeo. Popis stavki čuva se kao JSON snimka obrasca."""
    __tablename__ = "zaduzenja"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kamion_registracija: Mapped[str | None] = mapped_column(String(40), nullable=True)
    kamion_gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prikolica_registracija: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prikolica_gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    vozac: Mapped[str | None] = mapped_column(String(120), nullable=True)   # vozač koji preuzima (obavezno)
    datum: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    odradio: Mapped[str | None] = mapped_column(String(120), nullable=True)   # tko je odradio provjeru
    predao: Mapped[str | None] = mapped_column(String(120), nullable=True)    # tko je predao vozilo
    preuzeo: Mapped[str | None] = mapped_column(String(120), nullable=True)   # tko je preuzeo (vozač)
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="u_tijeku", index=True)  # u_tijeku | zavrseno
    # „zaduzenje" (vozač preuzima) | „razduzenje" (vozač vraća — provjera što je vraćeno)
    vrsta: Mapped[str] = mapped_column(String(20), default="zaduzenje", index=True)
    # Razduženje: na koje se zaduženje odnosi (None = samostalno, npr. zaduženo na papiru)
    zaduzenje_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # Snimka obrasca: [{br, grupa, oprema, kom, stanje, kolicina, napomena,
    #                  (razduženje) predano_stanje, predano_kolicina}]
    stavke: Mapped[list | None] = mapped_column(JSON, nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    kreirao: Mapped["Korisnik | None"] = relationship()


class NormaPosla(Base):
    """Norma (standardno vrijeme) po vrsti posla — temelj plaćanja po učinku.

    Računa se iz povijesti rada (medijan/percentil izmjerenog trajanja po
    kategoriji). Voditelj može ručno korigirati (rucno=True → auto preračun je
    ne dira). Cijena posla = norma_min × (€/norma-sat)/60."""
    __tablename__ = "norme_posla"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kategorija: Mapped[str] = mapped_column(String(160), unique=True, index=True)  # normalizirano ime
    norma_min: Mapped[int] = mapped_column(Integer, default=0)       # važeća norma (min)
    medijan_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    p60_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broj_uzoraka: Mapped[int] = mapped_column(Integer, default=0)
    rucno: Mapped[bool] = mapped_column(Boolean, default=False)      # ručno postavljena norma
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Postavka(Base):
    """Generički ključ-vrijednost za postavke aplikacije (npr. €/norma-sat)."""
    __tablename__ = "postavke"

    kljuc: Mapped[str] = mapped_column(String(80), primary_key=True)
    vrijednost: Mapped[str | None] = mapped_column(Text, nullable=True)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Vozac(Base):
    """Šifrarnik vozača — naša evidencija tko je vozač (ime, sektor, telefon).

    Puni se jednokratno iz matične tablice („VOZACI DODJELJENI KAMIONIMA" +
    obračun doprinosa za vozače), a voditelj ga dalje uređuje (dodaje/miče/
    deaktivira). Popis vozača za obrazac zaduženja crpi se odavde."""
    __tablename__ = "vozaci"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ime: Mapped[str] = mapped_column(String(120), index=True)          # ime i prezime
    sektor: Mapped[str | None] = mapped_column(String(40), nullable=True)   # TEGLJAČ / DIZALICA / …
    telefon: Mapped[str | None] = mapped_column(String(40), nullable=True)
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    izvor: Mapped[str | None] = mapped_column(String(20), nullable=True)    # 'seed' | 'rucno'
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Zadatak(Base):
    __tablename__ = "zadaci"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operacija_id: Mapped[int] = mapped_column(ForeignKey("operacije.id", ondelete="CASCADE"), index=True)
    opis: Mapped[str] = mapped_column(Text)
    gotovo: Mapped[bool] = mapped_column(Boolean, default=False)
    zaduzeni_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)  # zastarjelo (jedan radnik); ostaje radi migracije
    redoslijed: Mapped[int] = mapped_column(Integer, default=0)
    # Mjerenje vremena rada na zadatku
    zapoceto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # kad je mjerač pokrenut (None = ne mjeri)
    zavrseno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # kad je označeno gotovo
    zavrsio_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)  # tko je kliknuo gotovo
    utroseno_sek: Mapped[int] = mapped_column(Integer, default=0)  # ukupno izmjereno vrijeme (sekunde)
    # Plan radione: čeka mehaničarevu potvrdu početka; razlog prekida; vrijeme prekida (za churn).
    ceka_potvrdu: Mapped[bool] = mapped_column(Boolean, default=False)
    razlog_prekida: Mapped[str | None] = mapped_column(String(12), nullable=True)  # 'nije' | 'dijelovi' | 'nedostupan'
    prekid_vrijeme: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Fotografije dijela koji nedostaje (mehaničar ih slika kad klikne „Nemam dijelova")
    dijelovi_foto: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Ručni red zadataka po mehaničaru (dashboard drag). Manji = ranije; None = bez ručnog reda.
    # Zadatak "u tijeku" svejedno ostaje prvi; ovo slaže sve iza njega.
    red_ruc: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Automatsko popunjavanje SAMO PREDLAŽE (Toni 25.11.2026.): predloženi mehaničar; zadatak
    # mu pripada tek kad poslovođa prihvati prijedlog. Odbijeni (id-evi zarezom) se ne
    # predlažu ponovno za taj zadatak. (Namjerno ne JSON — Postgres DISTINCT, vidi 12.11.)
    prijedlog_radnik_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prijedlog_odbijeni: Mapped[str | None] = mapped_column(String(200), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    operacija: Mapped["Operacija"] = relationship(back_populates="zadaci")
    zaduzeni: Mapped["Korisnik | None"] = relationship(foreign_keys=[zaduzeni_id])
    zavrsio: Mapped["Korisnik | None"] = relationship(foreign_keys=[zavrsio_id])
    # Svi radnici dodijeljeni ovom zadatku.
    radnici: Mapped[list["Korisnik"]] = relationship(secondary=zadatak_radnici, order_by="Korisnik.ime")
    # Izmjereno vrijeme po radniku (tko je koliko radio na ovom zadatku).
    vremena: Mapped[list["ZadatakRadnikVrijeme"]] = relationship(
        back_populates="zadatak", cascade="all, delete-orphan")
    # 📺 Upute iz videa (YouTube) — najviše jedna po zadatku.
    video_uputa: Mapped["VideoUputa | None"] = relationship(
        back_populates="zadatak", uselist=False, cascade="all, delete-orphan", lazy="selectin")

    @property
    def video_status(self) -> str | None:
        return self.video_uputa.status if self.video_uputa is not None else None


class VideoUputa(Base):
    """📺 Upute iz YouTube videa uz zadatak (Toni 26.11.2026.): poslovođa zalijepi link,
    sustav iz titlova (yt-dlp) + Claude složi korake, dijelove, alat, momente i upozorenja
    (JSON u `podaci`; namjerno Text, ne JSON — Postgres DISTINCT, vidi 12.11.)."""
    __tablename__ = "video_upute"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zadatak_id: Mapped[int] = mapped_column(ForeignKey("zadaci.id", ondelete="CASCADE"), unique=True, index=True)
    url: Mapped[str] = mapped_column(String(300))
    video_id: Mapped[str] = mapped_column(String(20))
    naslov: Mapped[str | None] = mapped_column(String(300), nullable=True)
    jezik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="obrada")   # obrada | gotovo | greska
    greska: Mapped[str | None] = mapped_column(Text, nullable=True)
    podaci: Mapped[str | None] = mapped_column(Text, nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azurirano: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    zadatak: Mapped["Zadatak"] = relationship(back_populates="video_uputa")


class ZadatakRadnikVrijeme(Base):
    """Izmjereno radno vrijeme po radniku na jednom zadatku (tko je koliko radio).

    Mjerač radnika teče dok zadatak radi (Zadatak.zapoceto) i radnik je mu je
    dodijeljen; kad radnik ode ili se zadatak zaustavi, proteklo se pribroji
    `utroseno_sek`. Postojeći `Zadatak.utroseno_sek` (ukupno po zadatku) ostaje."""
    __tablename__ = "zadatak_radnik_vrijeme"
    __table_args__ = (UniqueConstraint("zadatak_id", "radnik_id", name="uq_zrv"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zadatak_id: Mapped[int] = mapped_column(ForeignKey("zadaci.id", ondelete="CASCADE"), index=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"), index=True)
    utroseno_sek: Mapped[int] = mapped_column(Integer, default=0)
    zapoceto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gotovo: Mapped[bool] = mapped_column(Boolean, default=False)   # je li OVAJ radnik završio svoj dio

    zadatak: Mapped["Zadatak"] = relationship(back_populates="vremena")
    radnik: Mapped["Korisnik"] = relationship()


class PlanDogadaj(Base):
    """Dnevnik promjena plana (churn) za Plan radione — tko, kad, što.

    Bilježi se: radnik maknut s operacije, novi zadatak dok prethodni nije gotov,
    prelazak na drugu operaciju bez završetka prethodne (unutar prozora)."""
    __tablename__ = "plan_dogadaji"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    datum: Mapped[date] = mapped_column(Date, index=True, default=lambda: datetime.now(timezone.utc).date())
    vrijeme: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    tip: Mapped[str] = mapped_column(String(24))
    opis: Mapped[str] = mapped_column(Text)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id", ondelete="SET NULL"), nullable=True)
    zadatak_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    radnik_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)


class PlanStanje(Base):
    """Stanje Plana radione — zaključavanje jutarnjeg plana (jedan redak, id=1).

    Zaključano vrijedi za određeni dan (datum). Dok je zaključano, backend
    odbija promjene SASTAVA/REDOSLIJEDA plana (slaganje, dodaj, očisti, hitno);
    dnevni rad (dodjela, slanje, štoperica) i dalje teče."""
    __tablename__ = "plan_stanje"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zakljucan: Mapped[bool] = mapped_column(default=False)
    datum: Mapped[date | None] = mapped_column(Date, nullable=True)   # za koji dan vrijedi
    zakljucao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id", ondelete="SET NULL"), nullable=True)
    zakljucano: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EvidencijaRV(Base):
    """Evidencija radnog vremena — jedan redak po radniku i danu.

    Skladištar vodi za cijelu ekipu: upiše dolazak (od) i odlazak (do), a
    aplikacija izračuna redovne i prekovremene sate; umjesto sati dan se može
    označiti kodom (GO/BO/PD/OD). Teren se upisuje zasebno (sati na terenu).
    """
    __tablename__ = "evidencija_rv"
    __table_args__ = (UniqueConstraint("korisnik_id", "datum", name="uq_evidrv_korisnik_datum"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    korisnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), index=True)
    datum: Mapped[date] = mapped_column(Date, index=True)
    od: Mapped[str | None] = mapped_column(String(5), nullable=True)   # "HH:MM"
    do: Mapped[str | None] = mapped_column(String(5), nullable=True)   # "HH:MM"
    redovni: Mapped[float] = mapped_column(Float, default=0.0)
    prekovremeni: Mapped[float] = mapped_column(Float, default=0.0)
    teren: Mapped[float] = mapped_column(Float, default=0.0)
    kod: Mapped[str | None] = mapped_column(String(4), nullable=True)  # GO | BO | PD | OD
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    korisnik: Mapped["Korisnik"] = relationship(foreign_keys=[korisnik_id])


class PrivatnoUzimanje(Base):
    """Privatno uzimanje radnika u mjesecu (predujam, privatni trošak…) — iznos u
    EUR koji se odbija od plaće. Vodi se na stranici „Radno vrijeme", a obračun ga
    automatski uzima kao odbitak za taj mjesec."""
    __tablename__ = "privatna_uzimanja"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    korisnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), index=True)
    godina: Mapped[int] = mapped_column(Integer, index=True)
    mjesec: Mapped[int] = mapped_column(Integer, index=True)
    opis: Mapped[str | None] = mapped_column(String(300), nullable=True)
    iznos: Mapped[float] = mapped_column(Float, default=0.0)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    korisnik: Mapped["Korisnik"] = relationship(foreign_keys=[korisnik_id])


class MehanicarLink(Base):
    """Login-less poveznica za mehaničara (dispečer zadataka preko WhatsAppa).

    Jedan aktivan ključ po mehaničaru. Poveznica (/z/<token>) otvara stranicu
    samo njegovih zadataka — bez prijave. Sigurnost:
    - `token`: tajni nasumičan ključ (samo u poveznici),
    - `uredjaj`: pamti prvi uređaj (revizija); drugi se NE blokira jer WhatsApp
      preglednik varira otisak — token je dovoljna tajna, kill-switch je zaštita,
    - `aktivan`: voditelj jednim klikom gasi sve poveznice mehaničara,
    - bilježi se zadnje korištenje (tko/kad/s kojeg uređaja) — revizija.
    """
    __tablename__ = "mehanicar_linkovi"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), unique=True, index=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    uredjaj: Mapped[str | None] = mapped_column(String(80), nullable=True)   # fingerprint prvog uređaja
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    zadnje_koristeno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    zadnji_uredjaj: Mapped[str | None] = mapped_column(String(80), nullable=True)  # zadnji viđeni (za reviziju)
    # Kraj smjene: kad je poslano pitanje "gotov za danas / ostaješ dulje" i odgovor
    # ("ostajem" | "gotov" | "auto"). Resetira se po danu (provjerava se datum pitanja).
    smjena_pitano: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    smjena_odgovor: Mapped[str | None] = mapped_column(String(10), nullable=True)

    radnik: Mapped["Korisnik"] = relationship(foreign_keys=[radnik_id])


class KlikPoslano(Base):
    """Trag da je mehaničaru poslana poveznica (jedno slanje = jedan zapis).

    Služi klik-bonusu: iz vremena slanja znamo je li poruka stigla prije jutarnjeg
    praga, pa usporedbom s njegovim prvim klikom (Počinjem/Gotovo) tog dana vidimo je
    li reagirao na vrijeme. Samo mjerenje — ne dira plaću."""
    __tablename__ = "klik_poslano"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), index=True)
    poslano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class KlikRucno(Base):
    """Trag da je mehaničara na zadatak RUČNO prijavio dispečer (nije sam kliknuo).
    Za klik-bonus: taj dan mu se broji kao prekršaj (ručna prijava = nije kliknuo) —
    osim kad poslovođa odabere „bez prekršaja" (`opravdano`, npr. zadatak dodijeljen na
    brzinu pa radnik nije stigao kliknuti): tada se taj dan radniku NE broji (ni plus ni minus)."""
    __tablename__ = "klik_rucno"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    radnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), index=True)
    voditelj_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)  # tko je ručno prijavio
    opravdano: Mapped[bool] = mapped_column(Boolean, default=False)   # „bez prekršaja" (odluka poslovođe)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    voditelj: Mapped["Korisnik | None"] = relationship(foreign_keys=[voditelj_id])


# ---------------------------------------------------------------------------
# Cartec valjci — testovi kočnica (računalo u radioni šalje svako mjerenje)
# ---------------------------------------------------------------------------
class CartecUredjaj(Base):
    """Računalo s Cartec valjcima koje šalje mjerenja. Prijavi se samo (dobije
    nasumičan token), a vlasnik ga jednom odobri u Šifrarnik → Integracije —
    tako nitko ne mora prepisivati ključeve/lozinke."""
    __tablename__ = "cartec_uredjaji"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    naziv: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    odobren: Mapped[bool] = mapped_column(Boolean, default=False)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    zadnji_kontakt: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Što skripta javlja o sebi (verzija + zadnji redovi dnevnika) — vidi se u Šifrarniku.
    verzija: Mapped[str | None] = mapped_column(String(20), nullable=True)
    stanje: Mapped[str | None] = mapped_column(Text, nullable=True)
    stanje_vrijeme: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Sila UŽIVO dok se koči (JSON {l,d,max_l,max_d,faza}) — za ekran /valjci, ~1x u sekundi.
    uzivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    uzivo_vrijeme: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ValjciUpozorenje(Base):
    """Valjci su radili, a u aplikaciji Valjci nije bilo upisano vozilo → WhatsApp
    poslovođama (Toni 19.11.2026.: „i zapisuj to nekam")."""
    __tablename__ = "valjci_upozorenja"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uredjaj_id: Mapped[int] = mapped_column(ForeignKey("cartec_uredjaji.id"), index=True)
    vrijeme: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    test_id: Mapped[int | None] = mapped_column(ForeignKey("testovi_kocnica.id"), nullable=True)
    rezultat: Mapped[str | None] = mapped_column(String(500), nullable=True)   # kome poslano / zašto nije


class ValjciSesija(Base):
    """Mjerenje kočnica preko aplikacije (/valjci): upišu se vozila (kamion + prikolica),
    app nacrta osovine, osoba u kamionu stisne osovinu koju mjeri — svako mjerenje s
    valjaka ide na ODABRANU osovinu (Cartecov broj osovine se ne gleda). Rezultati idu u
    nalog vozila; operacije samo za osovine koje nisu dobre (Toni 19.11.2026.)."""
    __tablename__ = "valjci_sesije"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uredjaj_id: Mapped[int] = mapped_column(ForeignKey("cartec_uredjaji.id"), index=True)
    korisnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id"))
    pocetak: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # JSON popis: [{"gb", "vrsta", "osovina": broj osovina, "test_id", "nalog_id"}]
    vozila: Mapped[str] = mapped_column(Text)
    odabrano_vozilo: Mapped[int] = mapped_column(Integer, default=0)
    odabrana_osovina: Mapped[int] = mapped_column(Integer, default=1)
    rucna: Mapped[bool] = mapped_column(Boolean, default=False)
    zavrsena: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class TestKocnica(Base):
    """Jedan test kočnica = jedno vozilo na valjcima (sva mjerenja istog vozila
    unutar ~1 h, odnosno do Cartecovog „novo vozilo"). Veže se uz radni nalog
    (pa preko njega uz GB). Bez naloga ostaje „nerazvrstan"."""
    __tablename__ = "testovi_kocnica"
    __table_args__ = (UniqueConstraint("uredjaj_id", "sesija", name="uq_test_sesija"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uredjaj_id: Mapped[int] = mapped_column(ForeignKey("cartec_uredjaji.id"), index=True)
    # Oznaka vozila na Cartecu (vrijeme zadnjeg „deleteAll" iz dnevnika) — granica vozila.
    sesija: Mapped[str] = mapped_column(String(40))
    pocetak: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    kraj: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 'vezan' | 'nerazvrstan' | 'ceka_potvrdu'
    status: Mapped[str] = mapped_column(String(20), default="nerazvrstan", index=True)
    nalog_id: Mapped[int | None] = mapped_column(ForeignKey("nalozi.id"), nullable=True, index=True)
    gb: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Mogući nalozi (id-jevi zarezom) kad nije jasno koje je vozilo — za pitanje s gumbima.
    kandidati: Mapped[str | None] = mapped_column(String(300), nullable=True)
    vezao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    # Nasumična oznaka za poveznicu bez prijave (/kocnice/<oznaka>): crtež testa + upis GB-a.
    poveznica: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True, index=True)
    # GB upisan preko poveznice (bez prijavljenog korisnika) — ručni izbor, automatika ga ne dira.
    rucno_poveznicom: Mapped[bool] = mapped_column(Boolean, default=False)
    # Kad je poslana obavijest „test gotov — upiši GB" (jednom po testu, kad vozilo siđe s valjaka).
    obavijesteno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    mjerenja: Mapped[list["MjerenjeOsovine"]] = relationship(
        back_populates="test", cascade="all, delete-orphan",
        order_by="MjerenjeOsovine.vrijeme",
    )


class MjerenjeOsovine(Base):
    """Jedno mjerenje jedne osovine (radna ili parkirna kočnica). Ponovljeno
    mjerenje iste osovine dobije novi zapis; vrijedi zadnje (vazece=True),
    ranija ostaju kao „ponovljeno"."""
    __tablename__ = "mjerenja_osovina"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("testovi_kocnica.id", ondelete="CASCADE"), index=True)
    # Otisak sadržaja datoteke — isto mjerenje poslano dvaput se ne duplicira.
    otisak: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    osovina: Mapped[int] = mapped_column(Integer)
    vrsta: Mapped[str] = mapped_column(String(10))          # 'radna' | 'parkirna'
    vrijeme: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sila_lijevo: Mapped[int] = mapped_column(Integer)       # N, najveća izmjerena
    sila_desno: Mapped[int] = mapped_column(Integer)        # N
    razlika_pct: Mapped[float] = mapped_column(Float)       # (veća-manja)/veća · 100
    tezina: Mapped[int | None] = mapped_column(Integer, nullable=True)  # kg (ako vaga mjeri)
    vazece: Mapped[bool] = mapped_column(Boolean, default=True)

    test: Mapped["TestKocnica"] = relationship(back_populates="mjerenja")


class SlobodanVozac(Base):
    """SLOBODNI VOZAČI — disponenti prijavljuju vozače koji su slobodni, odnosno čiji je
    kamion na popravku (WhatsApp prijava Veljka #328/#331, 19.11.2026.; ista funkcija kao u
    Flota OS-u). Vozilo se veže po GARAŽNOM BROJU (nikad po registraciji).

    Kad vozač opet vozi, zapis se ZATVORI („Opet vozi") — ništa se ne briše, zatvoreni
    ostaju u povijesti."""
    __tablename__ = "slobodni_vozaci"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vozac: Mapped[str] = mapped_column(String(120), index=True)           # ime vozača
    gb: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)  # garažni broj kamiona
    razlog: Mapped[str] = mapped_column(String(20))                        # POPRAVAK | SLOBODAN | OSTALO
    datum_od: Mapped[date | None] = mapped_column(Date, nullable=True)
    datum_do: Mapped[date | None] = mapped_column(Date, nullable=True)     # predviđeni povratak (smije biti prazno)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True, index=True)  # True = trenutno slobodan
    autor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    prijavljeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    zatvoreno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    zatvorio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    azurirano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


# ---------------------------------------------------------------------------
# Alat zadužen radniku (WhatsApp prijava Veljka #490, 30.11.2026.)
# ---------------------------------------------------------------------------
class AlatRadnika(Base):
    """Alat koji je radnik zadužio: što, koliko, kada (+ slika alata).

    Svaka stavka je jedan zadužen alat. Kad ga radnik vrati, stavka se RAZDUŽI
    (upiše se datum vraćanja) — ništa se ne briše, vraćeni alat ostaje u povijesti.
    Ime radnika se čuva i kao tekst, da zapis ostane čitljiv i kad se korisnik ugasi."""
    __tablename__ = "alat_radnika"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    radnik_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True, index=True)
    radnik_ime: Mapped[str] = mapped_column(String(120))
    naziv: Mapped[str] = mapped_column(String(200))                      # npr. „Udarni odvijač Makita"
    kolicina: Mapped[int] = mapped_column(Integer, default=1)
    datum_zaduzenja: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    slika: Mapped[str | None] = mapped_column(String(300), nullable=True)  # /uploads/… (slika alata)
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    datum_razduzenja: Mapped[date | None] = mapped_column(Date, nullable=True)  # None = još kod radnika
    zaduzio: Mapped[str | None] = mapped_column(String(120), nullable=True)   # tko je upisao zaduženje
    razduzio: Mapped[str | None] = mapped_column(String(120), nullable=True)  # tko je upisao vraćanje
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------------------
# Skladište u 3D + inventura (Toni 04.12.2026.): skladištar sam upisuje regale
# (oznaka, položaj u prostoriji, broj polica) i broji artikle po polici.
# Prostorija „ured + spremište" 4,60 × 12,34 m; x = od zapadnog zida (hodnik),
# z = od sjevernog zida (ured). Polica P1 = najviša (broji se odozgo, Toni 04.12.2026.).
# ---------------------------------------------------------------------------
class SkladisteRegal(Base):
    __tablename__ = "skladiste_regali"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    oznaka: Mapped[str] = mapped_column(String(20), unique=True)    # kako piše na regalu, npr. „R3"
    opis: Mapped[str | None] = mapped_column(String(200), nullable=True)
    x: Mapped[float] = mapped_column(Float, default=1.0)            # središte (m)
    z: Mapped[float] = mapped_column(Float, default=8.0)
    sirina: Mapped[float] = mapped_column(Float, default=1.0)       # dužina regala uz zid (m)
    dubina: Mapped[float] = mapped_column(Float, default=0.5)
    visina: Mapped[float] = mapped_column(Float, default=2.4)
    police: Mapped[int] = mapped_column(Integer, default=5)
    okrenut: Mapped[str] = mapped_column(String(1), default="E")    # prednja strana: E/W/N/S
    vrsta: Mapped[str] = mapped_column(String(10), default="drvo")  # drvo / metal
    izmijenio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    izmijenjeno: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class InventuraStavka(Base):
    """Prebrojeno stanje jednog artikla na jednoj polici (zadnje brojanje vrijedi)."""
    __tablename__ = "inventura"
    __table_args__ = (UniqueConstraint("sifra", "regal_id", "polica", name="uq_inventura_mjesto"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sifra: Mapped[int] = mapped_column(Integer, index=True)          # Apross šifra artikla
    naziv: Mapped[str] = mapped_column(String(300))
    kataloski: Mapped[str | None] = mapped_column(String(100), nullable=True)
    jmj: Mapped[str] = mapped_column(String(20), default="kom")
    regal_id: Mapped[int] = mapped_column(ForeignKey("skladiste_regali.id", ondelete="CASCADE"), index=True)
    polica: Mapped[int] = mapped_column(Integer)
    kolicina: Mapped[float] = mapped_column(Float, default=0)
    upisao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    upisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    regal: Mapped["SkladisteRegal"] = relationship()


# ---------------------------------------------------------------------------
# Specijalni alat — privremeno zaduživanje (WhatsApp prijava Veljka #539, 04.12.2026.)
# ---------------------------------------------------------------------------
class SpecijalniAlat(Base):
    """Stavka popisa specijalnog alata radione (naziv + slika).

    Alat se NE briše nego se makne s popisa (`aktivan=False`), da povijest zaduženja
    ostane čitljiva."""
    __tablename__ = "specijalni_alat"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    naziv: Mapped[str] = mapped_column(String(200))                      # npr. „Izvlakač glavčine"
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    slika: Mapped[str | None] = mapped_column(String(300), nullable=True)  # /uploads/…
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    kreirao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SpecijalniAlatPosudba(Base):
    """Jedno privremeno zaduženje specijalnog alata: tko ga je uzeo i kada, kada je vraćen.

    Vrijeme uzimanja i vraćanja upisuje se SAMO (trenutak klika) — ne unosi se ručno.
    `vraceno` None = alat je još kod radnika."""
    __tablename__ = "specijalni_alat_posudbe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alat_id: Mapped[int] = mapped_column(ForeignKey("specijalni_alat.id"), index=True)
    radnik_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True, index=True)
    radnik_ime: Mapped[str] = mapped_column(String(120))
    uzeto: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    vraceno: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    upisao_uzeto: Mapped[str | None] = mapped_column(String(120), nullable=True)
    upisao_vraceno: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Kad je poslan podsjetnik „vrati alat" pred kraj radnog vremena (Veljko #584) — da ide jednom.
    podsjetnik_poslan: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# Alat radione — svakodnevni alat s evidencijom popravaka (WhatsApp prijava Veljka #720, 11.12.2026.)
# ---------------------------------------------------------------------------
class AlatRadione(Base):
    """Svakodnevni alat radione (naziv + slika), bez zaduživanja po radniku.

    Uz alat se vodi povijest popravaka (`AlatRadionePopravak`). Alat se NE briše nego
    se makne s popisa (`aktivan=False`), da povijest popravaka ostane čitljiva."""
    __tablename__ = "alat_radione"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    naziv: Mapped[str] = mapped_column(String(200))                      # npr. „Kompresor Atlas Copco"
    napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    slika: Mapped[str | None] = mapped_column(String(300), nullable=True)  # /uploads/…
    aktivan: Mapped[bool] = mapped_column(Boolean, default=True)
    kreirao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AlatRadionePopravak(Base):
    """Jedan popravak alata radione: kad je otišao na popravak, što mu je bilo, tko ga
    popravlja i kad je vraćen ispravan. `vraceno` None = alat je još na popravku."""
    __tablename__ = "alat_radione_popravci"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alat_id: Mapped[int] = mapped_column(ForeignKey("alat_radione.id"), index=True)
    poslano: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    opis: Mapped[str] = mapped_column(Text)                                  # što je alatu bilo
    serviser: Mapped[str | None] = mapped_column(String(200), nullable=True)  # tko/gdje popravlja
    vraceno: Mapped[date | None] = mapped_column(Date, nullable=True)
    sto_napravljeno: Mapped[str | None] = mapped_column(Text, nullable=True)  # upiše se kod povrata
    upisao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    zatvorio: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ---------------------------------------------------------------------------
# Poveznica za postavljanje lozinke (Toni 04.12.2026., pristup za Darka Jendriša)
# ---------------------------------------------------------------------------
class PoveznicaLozinke(Base):
    """Jednokratna poveznica na kojoj novi korisnik sam postavi lozinku — lozinka se
    nikad ne šalje porukom. U bazi je samo SHA-256 oznake; vrijedi 48 h."""
    __tablename__ = "poveznice_lozinke"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    korisnik_id: Mapped[int] = mapped_column(ForeignKey("korisnici.id", ondelete="CASCADE"), index=True)
    oznaka_hash: Mapped[str] = mapped_column(String(64), unique=True)
    vrijedi_do: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    iskoristena: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kreirao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kreirano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    korisnik: Mapped["Korisnik"] = relationship()


# ---------------------------------------------------------------------------
# 🛞 Evidencija guma (Toni 08.12.2026., za Florijana — on zaprima i montira gume)
# ---------------------------------------------------------------------------
class Guma(Base):
    """Jedna guma = jedan zapis. `broj` je jedinstveni broj s bočnice (serijski; ako ga nema,
    DOT). Gdje je sada: `status` skladiste | vozilo (gb + pozicija) | protektiranje | otpis."""
    __tablename__ = "gume"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broj: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    dot: Mapped[str | None] = mapped_column(String(40), nullable=True)
    dimenzija: Mapped[str | None] = mapped_column(String(40), nullable=True)   # npr. 385/65 R22.5
    marka: Mapped[str | None] = mapped_column(String(60), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)       # model / šara
    protektirana: Mapped[bool] = mapped_column(Boolean, default=False)
    protektirana_puta: Mapped[int] = mapped_column(Integer, default=0)
    dobavljac: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cijena: Mapped[float | None] = mapped_column(Float, nullable=True)        # EUR bez PDV-a
    datum_primke: Mapped[date | None] = mapped_column(Date, nullable=True)
    primka_id: Mapped[int | None] = mapped_column(ForeignKey("primke.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="skladiste", index=True)
    gb: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    pozicija: Mapped[str | None] = mapped_column(String(10), nullable=True)   # npr. 1L, 2LV, 2DU, R1
    otpis_razlog: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dubina_mm: Mapped[float | None] = mapped_column(Float, nullable=True)     # zadnja izmjerena dubina šare
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    foto: Mapped[str | None] = mapped_column(String(300), nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class GumaDogadaj(Base):
    """Povijest gume: unos, montaža, demontaža, mjerenje šare, protektiranje, otpis, ispravak."""
    __tablename__ = "gume_dogadaji"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    guma_id: Mapped[int] = mapped_column(ForeignKey("gume.id", ondelete="CASCADE"), index=True)
    vrsta: Mapped[str] = mapped_column(String(20))
    gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    pozicija: Mapped[str | None] = mapped_column(String(10), nullable=True)
    km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dubina_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    napomena: Mapped[str | None] = mapped_column(String(300), nullable=True)
    autor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # 18.12.2026. (upis uz vozilo): otkud km (gps | registar | rucno), je li upis prošao bez
    # provjere blizine (voditelj/poslovođa iznimno), te skupina događaja jedne radnje + stanje
    # gume PRIJE nje (JSON kao Text) — za „Poništi" odmah nakon spremanja.
    km_izvor: Mapped[str | None] = mapped_column(String(10), nullable=True)
    bez_provjere: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    radnja: Mapped[str | None] = mapped_column(String(32), nullable=True)
    prije: Mapped[str | None] = mapped_column(Text, nullable=True)


class GumeShema(Base):
    """Raspored osovina vozila za gume, ako se razlikuje od zadanog po vrsti vozila.
    `osovine` = npr. "S,T,T" (S = jednostruka guma, T = udvojene)."""
    __tablename__ = "gume_sheme"

    gb: Mapped[str] = mapped_column(String(40), primary_key=True)
    osovine: Mapped[str] = mapped_column(String(40))
    rezerve: Mapped[int] = mapped_column(Integer, default=1)
    azuriran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class NeizdanoPrijedlog(Base):
    """Prijedlog „kamo je otišla" jedna stavka primke koja visi u „Ušlo, nije izašlo"
    (Toni 14.12.2026.). Skladištar ga potvrdi (✅) ili ispravi (✏️). Vidi neizdano_prijedlozi.py.
    Raspored je Text (JSON string), ne JSON — Postgres DISTINCT (vidi 12.11.)."""
    __tablename__ = "neizdano_prijedlozi"
    __table_args__ = (UniqueConstraint("primka_id", "idx", name="uq_neizdano_prijedlog"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    primka_id: Mapped[int] = mapped_column(Integer, index=True)
    idx: Mapped[int] = mapped_column(Integer)
    vrsta: Mapped[str] = mapped_column(String(20))            # nalog | polica | sumnjivo
    pouzdanost: Mapped[str] = mapped_column(String(10))       # visoka | srednja | niska
    razlog: Mapped[str] = mapped_column(String(40))
    tekst: Mapped[str] = mapped_column(Text)
    tekst_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    raspored: Mapped[str | None] = mapped_column(Text, nullable=True)   # JSON [{gb, kolicina, nalog_id, nalog_broj}]
    # Kandidati „na koje je vozilo / nalog otišlo" (15.12.2026.), JSON [{gb, nalog_id, nalog_broj, bodovi, razlog_hr, razlog_en}]
    kandidati: Mapped[str | None] = mapped_column(Text, nullable=True)
    stanje: Mapped[str] = mapped_column(String(20), default="ceka", index=True)   # ceka | potvrdjeno | ispravljeno
    odluka_vrsta: Mapped[str | None] = mapped_column(String(20), nullable=True)   # što je osoba odlučila
    odluka_gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    odluka_napomena: Mapped[str | None] = mapped_column(Text, nullable=True)
    odlucio_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    odlucio_vrijeme: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Snimka stavke u trenutku odluke (nakon razduženja stavka nestaje s popisa „neizdano").
    artikl_snimka: Mapped[str | None] = mapped_column(String(300), nullable=True)
    iznos_snimka: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Odgovor osobe se provjerava na stvarnim podacima (Toni 14.12.2026.): provjereno | na_provjeri | ne_slaze_se
    provjera: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provjera_hr: Mapped[str | None] = mapped_column(Text, nullable=True)
    provjera_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    odlucio: Mapped["Korisnik | None"] = relationship(foreign_keys=[odlucio_id])


class PraviloNeizdano(Base):
    """Pravilo naučeno iz ispravka (✏️): artikl te šifre ide ovako (npr. uvijek na policu)."""
    __tablename__ = "pravila_neizdano"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sifra: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    vrsta: Mapped[str] = mapped_column(String(20))
    gb: Mapped[str | None] = mapped_column(String(40), nullable=True)
    opis_hr: Mapped[str | None] = mapped_column(Text, nullable=True)
    opis_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Pravilo se NE primjenjuje naslijepo (Toni 14.12.2026.): „provjereno" = podaci (Apross zaliha)
    # potvrđuju odgovor osobe, „na_provjeri" = ne potvrđuju → prijedlog je samo „vjerojatno" s brojkama.
    stanje: Mapped[str] = mapped_column(String(20), default="na_provjeri")
    provjera_hr: Mapped[str | None] = mapped_column(Text, nullable=True)
    provjera_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    kreirao_id: Mapped[int | None] = mapped_column(ForeignKey("korisnici.id"), nullable=True)
    kreiran: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    kreirao: Mapped["Korisnik | None"] = relationship(foreign_keys=[kreirao_id])


class SamoucenjeVerzija(Base):
    """Jedno pokretanje samoučenja prijedloga skladišta (Toni 14.12.2026.): koje su pragove pravila
    isprobali na povijesnim primkama, koliko je poklapanje bilo prije/poslije i je li promjena
    primijenjena ili odbačena (s razlogom). Verzija s `aktivna` = pragovi koji trenutno vrijede;
    bilo koja se može vratiti. JSON polja su Text (Postgres DISTINCT, vidi 12.11.)."""
    __tablename__ = "samoucenje_verzije"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kreirano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    izvor: Mapped[str] = mapped_column(String(20), default="noc")       # noc | rucno | vracanje
    parametri: Mapped[str] = mapped_column(Text)                          # JSON pragova koji vrijede NAKON ovog koraka
    prethodni: Mapped[str | None] = mapped_column(Text, nullable=True)    # JSON pragova prije koraka
    promjene: Mapped[str | None] = mapped_column(Text, nullable=True)     # JSON [{parametar, staro, novo}]
    poklapanje_prije: Mapped[float | None] = mapped_column(Float, nullable=True)
    poklapanje_poslije: Mapped[float | None] = mapped_column(Float, nullable=True)
    uzoraka: Mapped[int] = mapped_column(Integer, default=0)
    uzoraka_odluke: Mapped[int] = mapped_column(Integer, default=0)
    odbaceno_odluka: Mapped[int] = mapped_column(Integer, default=0)      # odgovori koji se ne slažu s podacima
    primijenjeno: Mapped[bool] = mapped_column(Boolean, default=False)
    aktivna: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    razlog_hr: Mapped[str | None] = mapped_column(Text, nullable=True)
    razlog_en: Mapped[str | None] = mapped_column(Text, nullable=True)


# Izdatnica bez cijene (nije s primke ni ručno) → cijena iz popisa / Kocke / primki,
# na svakom spremanju, bez obzira odakle je izdatnica nastala (08.12.2026.).
from sqlalchemy import event as _event  # noqa: E402
from sqlalchemy.orm import Session as _Session  # noqa: E402


@_event.listens_for(_Session, "before_flush")
def _izdatnice_bez_cijene(session, _ctx, _inst):
    from sqlalchemy import inspect as _insp

    def _nova_sifra(o):   # petlja slanja (svakih 5 min) mijenja izdatnice — tad ne računaj ponovno
        a = _insp(o).attrs
        return a.artikl_sifra.history.has_changes() or a.kataloski.history.has_changes()
    prazne = [o for o in session.new if isinstance(o, Izdatnica) and o.cijena is None]
    prazne += [o for o in session.dirty if isinstance(o, Izdatnica) and o.cijena is None and _nova_sifra(o)]
    if not prazne:
        return
    from .izdatnica_cijena import popuni
    with session.no_autoflush:
        for i in prazne:
            try:
                popuni(session, i)
            except Exception:  # noqa: BLE001 — cijena je dodatak, spremanje izdatnice ne smije pasti
                import logging
                logging.getLogger("izdatnica_cijena").exception("cijena izdatnice %s", getattr(i, "id", None))
