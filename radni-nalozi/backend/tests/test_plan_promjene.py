"""„Promjene plana danas" ne prikazuju automatske 💡 prijedloge (Toni 01.12.2026.)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import PlanDogadaj


def test_prijedlog_nije_promjena_plana():
    from app.routers.plan import plan
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, autoflush=False)()
    db.add(PlanDogadaj(tip="auto-prijedlog", opis="GB 1: posao → Ana (prijedlog)"))
    db.add(PlanDogadaj(tip="dodjela", opis="GB 2: Ana → Bob"))
    db.commit()
    tekstovi = [p["tekst"] for p in plan(_=None, db=db)["promjene"]]
    assert tekstovi == ["GB 2: Ana → Bob"]
