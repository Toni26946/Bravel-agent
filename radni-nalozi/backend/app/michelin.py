"""🛞 Michelin ugovor za gume po vozilu (GB) — od 08.12.2026. GLAVNI izvor su Radni nalozi.

Toni 08.12.2026.: „Michelin ugovor PREBACI u Radne naloge, ne u Flotu". Ekran je
Vozila → Michelin ugovor (popis, filtar DA/NE, uređivanje DA/NE + broj ugovora + od–do);
Flota OS podatak čita odavde (`GET /api/vozila/michelin`, servisni ključ).
Podaci (167 DA / 86 NE) i dnevnik promjena preneseni su iz Flote jednokratno (`uvezi`).
Vozilo = GB (bez vodećih nula, kao u Floti)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from .models import MichelinPovijest, MichelinUgovor

IZVOR_PRIJENOSA = "Flota OS (prijenos 08.12.2026.)"


def norm_gb(x) -> str:
    s = str(x or "").strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return (s.lstrip("0") or s) if s.isdigit() else s


def _datum(v) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v).strip()[:10])


def _ugovor(v) -> bool | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "da", "true", "yes")


def _tekst(v, n: int) -> str | None:
    s = str(v or "").strip()
    return s[:n] or None


def zapis(m: MichelinUgovor | None) -> dict | None:
    if m is None:
        return None
    return {"ugovor": m.ugovor, "broj": m.broj,
            "od": m.od.isoformat() if m.od else None, "do": m.do.isoformat() if m.do else None,
            "napomena": m.napomena, "autor": m.autor,
            "ts": m.azuriran.isoformat() if m.azuriran else None}


def _usporedivo(z: dict | None) -> dict:
    z = z or {}
    return {k: z.get(k) for k in ("ugovor", "broj", "od", "do", "napomena")}


def mapa(db: Session) -> dict:
    """{GB: {ugovor, broj, od, do, …}} — samo OZNAČENA vozila (ugovor DA ili NE); ključ i s
    vodećom nulom i bez nje nije potreban jer se traži preko `za_gb`."""
    return {m.gb: zapis(m) for m in db.query(MichelinUgovor).all() if m.ugovor is not None}


def za_gb(m: dict, gb: str | None) -> dict | None:
    """Zapis iz `mapa()` za GB u bilo kojem zapisu („045" = „45")."""
    if not gb:
        return None
    return m.get(norm_gb(gb))


def postavi(db: Session, gb: str, ugovor=None, broj=None, od=None, do=None, napomena=None,
            autor: str | None = None, izvor: str = "ekran") -> tuple[dict, bool]:
    """Upiši/ispravi zapis vozila; svaka stvarna promjena ide u povijest. Vraća (zapis, promijenjeno)."""
    g = norm_gb(gb)
    if not g:
        raise ValueError("Garažni broj je obavezan.")
    novo = {"ugovor": _ugovor(ugovor), "broj": _tekst(broj, 60), "od": _datum(od), "do": _datum(do),
            "napomena": _tekst(napomena, 300)}
    if novo["od"] and novo["do"] and novo["do"] < novo["od"]:
        raise ValueError("Datum DO ne smije biti prije datuma OD.")
    m = db.get(MichelinUgovor, g)
    staro = zapis(m)
    novo_z = {**novo, "od": novo["od"].isoformat() if novo["od"] else None,
              "do": novo["do"].isoformat() if novo["do"] else None}
    if staro and _usporedivo(staro) == _usporedivo(novo_z):
        return staro, False
    if m is None:
        m = MichelinUgovor(gb=g)
        db.add(m)
    for k, v in novo.items():
        setattr(m, k, v)
    m.autor = _tekst(autor, 120)
    m.azuriran = datetime.now(timezone.utc)
    db.add(MichelinPovijest(gb=g, autor=_tekst(autor, 120), izvor=izvor,
                            staro=json.dumps(_usporedivo(staro), ensure_ascii=False) if staro else None,
                            novo=json.dumps(_usporedivo(novo_z), ensure_ascii=False)))
    db.commit()
    return zapis(m), True


def povijest(db: Session, gb: str, limit: int = 100) -> list[dict]:
    redovi = (db.query(MichelinPovijest).filter(MichelinPovijest.gb == norm_gb(gb))
              .order_by(MichelinPovijest.kreiran.desc(), MichelinPovijest.id.desc()).limit(limit).all())
    return [{"staro": json.loads(p.staro) if p.staro else None, "novo": json.loads(p.novo) if p.novo else None,
             "autor": p.autor, "izvor": p.izvor, "kreiran": p.kreiran.isoformat() if p.kreiran else None}
            for p in redovi]


def _ts(s) -> datetime:
    try:
        d = datetime.fromisoformat(str(s))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def uvezi(db: Session, zapisi: list[dict], dnevnik: list[dict]) -> dict:
    """Jednokratni prijenos iz Flote. Zapis se upiše SAMO ako ga RN još nema (ono što je već
    upisano u RN-u se ne gazi); povijest iz Flote dodaje se samo za ta vozila i samo jednom
    (vozilo koje već ima povijest iz prijenosa se preskače) — ponovno pokretanje je bezopasno."""
    dodano, preskoceno, pov = 0, 0, 0
    novi: set[str] = set()
    for z in zapisi or []:
        g = norm_gb(z.get("gb"))
        if not g:
            continue
        if db.get(MichelinUgovor, g) is not None:
            preskoceno += 1
            continue
        novo = {"ugovor": _ugovor(z.get("ugovor")), "broj": _tekst(z.get("broj"), 60),
                "od": _datum(z.get("od")), "do": _datum(z.get("do")), "napomena": _tekst(z.get("napomena"), 300)}
        db.add(MichelinUgovor(gb=g, autor=_tekst(z.get("autor"), 120), azuriran=_ts(z.get("ts")), **novo))
        novi.add(g)
        dodano += 1
    db.flush()
    vec = {g for (g,) in db.query(MichelinPovijest.gb).filter(MichelinPovijest.izvor == IZVOR_PRIJENOSA).distinct()}
    for d in sorted(dnevnik or [], key=lambda x: (str(x.get("ts") or ""), x.get("id") or 0)):
        g = norm_gb(d.get("gb"))
        if g not in novi or g in vec:
            continue
        st, nv = d.get("staro"), d.get("novo")
        st = json.loads(st) if isinstance(st, str) and st else st
        nv = json.loads(nv) if isinstance(nv, str) and nv else nv
        db.add(MichelinPovijest(gb=g, autor=_tekst(d.get("autor"), 120), izvor=IZVOR_PRIJENOSA,
                                kreiran=_ts(d.get("ts")),
                                staro=json.dumps(_usporedivo(st), ensure_ascii=False) if st else None,
                                novo=json.dumps(_usporedivo(nv), ensure_ascii=False) if nv else None))
        pov += 1
    db.commit()
    return {"dodano": dodano, "preskoceno": preskoceno, "povijest": pov,
            "da": db.query(MichelinUgovor).filter(MichelinUgovor.ugovor.is_(True)).count(),
            "ne": db.query(MichelinUgovor).filter(MichelinUgovor.ugovor.is_(False)).count()}
