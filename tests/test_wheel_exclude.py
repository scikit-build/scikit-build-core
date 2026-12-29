from __future__ import annotations

import textwrap
import zipfile

import pytest

from scikit_build_core.build import build_wheel

TYPE_CHECKING = False
if TYPE_CHECKING:
    from pathlib import Path


def _write_project(root: Path, settings: str) -> None:
    (root / "src/pkg/data").mkdir(parents=True)
    (root / "src/pkg/__init__.py").touch()
    (root / "src/pkg/impl.py").write_text("value = 1\n")
    (root / "src/pkg/data/big.bin").touch()
    (root / "pyproject.toml").write_text(
        textwrap.dedent(
            """\
            [build-system]
            requires = ["scikit-build-core"]
            build-backend = "scikit_build_core.build"

            [project]
            name = "pkg"
            version = "0.1.0"

            [tool.scikit-build]
            """
        )
        + settings
    )


def _build_names(root: Path) -> set[str]:
    out = build_wheel(str(root / "dist"))
    with zipfile.ZipFile(root / "dist" / out) as zf:
        return set(zf.namelist())


@pytest.mark.parametrize(
    ("minimum_version", "pattern", "included"),
    [
        ("1.2", "/data", False),
        ("1.2", "pkg/data", False),
        ("1.3", "/data", True),
        ("1.3", "pkg/data", False),
        (None, "/data", True),
        (None, "pkg/data", False),
    ],
)
def test_wheel_exclude_minimum_version(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    minimum_version: str | None,
    pattern: str,
    included: bool,
) -> None:
    monkeypatch.setattr(
        "scikit_build_core.settings.skbuild_read_settings.__version__", "1.3.0"
    )
    monkeypatch.chdir(tmp_path)
    settings = f'wheel.cmake = false\nwheel.exclude = ["{pattern}"]\n'
    if minimum_version:
        settings += f'minimum-version = "{minimum_version}"\n'
    _write_project(tmp_path, settings)

    assert ("pkg/data/big.bin" in _build_names(tmp_path)) == included


@pytest.mark.configure
def test_wheel_exclude_keeps_symlink_to_excluded_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    try:
        (tmp_path / "alias.py").symlink_to("impl.py")
    except OSError:
        pytest.skip("symlinks not supported")
    _write_project(tmp_path, 'wheel.exclude = ["pkg/impl.py"]\n')
    (tmp_path / "CMakeLists.txt").write_text(
        textwrap.dedent(
            """\
            cmake_minimum_required(VERSION 3.15)
            project(pkg LANGUAGES NONE)
            install(FILES alias.py DESTINATION pkg)
            """
        )
    )

    names = _build_names(tmp_path)
    assert "pkg/alias.py" in names
    assert "pkg/impl.py" not in names
