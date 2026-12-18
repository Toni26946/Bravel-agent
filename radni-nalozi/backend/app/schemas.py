"""Pydantic sheme za zahtjeve i odgovore API-ja."""
from __future__ import annotations

from datetime import date, datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer, field_validator, model_serializer, model_validator

from .models import (
    Hitnost,
    Prioritet,
    StatusNaloga,
    StatusPrijave,
    TipFotografije,
    Uloga,
)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @model_serializer(mode="wrap")
    def _oznaci_utc(self, handler):
        """Datumi iz baze su spremljeni u UTC-u, ali SQLite ih vraća bez vremenske
        zone (naivne). Pri serijalizaciji ih označimo UTC-om, da ih preglednik
        prikaže u ispravnoj lokalnoj zoni (inače su pomaknuti za offset)."""
        data = handler(self)
        if isinstance(data, dict):
            for ime, vrijednost in self.__dict__.items():
                if isinstance(vrijednost, datetime) and vrijednost.tzinfo is None and ime in data:
                    data[ime] = vrijednost.replace(tzinfo=timezone.utc).isoformat()
        return data


# --- Auth --------------------------------------------------------------------
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    korisnik: "KorisnikOut"


class PromjenaLozinke(BaseModel):
    stara_lozinka: str
    nova_lozinka: str = Field(min_length=8)


class PrvaLozinka(BaseModel):
    nova_lozinka: str = Field(min_length=8, max_length=128)


class GooglePrijava(BaseModel):
    credential: str = Field(max_length=8192)   # Googleova potpisana potvrda (ID token)


# --- Korisnik ----------------------------------------------------------------
class KorisnikBase(BaseModel):
    ime: str
    korisnicko_ime: str
    uloga: Uloga
    telefon: str | None = None
    funkcija: str | None = None   # slobodan naziv uz ime, npr. "vozač u radioni"


class KorisnikCreate(KorisnikBase):
    # Korisničko ime i lozinka su neobavezni — ako ih nema, server ih generira
    # (korisničko iz imena, lozinka NASUMIČNA i jednokratna). Voditelj upisuje samo ime i „što je".
    korisnicko_ime: str | None = None
    lozinka: str | None = Field(default=None, min_length=8)
    prijavljuje_se: bool | None = None  # serviser (True) ili npr. skladištar (False); default True
    u_evidenciji: bool | None = None    # evidencija radnog vremena; None = po ulozi (samo mehaničar)


class KorisnikUpdate(BaseModel):
    ime: str | None = None
    uloga: Uloga | None = None
    telefon: str | None = None
    funkcija: str | None = None
    moduli: list[str] | None = None
    aktivan: bool | None = None
    prijavljuje_se: bool | None = None
    narucitelj: bool | None = None
    radi_na_nalozima: bool | None = None
    u_evidenciji: bool | None = None   # vodi li se u evidenciji radnog vremena radione
    skupine_poslova: list[str] | None = None   # kućice „što smije raditi" (ključevi iz skupine.py)
    lozinka: str | None = Field(default=None, min_length=8)
    # Gmail adresa za prijavu preko Googlea; "" = makni. Namjerno je NEMA u KorisnikOut (popis
    # korisnika vide i druge uloge) — čita se zasebno, samo voditelj: GET /korisnici/google.
    google_email: str | None = Field(default=None, max_length=200)


class KorisnikOut(ORM):
    id: int
    ime: str
    korisnicko_ime: str
    uloga: Uloga
    telefon: str | None = None
    funkcija: str | None = None
    moduli: list[str] | None = None
    aktivan: bool
    prijavljuje_se: bool = True
    narucitelj: bool = False
    radi_na_nalozima: bool | None = False   # None = stari redak prije migracije → kao False
    u_evidenciji: bool | None = None        # vodi li se u evidenciji radnog vremena radione
    skupine_poslova: str | None = None      # "motor,podvozje" — None = nije postavljeno
    odsutnost_vrsta: str | None = None   # 'godisnji' | 'bolovanje'
    odsutnost_od: date | None = None
    odsutnost_do: date | None = None
    jezik: str | None = None             # jezik aplikacije (obavijesti na tom jeziku)
    mora_promijeniti_lozinku: bool | None = False   # privremena lozinka → prvo postavi svoju

    @computed_field
    @property
    def ai_poslovodja(self) -> bool:
        """Vidi li ovaj korisnik AI Poslovođu (samo vlasnik; prazno = voditelj)."""
        from .config import settings
        ov = (settings.ai_poslovodja_user or "").strip().lower()
        ime = (self.korisnicko_ime or "").strip().lower()
        if ov:
            return ime == ov
        return self.uloga == Uloga.voditelj

    @computed_field
    @property
    def imenik(self) -> bool:
        """Vidi li ovaj korisnik imenik telefona (vlasnik ILI dodijeljen modul '/imenik')."""
        if self.ai_poslovodja:
            return True
        return isinstance(self.moduli, list) and "/imenik" in self.moduli


class OdsutnostUpdate(BaseModel):
    vrsta: str | None = None  # 'godisnji' | 'bolovanje'; None/'dostupan' briše odsutnost
    od: date | None = None
    do: date | None = None


class KorisnikKreiran(KorisnikOut):
    # Privremena lozinka novog računa — vraća se SAMO jednom, odmah nakon kreiranja
    # (None kad je voditelj lozinku upisao sam).
    pocetna_lozinka: str | None = None


class KorisnikUvoz(BaseModel):
    tekst: str  # imena, jedno po retku
    uloga: Uloga = Uloga.radnik


class KorisnikUvozStavka(BaseModel):
    ime: str
    korisnicko_ime: str
    lozinka: str   # privremena, SVAKOME DRUGA — korisnik je mijenja pri prvoj prijavi


class KorisnikUvozRezultat(BaseModel):
    dodano: int
    preskoceno: int
    ukupno: int
    korisnici: list[KorisnikUvozStavka] = []


# --- Vozilo ------------------------------------------------------------------
class VoziloBase(BaseModel):
    gb: str
    registracija: str | None = None
    marka: str | None = None
    model: str | None = None


class VoziloCreate(VoziloBase):
    pass


class VoziloUvoz(BaseModel):
    tekst: str  # zalijepljeni popis: GB[,reg[,marka]] po retku (tab/zarez/točka-zarez)


class VoziloUvozRezultat(BaseModel):
    dodano: int
    preskoceno: int
    ukupno: int


class VoziloUpdate(BaseModel):
    gb: str | None = None
    registracija: str | None = None
    marka: str | None = None
    model: str | None = None
    aktivan: bool | None = None


class VoziloOut(ORM):
    id: int
    gb: str
    registracija: str | None = None
    marka: str | None = None
    model: str | None = None
    slika: str | None = None
    aktivan: bool


# --- Matični popis vozila (registar sa statusom) ----------------------------
class RegistarVozilaOut(ORM):
    gb: str
    registracija: str | None = None
    tip: str | None = None
    kategorija: str | None = None
    status: str
    napomena: str | None = None
    rucno: bool = False
    mobilisis_status: str | None = None
    km_trenutni: int | None = None        # zadnji poznati brojčanik (iz Mobilisisa)
    km_azuriran: date | None = None       # datum tog očitanja
    lokacija: str | None = None
    spreman_od: date | None = None
    # Matični podaci (ručni unos / uvoz)
    vrsta: str | None = None
    vozilo: str | None = None
    prva_registracija: str | None = None
    firma: str | None = None
    iznos_registracije: str | None = None
    norma: str | None = None
    broj_sasije: str | None = None
    opis: str | None = None
    azuriran: datetime | None = None
    # Periodične provjere (kartica „Pregledi vozila").
    periodicki_datum: date | None = None
    periodicki_int: int | None = None
    taho_datum: date | None = None
    taho_int: int | None = None
    pp_datum: date | None = None
    pp_int: int | None = None
    registracija_istek: date | None = None
    periodicki_do: date | None = None
    taho_do: date | None = None
    pp_do: date | None = None
    vozac: str | None = None
    # Poveznica na aktivan nalog (ako je vozilo trenutno u radu) — puni router.
    nalog_id: int | None = None
    broj: str | None = None
    # Izvedeno „u radionici": ručni/Mobilisis status u_radionici ILI (GPS u krugu
    # radione I ima otvoren nalog). Puni router.
    u_radionici: bool = False
    # Michelin ugovor za gume (iz Flota OS-a, po GB-u): {ugovor: bool|None, broj, od, do}.
    michelin: dict | None = None


class ParkingOut(ORM):
    id: int
    naziv: str


class DogadajCreate(BaseModel):
    prikolica_gb: str
    vrsta: str                       # 'prikaceno' | 'otkaceno'
    kamion_gb: str | None = None
    vozac: str | None = None
    lokacija: str | None = None
    napomena: str | None = None


class DogadajOut(ORM):
    id: int
    prikolica_gb: str
    kamion_gb: str | None = None
    vozac: str | None = None
    vrsta: str
    lokacija: str | None = None
    napomena: str | None = None
    vrijeme: datetime | None = None


class ServisUvozStavka(BaseModel):
    gb: str
    datum: date


class ServisUpdate(BaseModel):
    servis_zadnji: date | None = None
    # Servisni interval: km do idućeg servisa i/ili broj mjeseci (zadano 12).
    servis_prag_km: int | None = Field(default=None, ge=1000, le=500000)
    servis_int_mj: int | None = Field(default=None, ge=1, le=60)


class PregledUpdate(BaseModel):
    periodicki_datum: date | None = None
    periodicki_int: int | None = None
    taho_datum: date | None = None
    taho_int: int | None = None
    pp_datum: date | None = None
    pp_int: int | None = None
    registracija_istek: date | None = None
    periodicki_do: date | None = None
    taho_do: date | None = None
    pp_do: date | None = None
    vozac: str | None = None


class PovijestPregledaOut(BaseModel):
    """Jedna promjena datuma na kartici Pregledi vozila (vidi models.PovijestPregleda)."""
    polje: str
    staro: str | None = None
    novo: str | None = None
    izvor: str | None = None
    korisnik: str | None = None
    kreiran: datetime


class ServisKmUvozStavka(BaseModel):
    gb: str
    km_trenutni: int | None = None
    km_azuriran: date | None = None
    servis_km: int | None = None


class ParkingCreate(BaseModel):
    naziv: str


class OdjavaUpdate(BaseModel):
    odjavljeno: bool = True


class RegistarStatusUpdate(BaseModel):
    # status = None + rucno=False → vrati na Mobilisis prijedlog (poništi ručno).
    status: str | None = None
    napomena: str | None = None
    lokacija: str | None = None
    rucno: bool = True


class RegistarPodaciUpdate(BaseModel):
    """Uređivanje matičnih podataka o vozilu (ne dira status). Samo poslana polja."""
    registracija: str | None = None
    vrsta: str | None = None
    vozilo: str | None = None
    tip: str | None = None
    kategorija: str | None = None
    prva_registracija: str | None = None
    firma: str | None = None
    iznos_registracije: str | None = None
    norma: str | None = None
    broj_sasije: str | None = None
    opis: str | None = None


class RegistarUvozRezultat(BaseModel):
    dodano: int
    azurirano: int
    ukupno: int


# --- Fotografija -------------------------------------------------------------
class FotografijaOut(ORM):
    id: int
    putanja: str
    tip: TipFotografije
    opis: str | None = None
    postavio_id: int | None = None
    kreiran: datetime


# --- Prijava -----------------------------------------------------------------
class PrijavaCreate(BaseModel):
    vozilo_id: int
    opis: str
    hitnost: Hitnost = Hitnost.srednja


class PrijavaStatusUpdate(BaseModel):
    status: StatusPrijave


class PrijavaOut(ORM):
    id: int
    vozilo: VoziloOut
    prijavio: KorisnikOut
    opis: str
    hitnost: Hitnost
    status: StatusPrijave
    nalog_id: int | None = None
    kreirana: datetime
    fotografije: list[FotografijaOut] = []


# --- Radni sati / dijelovi ---------------------------------------------------
class RadniSatCreate(BaseModel):
    opis: str | None = None
    sati: float = Field(gt=0)
    datum: date | None = None


class RadniSatOut(ORM):
    id: int
    radnik: KorisnikOut
    opis: str | None = None
    sati: float
    datum: date


class DioCreate(BaseModel):
    naziv: str
    kolicina: float = 1
    jedinica: str = "kom"
    cijena: float | None = None


class DioOut(ORM):
    id: int
    naziv: str
    kolicina: float
    jedinica: str
    cijena: float | None = None


class PovijestOut(ORM):
    id: int
    stari_status: str | None = None
    novi_status: str
    napomena: str | None = None
    promijenio: KorisnikOut
    kreiran: datetime


# --- Nalog -------------------------------------------------------------------
# --- Operacije i zadaci ------------------------------------------------------
class ZadatakRadnikVrijemeOut(ORM):
    """Izmjereno vrijeme jednog radnika na zadatku (za prikaz 'tko je koliko radio')."""
    radnik_id: int
    radnik: KorisnikOut | None = None
    utroseno_sek: int = 0
    zapoceto: datetime | None = None   # ako je postavljeno → radnik trenutno mjeri

    @field_serializer("zapoceto")
    def _utc_iso(self, v: datetime | None):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()


class ZadatakOut(ORM):
    id: int
    opis: str
    gotovo: bool
    zaduzeni: KorisnikOut | None = None  # zastarjelo — zadržano radi kompatibilnosti
    radnici: list[KorisnikOut] = []
    zapoceto: datetime | None = None
    zavrseno: datetime | None = None
    zavrsio: KorisnikOut | None = None   # tko je kliknuo gotovo
    utroseno_sek: int = 0
    # Razrada vremena po radniku (tko je koliko radio na ovom zadatku).
    vremena: list[ZadatakRadnikVrijemeOut] = []
    # 📺 Upute iz videa: None | obrada | gotovo | greska
    video_status: str | None = None

    # SQLite vraća naivne datume (spremljene u UTC-u); označi ih kao UTC da ih
    # preglednik ispravno protumači (inače se živo brojanje vremena pomakne za
    # vremensku zonu).
    @field_serializer("zapoceto", "zavrseno")
    def _utc_iso(self, v: datetime | None):
        if v is None:
            return None
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()


class OperacijaOut(ORM):
    id: int
    kategorija: str
    zadaci: list[ZadatakOut] = []


class OperacijaUpdate(BaseModel):
    kategorija: str | None = None


class ZadatakUnos(BaseModel):
    opis: str
    zaduzeni_id: int | None = None


class OperacijaCreate(BaseModel):
    kategorija: str
    # može biti popis opisa (string) ili objekata {opis, zaduzeni_id}
    zadaci: list[ZadatakUnos | str] = []
    # Radnik odabran kod kreiranja naloga (WhatsApp #513) — dodjela kao u Planu:
    # BEZ pokretanja mjerača i bez odjave s drugih operacija.
    radnik_id: int | None = None


class ZadatakDodaj(BaseModel):
    opis: str
    zaduzeni_id: int | None = None


class ZadatakUpdate(BaseModel):
    opis: str | None = None
    gotovo: bool | None = None
    zaduzeni_id: int | None = None  # zastarjelo — koristi radnici_ids
    radnici_ids: list[int] | None = None


class ZadatakMjerac(BaseModel):
    akcija: str  # "start" (pokreni mjerač) ili "stop" (zaustavi/pauziraj)


class GlasovniZahtjev(BaseModel):
    tekst: str
    kategorije: list[str] = []
    voditelji: list[str] = []
    vozaci: list[str] = []
    radnici: list[str] = []


class GlasovniZadatak(BaseModel):
    opis: str
    radnik: str | None = None


class GlasovnaOperacija(BaseModel):
    kategorija: str
    zadaci: list[GlasovniZadatak] = []


class GlasovniOdgovor(BaseModel):
    vozilo_gb: str | None = None
    voditelj: str | None = None
    vozac: str | None = None
    operacije: list[GlasovnaOperacija] = []


class NalogCreate(BaseModel):
    vozilo_id: int
    voditelj_id: int
    vozac_id: int | None = None
    naslov: str | None = None
    opis: str | None = None
    prioritet: Prioritet = Prioritet.srednji
    rok: date | None = None
    prijava_id: int | None = None
    radnici_ids: list[int] = []
    operacije: list[OperacijaCreate] = []


class NalogUpdate(BaseModel):
    naslov: str | None = None
    opis: str | None = None
    prioritet: Prioritet | None = None
    rok: date | None = None


class NalogStatusUpdate(BaseModel):
    status: StatusNaloga
    napomena: str | None = None


class DodjelaUpdate(BaseModel):
    radnici_ids: list[int]


class ParkingLokacijaUpdate(BaseModel):
    lokacija: str


class NalogListItem(ORM):
    id: int
    broj: str
    naslov: str
    prioritet: Prioritet
    status: StatusNaloga
    rok: date | None = None
    vozilo: VoziloOut
    vozac: KorisnikOut | None = None
    voditelj: KorisnikOut | None = None
    dodijeljeni: list[KorisnikOut] = []
    kreiran: datetime
    zatvoren: datetime | None = None
    parking_obavijest_poslano: datetime | None = None
    parking_zadnji_podsjetnik: date | None = None
    parking_otvoreno: datetime | None = None
    parking_rijeseno: datetime | None = None
    parking_lokacija: str | None = None
    valjci: datetime | None = None
    # ⚠ spori nalog (#760): zadnji zapis rada i procjena (None = sve u redu / nije aktivan)
    zadnja_aktivnost: datetime | None = None
    sporo: dict | None = None


class NalogOut(ORM):
    id: int
    broj: str
    naslov: str
    opis: str | None = None
    prioritet: Prioritet
    status: StatusNaloga
    rok: date | None = None
    vozilo: VoziloOut
    kreirao: KorisnikOut
    vozac: KorisnikOut | None = None
    voditelj: KorisnikOut | None = None
    prijava_id: int | None = None
    operacije: list[OperacijaOut] = []
    dodijeljeni: list[KorisnikOut] = []
    radni_sati: list[RadniSatOut] = []
    dijelovi: list[DioOut] = []
    fotografije: list[FotografijaOut] = []
    povijest: list[PovijestOut] = []
    kreiran: datetime
    azuriran: datetime
    zatvoren: datetime | None = None
    parking_obavijest_poslano: datetime | None = None
    parking_otvoreno: datetime | None = None
    parking_rijeseno: datetime | None = None
    parking_lokacija: str | None = None
    valjci: datetime | None = None


class NalogCreateOut(BaseModel):
    nalog: NalogOut
    spojeno: bool = False  # True ako je unos spojen u postojeći aktivni nalog


# --- Šteta -------------------------------------------------------------------
class StetaStavka(BaseModel):
    naziv: str
    cijena: float = 0


class StetaProcjenaZahtjev(BaseModel):
    opis: str
    vozilo_id: int | None = None


class StetaProcjenaOdgovor(BaseModel):
    procjena: float = 0
    stavke: list[StetaStavka] = []
    obrazlozenje: str | None = None


class StetaGlasovniZahtjev(BaseModel):
    tekst: str
    vozaci: list[str] = []


class StetaGlasovniOdgovor(BaseModel):
    vozilo_gb: str | None = None
    vozac: str | None = None
    opis: str = ""


class StetaCreate(BaseModel):
    opis: str
    vozilo_id: int | None = None
    vozac_id: int | None = None
    procjena: float = 0
    obrazlozenje: str | None = None
    stavke: list[StetaStavka] = []


class StetaUpdate(BaseModel):
    opis: str | None = None
    vozilo_id: int | None = None
    vozac_id: int | None = None
    procjena: float | None = None
    obrazlozenje: str | None = None
    stavke: list[StetaStavka] | None = None


class StetaOut(ORM):
    id: int
    vozilo: VoziloOut | None = None
    vozac: KorisnikOut | None = None
    opis: str
    procjena: float
    obrazlozenje: str | None = None
    stavke: list[StetaStavka] | None = None
    kreirao: KorisnikOut
    kreiran: datetime
    fotografije: list[FotografijaOut] = []


# --- Primka robe (otpremnica dobavljača) -------------------------------------
class Razduzenje(BaseModel):
    gb: str                      # garažni broj vozila na koje je dio otišao
    kolicina: float = 1
    nalog_id: int | None = None      # razduženo na nalogu (izdatnica)
    izdatnica_id: int | None = None
    sa_skladista: bool = False       # dio je bio na skladištu (nije naručen za taj GB)
    bez_naloga: bool = False         # izdatnica vezana samo uz GB — čeka ručno slanje u Apross


class RazduzenjeIn(BaseModel):
    gb: str = ""
    kolicina: float = 1
    # Tip izdatnice: dijelovi | osnovno (Toni 17.12.2026.). Osnovno sredstvo bez upisanog GB-a ide
    # na zadano mjesto troška radione.
    tip: str | None = None


class IzdatnicaBezNalogaIn(BaseModel):
    tip: str | None = None
    gb: str | None = None


class IzdatniceSlanjeIn(BaseModel):
    ids: list[int] = []


class ZaVozilo(BaseModel):
    """Za koga je dio naručen: vozilo (GB — kamion, priključno, malo auto) ILI skladište (zaliha)."""
    gb: str | None = None
    skladiste: bool = False
    kolicina: float = 1
    narudzba_id: int | None = None   # dio stigao po narudžbi (kartica Naručeni dijelovi) — 02.12.2026.

    @field_validator("gb", mode="before")
    @classmethod
    def _gb_cisto(cls, v):
        s = str(v or "").strip().upper()
        return s or None


def ocisti_za(lista) -> list[dict]:
    """Normalizira raspored „za vozilo": makne prazne retke, GB velikim slovima."""
    out: list[dict] = []
    for x in (lista or []):
        z = ZaVozilo.model_validate(x)
        if (z.gb or z.skladiste) and z.kolicina and z.kolicina > 0:
            red = {"gb": None if z.skladiste else z.gb, "skladiste": z.skladiste, "kolicina": z.kolicina}
            if z.narudzba_id:
                red["narudzba_id"] = z.narudzba_id
            out.append(red)
    return out


class PrimkaStavka(BaseModel):
    artikl: str
    sifra: int | None = None            # Apross šifra artikla (upiše se pri slanju u Apross ili ručno)
    kolicina: float = 1
    jedinica: str = "kom"
    cijena: float | None = None         # jedinična cijena NAKON rabata — ona ide u skladište i Apross
    # Rabat dobavljača (Akshay #866, Toni 15.12.2026. „može"): % popusta s otpremnice i cijena
    # PRIJE rabata. Kad je rabat upisan, `cijena` = cijena_bez_rabata × (1 − rabat/100).
    rabat: float | None = None
    cijena_bez_rabata: float | None = None
    narucio_id: int | None = None       # poslovođa koji je naručio TAJ dio
    # Za koje vozilo / skladište je dio naručen, s količinom — npr. 4 akumulatora:
    # [{gb:"174",kolicina:2},{gb:"P12",kolicina:1},{skladiste:true,kolicina:1}] (01.12.2026.)
    za: list[ZaVozilo] = []
    za_gb: str | None = None            # ZASTARJELO (prva verzija, samo jedan GB) → prebacuje se u `za`
    razduzenja: list[Razduzenje] = []   # kamo je dio otišao (GB + količina)
    # Osnovno sredstvo (Toni 17.12.2026.): stavka se izdaje u Aprossu, ne na radni nalog —
    # ne broji se u „Ušlo, nije izašlo", prijedloge ni podsjetnik i ne nudi se na nalogu.
    os: bool = False

    @field_validator("za_gb", mode="before")
    @classmethod
    def _gb_cisto(cls, v):
        s = str(v or "").strip().upper()
        return s or None

    @field_validator("sifra", mode="before")
    @classmethod
    def _sifra_broj(cls, v):
        if v in (None, ""):
            return None
        try:
            return int(str(v).strip())
        except ValueError:
            return None

    @field_validator("rabat", "cijena_bez_rabata", mode="before")
    @classmethod
    def _broj_ili_none(cls, v):
        if v in (None, ""):
            return None
        try:
            return float(str(v).replace(",", "."))
        except ValueError:
            return None

    @model_validator(mode="after")
    def _cijena_nakon_rabata(self):
        # Rabat izvan 0–100 % ili 0 % = nema rabata (cijena ostaje kakva je).
        if self.rabat is None or not (0 < self.rabat < 100):
            self.rabat = None
            self.cijena_bez_rabata = None
            return self
        if self.cijena_bez_rabata is None:
            self.cijena_bez_rabata = self.cijena   # stari/AI zapis: upisana cijena je cijena prije rabata
        if self.cijena_bez_rabata is not None:
            self.cijena = round(self.cijena_bez_rabata * (1 - self.rabat / 100), 4)
        return self

    @model_validator(mode="after")
    def _za_iz_starog(self):
        # stari zapis s jednim GB-om → raspored na cijelu količinu
        if not self.za and self.za_gb:
            self.za = [ZaVozilo(gb=self.za_gb, kolicina=self.kolicina or 1)]
        self.za_gb = None
        self.za = [z for z in self.za if (z.gb or z.skladiste) and z.kolicina > 0]
        for z in self.za:
            if z.skladiste:
                z.gb = None
        return self


class StranicaOtpremnice(BaseModel):
    """Odgovor na upload jedne stranice otpremnice."""
    foto: str
    sirina: int | None = None    # px — da ekran upozori na premalu sliku (AI je ne pročita)
    visina: int | None = None


class OtpremnicaZahtjev(BaseModel):
    """Zahtjev za AI čitanje: putanje već uploadanih stranica otpremnice."""
    fotke: list[str] = []


class OtpremnicaProcitana(BaseModel):
    """Rezultat AI čitanja otpremnice (prijedlog za uređivanje)."""
    dobavljac: str | None = None          # točan Apross naziv kad je partner pronađen
    dobavljac_sifra: int | None = None    # Apross šifra partnera (None = nije pronađen)
    dobavljac_procitano: str | None = None   # kako je AI pročitao (za podsjetnik pri odabiru)
    broj_otpremnice: str | None = None
    datum: date | None = None
    stavke: list[PrimkaStavka] = []
    ai: bool = False  # je li AI stvarno obradio slike (False = AI nije dostupan)
    stranica_ukupno: int | None = None      # koliko je stranica poslano na čitanje
    stranica_procitano: int | None = None   # koliko ih je pročitano CIJELO
    upozorenje: str | None = None           # „Pročitano X od Y stranica…" kad nešto fali


class PrimkaCreate(BaseModel):
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    broj_otpremnice: str | None = None
    datum: date | None = None
    napomena: str | None = None
    foto: str | None = None               # zastarjelo: prva stranica (kompatibilnost)
    fotografije: list[str] = []           # sve stranice otpremnice
    stavke: list[PrimkaStavka] = []
    dupli: bool = False                   # svjesno spremi otpremnicu s brojem koji već postoji


class PrimkaUpdate(BaseModel):
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    broj_otpremnice: str | None = None
    datum: date | None = None
    napomena: str | None = None
    stavke: list[PrimkaStavka] | None = None


class PrimkaOut(ORM):
    id: int
    dobavljac: str | None = None
    dobavljac_sifra: int | None = None
    broj_otpremnice: str | None = None
    datum: date | None = None
    napomena: str | None = None
    foto_putanja: str | None = None
    fotografije: list[str] | None = None
    stavke: list[PrimkaStavka] | None = None
    apross_broj: int | None = None
    je_storno: bool = False
    izuzeta: bool = False   # primka osobe čije se primke ne uzimaju u obzir (kvačica na popisima)
    storno_obradjen: datetime | None = None
    kreirao: KorisnikOut | None = None
    kreiran: datetime


# --- Povijest zamjene dijelova -----------------------------------------------
class ZamjenaDijelaCreate(BaseModel):
    naziv: str
    razlog: str | None = None
    datum: date | None = None
    kilometraza: int | None = None
    nalog_id: int | None = None


class ZamjenaDijelaOut(ORM):
    id: int
    naziv: str
    razlog: str | None = None
    datum: date
    kilometraza: int | None = None
    nalog_id: int | None = None
    promijenio: KorisnikOut
    kreiran: datetime


# S podatkom o vozilu — za globalnu pretragu kroz sve kamione.
class ZamjenaDijelaSVozilom(ZamjenaDijelaOut):
    vozilo: VoziloOut


# --- Servisna povijest (uvezena evidencija) ----------------------------------
class PovijestRadaOut(ORM):
    id: int
    nalog_id: int | None = None   # nalog iz kojeg je zapis (klik u servisnoj povijesti otvara nalog, #674)
    datum: date
    radnik: str | None = None
    operacija: str | None = None
    opis: str | None = None
    minute: int | None = None


# --- Zaduženje kamiona/prikolice (primopredajni obrazac) ---------------------
class ZaduzenjeStavka(BaseModel):
    br: int | str | None = None
    grupa: str = "kamion"                 # 'kamion' | 'prikolica'
    oprema: str
    kom: int = 1                          # propisana količina iz obrasca
    stanje: str = ""                      # '' (neprovjereno) | 'da' (+) | 'ne' (-)
    kolicina: int | None = None           # stvarno predana količina (opcionalno)
    napomena: str | None = None
    # Razduženje: što je bilo PREDANO kod zaduženja (snimka); stanje/količina gore = VRAĆENO
    predano_stanje: str | None = None
    predano_kolicina: int | None = None


class ZaduzenjeStavkaGrupa(BaseModel):
    kamion: list[ZaduzenjeStavka] = []
    prikolica: list[ZaduzenjeStavka] = []


class ZaduzenjeCreate(BaseModel):
    kamion_registracija: str | None = None
    kamion_gb: str | None = None
    prikolica_registracija: str | None = None
    prikolica_gb: str | None = None
    vozac: str | None = None
    datum: date | None = None
    odradio: str | None = None
    predao: str | None = None
    preuzeo: str | None = None
    napomena: str | None = None
    status: str | None = None             # default 'u_tijeku'
    vrsta: str | None = None              # 'zaduzenje' (zadano) | 'razduzenje'
    stavke: list[ZaduzenjeStavka] | None = None  # ako se izostavi, uzima se predložak


class ZaduzenjeUpdate(BaseModel):
    kamion_registracija: str | None = None
    kamion_gb: str | None = None
    prikolica_registracija: str | None = None
    prikolica_gb: str | None = None
    vozac: str | None = None
    datum: date | None = None
    odradio: str | None = None
    predao: str | None = None
    preuzeo: str | None = None
    napomena: str | None = None
    status: str | None = None
    stavke: list[ZaduzenjeStavka] | None = None


class ZaduzenjeListItem(ORM):
    id: int
    kamion_registracija: str | None = None
    prikolica_registracija: str | None = None
    vozac: str | None = None
    datum: date | None = None
    preuzeo: str | None = None
    status: str
    vrsta: str | None = "zaduzenje"
    zaduzenje_id: int | None = None
    kreiran: datetime


class ZaduzenjeOut(ORM):
    id: int
    kamion_registracija: str | None = None
    kamion_gb: str | None = None
    prikolica_registracija: str | None = None
    prikolica_gb: str | None = None
    vozac: str | None = None
    datum: date | None = None
    odradio: str | None = None
    predao: str | None = None
    preuzeo: str | None = None
    napomena: str | None = None
    status: str
    vrsta: str | None = "zaduzenje"
    zaduzenje_id: int | None = None       # razduženje → izvorno zaduženje
    razduzenje_id: int | None = None      # zaduženje → njegovo razduženje (ako postoji)
    stavke: list[ZaduzenjeStavka] = []
    kreiran: datetime
    azuriran: datetime


# --- Vozači (šifrarnik) ------------------------------------------------------
class VozacOut(ORM):
    id: int
    ime: str
    sektor: str | None = None
    telefon: str | None = None
    aktivan: bool = True


class VozacCreate(BaseModel):
    ime: str
    sektor: str | None = None
    telefon: str | None = None


class VozacUpdate(BaseModel):
    ime: str | None = None
    sektor: str | None = None
    telefon: str | None = None
    aktivan: bool | None = None


# --- AI Poslovođa: norme, postavke, učinak -----------------------------------
class NormaOut(ORM):
    id: int
    kategorija: str
    norma_min: int
    medijan_min: int | None = None
    p60_min: int | None = None
    broj_uzoraka: int = 0
    rucno: bool = False
    cijena_eur: float = 0  # predložena cijena posla = norma_min × (€/norma-sat)/60


class NormaUpdate(BaseModel):
    norma_min: int | None = Field(default=None, ge=0)
    rucno: bool | None = None  # False = vrati na izračunatu (medijan)


class PostavkeOut(BaseModel):
    eur_po_normi: float = 0
    osnovica: float = 0
    shadow: bool = True


class PostavkeUpdate(BaseModel):
    eur_po_normi: float | None = Field(default=None, ge=0)
    osnovica: float | None = Field(default=None, ge=0)
    shadow: bool | None = None


class UcinakRedak(BaseModel):
    radnik: str
    broj_poslova: int
    norma_min: int
    norma_sati: float
    procijenjena_zarada: float


class UcinakOut(BaseModel):
    od: date
    do: date
    dana: int
    eur_po_normi: float
    shadow: bool
    bez_norme: int  # broj zapisa čija kategorija nema normu (nije uračunato)
    redovi: list[UcinakRedak] = []


# --- Push --------------------------------------------------------------------
class PushSubscription(BaseModel):
    subscription: dict


# --- Evidencija radnog vremena ----------------------------------------------
class EvidencijaUnos(BaseModel):
    korisnik_id: int
    datum: date
    od: str | None = None
    do: str | None = None
    teren: float | None = None
    kod: str | None = None            # GO | BO | PD | OD | "" (prazno = makni)
    napomena: str | None = None


class EvidencijaDan(BaseModel):
    datum: date
    od: str | None = None
    do: str | None = None
    redovni: float = 0
    prekovremeni: float = 0
    teren: float = 0
    kod: str | None = None
    napomena: str | None = None


class EvidencijaRadnik(BaseModel):
    korisnik_id: int
    ime: str
    uloga: str
    funkcija: str | None = None   # npr. "vozač u radioni"
    # Zbirne vrijednosti za mjesec
    redovno: float = 0
    prekovremeni: float = 0
    teren: float = 0
    radni_dani: int = 0
    prekovremeni_2h: int = 0   # broj dana s prekovremenim ≥ 2 h
    go: int = 0
    bo: int = 0
    pd: int = 0
    ukupno_redovnih: float = 0
    dani: dict[str, EvidencijaDan] = {}   # ključ = "YYYY-MM-DD"


class EvidencijaMjesec(BaseModel):
    godina: int
    mjesec: int
    dana_u_mjesecu: int
    radnici: list[EvidencijaRadnik] = []


class PrivatnoUzimanjeCreate(BaseModel):
    korisnik_id: int
    godina: int = Field(ge=2000, le=2100)
    mjesec: int = Field(ge=1, le=12)
    opis: str | None = None
    iznos: float


class PrivatnoUzimanjeOut(ORM):
    id: int
    korisnik_id: int
    ime: str | None = None
    godina: int
    mjesec: int
    opis: str | None = None
    iznos: float


Token.model_rebuild()
