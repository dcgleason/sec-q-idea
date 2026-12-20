import shutil
from pathlib import Path

import pytest

from sq_desk import config, db

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "Connections_sample.csv"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway desk home with the repo's config and templates; no network, no API key."""
    shutil.copytree(REPO / "config", tmp_path / "config")
    shutil.copytree(REPO / "templates", tmp_path / "templates")
    monkeypatch.setenv("SQ_DESK_HOME", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def conn(home):
    return db.connect(home / "data.db")


@pytest.fixture
def cfg(home):
    return config.settings(home)


def make(conn, list_="warm", stage="target", first="Fake", company="Fakeco", **kw):
    return db.add_prospect(conn, first_name=first, last_name=kw.pop("last", f"P{first}"), company=company,
                           list=list_, stage=stage, **kw)
