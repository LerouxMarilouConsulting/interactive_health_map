"""Scripts shell du dépôt : conventions de nommage et calcul de version."""
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def run(script: str, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([str(SCRIPTS / script), *args], input=stdin, capture_output=True, text=True)


@pytest.mark.parametrize("message", [
    "FEAT: export PDF", "FIX: seuil APL", "DOCS: guide", "TEST: cache", "REFACTOR: scoring",
    "PERF: index", "CHORE: dépendances", "FEAT: titre\n\ncorps libre", "Merge branch 'main'",
    'Revert "FEAT: export PDF"',
])
def test_valid_commit_messages(message):
    assert run("check-names.sh", "commit", message).returncode == 0


@pytest.mark.parametrize("message", ["Ajoute un export", "feat: export", "FEAT:export", "FEAT: ", "STYLE: x", "XFEAT: x"])
def test_invalid_commit_messages(message):
    result = run("check-names.sh", "commit", message)
    assert result.returncode == 1 and "refusé" in result.stderr


@pytest.mark.parametrize("branch,ok", [
    ("main", True), ("feat/export-pdf", True), ("fix/seuil", True), ("chore/ci", True),
    ("export-pdf", False), ("FEAT/export", False), ("feat/Export PDF", False), ("feat/", False), ("style/x", False),
])
def test_branch_names(branch, ok):
    assert (run("check-names.sh", "branch", branch).returncode == 0) is ok


@pytest.mark.parametrize("subjects,latest,expected", [
    (["FEAT: a"], "v1.2.3", "v1.3.0"),
    (["FIX: a"], "v1.2.3", "v1.2.4"),
    (["PERF: a"], "v1.2.3", "v1.2.4"),
    (['Revert "FEAT: a"'], "v1.2.3", "v1.2.4"),
    # Le niveau le plus élevé l'emporte, quel que soit l'ordre.
    (["FIX: a", "FEAT: b", "DOCS: c"], "v1.2.3", "v1.3.0"),
    (["FEAT: b", "FIX: a"], "v1.9.9", "v1.10.0"),
    # Rien à publier.
    (["DOCS: a", "TEST: b", "REFACTOR: c", "CHORE: d"], "v1.2.3", ""),
    ([], "v1.2.3", ""),
    # Première version.
    (["Commit initial", "FEAT: a"], "", "v1.0.0"),
    (["DOCS: a"], "", ""),
])
def test_next_version(subjects, latest, expected):
    result = run("next-version.sh", latest, stdin="".join(f"{s}\n" for s in subjects))
    assert result.returncode == 0 and result.stdout.strip() == expected


@pytest.mark.parametrize("level,expected", [("major", "v2.0.0"), ("minor", "v1.3.0"), ("patch", "v1.2.4")])
def test_next_version_can_be_forced(level, expected):
    assert run("next-version.sh", "v1.2.3", level, stdin="DOCS: a\n").stdout.strip() == expected


def test_next_version_rejects_an_unreadable_tag():
    assert run("next-version.sh", "version-2", stdin="FEAT: a\n").returncode == 1
