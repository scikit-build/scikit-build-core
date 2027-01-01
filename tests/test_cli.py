from __future__ import annotations

import re
import sys

import pytest

from scikit_build_core.__main__ import main
from scikit_build_core.resources._editable_redirect import (
    ScikitBuildInplaceFinder,
    ScikitBuildRedirectingFinder,
)

TYPE_CHECKING = False
if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any


def _inplace(
    root: Path, *packages: str, rebuild: bool = False
) -> ScikitBuildInplaceFinder:
    return ScikitBuildInplaceFinder(
        known_packages=list(packages),
        search_paths=[str(root)],
        path=str(root),
        rebuild=rebuild,
        verbose=False,
        build_options=[],
    )


def _redirect(root: Path, path: Path, **maps: Any) -> ScikitBuildRedirectingFinder:
    maps = {
        "known_source_files": {},
        "known_wheel_files": {},
        "known_directories": {},
        "known_packages": [],
        **maps,
    }
    return ScikitBuildRedirectingFinder(
        **maps,
        path=str(path),
        rebuild=False,
        verbose=False,
        build_options=[],
        install_options=[],
        dir=str(root),
        install_dir="",
    )


def test_cli_no_args(capsys: pytest.CaptureFixture[str]) -> None:
    main([])
    out, _ = capsys.readouterr()
    assert "scikit-build build requires" in out
    assert "scikit-build builder" in out
    assert "scikit-build file-api" in out
    assert "scikit-build init" in out
    assert "scikit-build rebuild" in out


@pytest.mark.parametrize("fail", [False, True])
def test_cli_rebuild(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fail: bool,
) -> None:
    calls: list[str] = []
    names = ["pkg_base", "pkg_app"]

    def rebuild(finder: ScikitBuildInplaceFinder) -> None:
        calls.extend(finder.known_packages)
        if fail:
            msg = "build failed"
            raise RuntimeError(msg)

    monkeypatch.setattr(ScikitBuildInplaceFinder, "rebuild", rebuild)
    for name in names:
        (tmp_path / f"{name}.py").write_text("raise AssertionError('imported')")
    finders = [_inplace(tmp_path, name) for name in names]
    monkeypatch.setattr(sys, "meta_path", [*finders, *sys.meta_path])

    if fail:
        with pytest.raises(SystemExit) as exc:
            main(["rebuild", *names])
        assert exc.value.code
        assert "Failed to rebuild 'pkg_base': build failed" in capsys.readouterr().err
        assert calls == names[:1]
    else:
        main(["rebuild", *names])
        assert calls == names


def test_cli_rebuild_inplace_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        ScikitBuildInplaceFinder,
        "rebuild",
        lambda finder: calls.extend(finder.known_packages),
    )
    pkg = tmp_path / "skbuild_ns" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("raise AssertionError('imported')")
    finder = _inplace(tmp_path, "skbuild_ns")
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])

    main(["rebuild", "skbuild_ns"])
    assert calls == ["skbuild_ns"]


def test_cli_rebuild_redirect_ownership(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []
    finder = _redirect(
        tmp_path,
        tmp_path,
        known_source_files={"skbuild_pkg": "src/skbuild_pkg/__init__.py"},
        known_wheel_files={
            "skbuild_prefix.skbuild_pkg._ext": "_ext.so",
            "skbuild_mod": "mod.py",
        },
        known_directories={"skbuild_data.cmake": ["skbuild_data/cmake"]},
        known_packages=["skbuild_pkg"],
    )
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])
    monkeypatch.setattr(finder, "rebuild", lambda: calls.append("build"))

    for name in ("skbuild_prefix", "skbuild_data"):
        with pytest.raises(SystemExit):
            main(["rebuild", name])
        assert f"No module named '{name}'" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["rebuild", "skbuild_data.cmake"])
    assert "No editable install provides" in capsys.readouterr().err
    assert not calls

    # A single install can own both a compiled module and a Python package.
    main(["rebuild", "skbuild_mod", "skbuild_pkg", "skbuild_mod"])
    assert calls == ["build"]

    # Simulate a pre-1.0 shim that would silently succeed without a build.
    finder.path = None
    with pytest.raises(SystemExit) as exc:
        main(["rebuild", "skbuild_pkg"])
    assert exc.value.code
    assert "-Cbuild-dir=build" in capsys.readouterr().err
    assert calls == ["build"]


@pytest.mark.parametrize(
    ("modules", "expected"),
    [
        (["skbuild_ns"], ["skbuild_ns.a", "skbuild_ns.b"]),
        (["skbuild_ns.b"], ["skbuild_ns.b"]),
        (
            ["skbuild_ns.b", "skbuild_ns.a", "skbuild_ns"],
            ["skbuild_ns.b", "skbuild_ns.a"],
        ),
    ],
)
def test_cli_rebuild_shared_namespace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    modules: list[str],
    expected: list[str],
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        ScikitBuildRedirectingFinder,
        "rebuild",
        lambda finder: calls.extend(finder.known_source_files),
    )
    finders = []
    for name in ["a", "b"]:
        src = tmp_path / name / "skbuild_ns"
        src.mkdir(parents=True)
        (src / f"{name}.py").write_text("raise AssertionError('imported')")
        finders.append(
            _redirect(
                tmp_path,
                tmp_path / name,
                known_source_files={f"skbuild_ns.{name}": str(src / f"{name}.py")},
                known_directories={"skbuild_ns": [str(src)]},
            )
        )
    monkeypatch.setattr(sys, "meta_path", [*finders, *sys.meta_path])

    main(["rebuild", *modules])
    assert calls == expected


def test_cli_rebuild_inplace_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []
    finders = []
    for name in ("app", "lib", "extra"):
        root = tmp_path / name
        pkg = root / "skbuild_shared" / name
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("raise AssertionError('imported')")
        (pkg / "core.py").touch()
        finders.append(_inplace(root, "skbuild_shared", rebuild=True))

    def rebuild(finder: ScikitBuildInplaceFinder) -> None:
        calls.append(finder.search_paths[0])
        if finder is finders[0]:
            msg = "build failed"
            raise RuntimeError(msg)

    monkeypatch.setattr(ScikitBuildInplaceFinder, "rebuild", rebuild)
    monkeypatch.setattr(sys, "meta_path", [*finders, *sys.meta_path])
    # A failed lookup must not import the parent or trigger rebuild-on-import.
    with pytest.raises(SystemExit):
        main(["rebuild", "skbuild_shared.lib.missing"])
    assert "No editable install provides" in capsys.readouterr().err
    assert not calls

    with pytest.raises(SystemExit):
        main(["rebuild", "skbuild_shared.lib.core", "skbuild_shared"])
    err = capsys.readouterr().err
    assert "Failed to rebuild 'skbuild_shared': build failed" in err
    assert str(tmp_path / "app") in err
    assert calls == [str(tmp_path / "lib"), str(tmp_path / "app")]


@pytest.mark.parametrize(
    ("modules", "message"),
    [
        ([], "MODULE"),
        (["missing_skbuild_module"], "No module named 'missing_skbuild_module'"),
        (["sys"], "Module 'sys' does not support rebuilding"),
        (["pkg.child"], "No editable install provides 'pkg.child'"),
        (["pkg..child"], "Invalid Python module name"),
    ],
)
def test_cli_rebuild_errors(
    modules: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["rebuild", *modules])
    assert exc.value.code
    assert message in capsys.readouterr().err


def test_cli_builder(capsys: pytest.CaptureFixture[str]) -> None:
    main(["builder"])
    out, _ = capsys.readouterr()
    assert "Detected Python Library" in out


def test_cli_builder_sysconfig(capsys: pytest.CaptureFixture[str]) -> None:
    main(["builder", "sysconfig"])
    out, _ = capsys.readouterr()
    assert "Detected Python Library" in out


def test_cli_builder_wheel_tag(capsys: pytest.CaptureFixture[str]) -> None:
    main(["builder", "wheel-tag", "--purelib"])
    out, _ = capsys.readouterr()
    assert out.strip() == "py3-none-any"


def test_cli_file_api_query(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    build_dir = tmp_path / "build"
    main(["file-api", "query", str(build_dir)])
    out, _ = capsys.readouterr()
    query_dir = build_dir / ".cmake/api/v1/query"
    assert query_dir.joinpath("codemodel-v2").is_file()
    assert out.strip().endswith("reply")


def test_cli_file_api_failed_generation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    error = tmp_path / "error-1.json"
    error.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["file-api", "reply", str(tmp_path)])
    assert exc.value.code
    out, err = capsys.readouterr()
    assert not out
    assert "CMake failed to generate" in err
    assert str(error) in err


def _strip_ansi(text: str) -> str:
    """Drop color codes, which CI turns on via FORCE_COLOR."""
    return re.sub(r"\x1b\[.*?m", "", text)


def test_cli_settings_config_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pyproject = (
        "[build-system]\n"
        'requires = ["scikit-build-core"]\n'
        'build-backend = "scikit_build_core.build"\n'
        "[project]\n"
        'name = "test"\n'
        'version = "0.1.0"\n'
        '[tool.scikit-build.config-setting."zmq.prefix"]\n'
        'help = "Prefix to search for libzmq"\n'
        'env = "ZMQ_PREFIX"\n'
    )
    (tmp_path / "pyproject.toml").write_text(pyproject)
    monkeypatch.chdir(tmp_path)
    main(["settings", "list"])
    out = _strip_ansi(capsys.readouterr().out)

    names = {line.split()[0] for line in out.splitlines() if line.startswith("  ")}

    # Project-declared settings
    assert "zmq.prefix" in names
    assert "Prefix to search for libzmq" in out
    assert "ZMQ_PREFIX" in out

    # Built-in settings come from the settings model
    assert "cmake.version" in names
    assert "The versions of CMake to allow" in out
    # Override-only fields are still settable via config-settings
    assert "wheel.tags" in names
    # Deprecated and pyproject-only (array-of-table, nested-dict) fields are not
    assert "cmake.minimum-version" not in names
    assert not any(name.startswith("generate") for name in names)
    assert "metadata" not in names


def test_cli_settings_config_settings_no_declarations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pyproject = (
        "[build-system]\n"
        'requires = ["scikit-build-core"]\n'
        'build-backend = "scikit_build_core.build"\n'
        "[project]\n"
        'name = "test"\n'
        'version = "0.1.0"\n'
    )
    (tmp_path / "pyproject.toml").write_text(pyproject)
    monkeypatch.chdir(tmp_path)
    main(["settings", "list"])
    out = _strip_ansi(capsys.readouterr().out)
    assert "Project config-settings" not in out
    assert "Built-in config-settings" in out


def test_cli_build_requires(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pyproject = (
        "[build-system]\n"
        'requires = ["scikit-build-core"]\n'
        'build-backend = "scikit_build_core.build"\n'
        "[project]\n"
        'name = "test"\n'
        'version = "0.1.0"\n'
    )
    (tmp_path / "pyproject.toml").write_text(pyproject)
    monkeypatch.chdir(tmp_path)
    main(["build", "requires", "--mode=sdist"])
    out, _ = capsys.readouterr()
    assert "scikit-build-core" in out


def test_cli_settings_list_bad_pyproject(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "pyproject.toml").write_text("[project\nname = 'test'\n")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["settings", "list"])
    assert exc.value.code == 7
    err = _strip_ansi(capsys.readouterr().err)
    assert "Could not parse pyproject.toml" in err
    assert "Traceback" not in err


def test_has_safe_metadata_bad_pyproject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scikit_build_core.build import _has_safe_metadata

    (tmp_path / "pyproject.toml").write_text("[project\nname = 'test'\n")
    monkeypatch.chdir(tmp_path)
    assert _has_safe_metadata() is True


@pytest.mark.parametrize(
    "overrides",
    [
        '[tool.scikit-build.overrides]\nif.platform-system = "darwin"\n',
        '[[tool.scikit-build.overrides]]\nif = "darwin"\n',
    ],
    ids=["table", "if-string"],
)
def test_has_safe_metadata_malformed_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overrides: str
) -> None:
    from scikit_build_core.build import _has_safe_metadata

    (tmp_path / "pyproject.toml").write_text(overrides, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert _has_safe_metadata() is True
