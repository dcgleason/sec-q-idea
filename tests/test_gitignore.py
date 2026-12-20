"""Hard rule 3: real prospect/client data never reaches git."""
import shutil
import subprocess

import pytest

from conftest import REPO

IGNORED = ["data/desk.db", "outbox/2026-01-05.md", "outbox/tonight-2026-01-05.md", "exports/prospects.csv",
           ".env", "Connections.csv", "imports/Connections.csv", "sq_desk/leak.csv"]
TRACKED = ["templates/list.csv", "tests/fixtures/Connections_sample.csv", ".env.example",
           "config/settings.yaml", "templates/warm.md"]


@pytest.fixture
def repo(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    shutil.copy(REPO / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def ignored(repo, path):
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=repo).returncode == 0


@pytest.mark.parametrize("path", IGNORED)
def test_private_paths_are_ignored(repo, path):
    assert ignored(repo, path), f"{path} is NOT gitignored"


@pytest.mark.parametrize("path", TRACKED)
def test_safe_paths_are_not_ignored(repo, path):
    assert not ignored(repo, path), f"{path} should be committable"
