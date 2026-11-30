from pathlib import Path

import pytest

from orix.core.scaffolding import scaffold_project


@pytest.mark.parametrize("framework, expected", [
    ("django", "manage.py"),
    ("fastapi", "app/main.py"),
    ("nextjs", "src/app/page.tsx"),
    ("react", "src/main.jsx"),
    ("flutter", "lib/main.dart"),
])
def test_scaffold_creates_expected_entrypoint(tmp_path: Path, framework: str, expected: str) -> None:
    root = scaffold_project("sample_app", framework, tmp_path)
    assert root == (tmp_path / "sample_app").resolve()
    assert (root / expected).is_file()
    assert (root / "README.md").is_file()


def test_fastapi_postgres_docker_configuration(tmp_path: Path) -> None:
    root = scaffold_project("api_service", "fastapi", tmp_path, database="postgres", docker=True)
    assert "psycopg" in (root / "requirements.txt").read_text()
    assert "postgres:16-alpine" in (root / "docker-compose.yml").read_text()
    assert (root / "Dockerfile").is_file()


def test_django_postgres_configuration(tmp_path: Path) -> None:
    root = scaffold_project("django_service", "django", tmp_path, database="postgres")
    assert "django.db.backends.postgresql" in (root / "config/settings.py").read_text()


def test_existing_directory_is_never_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / "protected"
    existing.mkdir()
    marker = existing / "keep.txt"
    marker.write_text("keep")
    with pytest.raises(FileExistsError):
        scaffold_project("protected", "react", tmp_path)
    assert marker.read_text() == "keep"


@pytest.mark.parametrize("name", ["../escape", "bad/name", ""])
def test_invalid_project_names_are_rejected(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError):
        scaffold_project(name, "react", tmp_path)


def test_unsupported_combinations_fail_before_writing(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        scaffold_project("mobile_app", "flutter", tmp_path, docker=True)
    with pytest.raises(ValueError):
        scaffold_project("web_app", "react", tmp_path, database="postgres")
    assert not (tmp_path / "mobile_app").exists()
    assert not (tmp_path / "web_app").exists()
