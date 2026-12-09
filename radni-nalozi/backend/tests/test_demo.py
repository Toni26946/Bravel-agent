"""Demo portal (prodaja, 07.12.2026.): izmišljeni podaci bez ijednog „Bravel”
i zamjena naziva u tekstovima."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import String, Text, create_engine, select
from sqlalchemy.orm import sessionmaker

from app import demo, models  # noqa: F401 — modeli moraju biti u metapodacima
from app.database import Base


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False)()


def test_brendiraj_mice_bravel():
    for t in ["Bravel d.o.o.", "BRAVEL LOGS", "bravel-logo.png", "Radni nalozi Bravel", "bravel_token"]:
        assert "bravel" not in demo.brendiraj(t).lower(), t


def test_napuni_bez_bravela():
    db = _db()
    broj = demo.napuni(db)
    assert db.get(models.Postavka, "eur_po_normi").vrijednost == "12.50"
    assert broj["Nalog"] >= 50 and broj["Vozilo"] >= 30 and broj["Korisnik"] >= 5
    for tablica in Base.metadata.tables.values():
        stupci = [c for c in tablica.columns if isinstance(c.type, (String, Text))]
        if not stupci:
            continue
        for red in db.execute(select(*stupci)).all():
            for v in red:
                assert not (isinstance(v, str) and "bravel" in v.lower()), (tablica.name, v)
                assert not (isinstance(v, str) and SUMA.search(v)), (tablica.name, v)


# Demo ne smije otkrivati šumarski transport (Toni 08.12.2026.); „šum"/„šumi" (buka) je dopušten.
SUMA = re.compile(r"trupc|trupac|drvn[aeiu]|pilan[aeiu]|šum(a|e|u|sk|ar)|loglift|epsilon|jonsered|palfinger"
                  r"|grajfer|grabilic|dizali|štic|crane|timber", re.I)


def test_brendiraj_mice_sumarstvo():
    for t in ["DIJELOVI DIZALICE 2", "JASTUCI I ŠTICE", "Brzi posmaci jastuka štica", "Škare za dizalice",
              "Vrsta (tegljač/dizalica/šlepa/prikolica)", "CRANE TRUCK", "zeleni dizaličar", "dizalice za trupce",
              "kupci drvna industrija", "pilana", "šumski put", "VOLVO FH 540 + LOGLIFT 251"]:
        assert not SUMA.search(demo.brendiraj(t)), (t, demo.brendiraj(t))
    assert demo.brendiraj("šumi ležaj") == "šumi ležaj"   # buka, ne šuma


def test_brendiraj_interni_sustavi():
    """Naši interni sustavi (Toni 09.12.2026.): Apross → ERP, Mobilisis → GPS; ključevi JSON-a ostaju."""
    assert demo.brendiraj("Pošalji u Apross") == "Pošalji u ERP"
    assert demo.brendiraj("U Aprossu") == "U ERP-u"
    assert demo.brendiraj("Stanje iz Aprossa.") == "Stanje iz ERP-a."
    assert demo.brendiraj("Prikopčano (Mobilisis parova)") == "Prikopčano (GPS parova)"
    assert demo.brendiraj("APROSS — skladišni dokumenti (Zagreb Data)") == "ERP — skladišni dokumenti"
    # ključevi i putanje (mala slova) se ne diraju — inače bi se pokvario JSON
    assert demo.brendiraj('{"apross_broj": 5, "url": "/integracije/aross"}') == '{"apross_broj": 5, "url": "/integracije/aross"}'
    interno = re.compile(r"Apross|APROSS|Mobilisis|fleet2|Zagreb Data")
    for t in ["izApross", "posaljiUApross()", "MOBILISIS GPS", "fleet2 vožnje"]:
        assert not interno.search(demo.brendiraj(t)), (t, demo.brendiraj(t))
