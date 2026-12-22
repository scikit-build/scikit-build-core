from __future__ import annotations

__lazy_modules__ = {
    "collections.abc",
    "pathlib",
    f"{(__spec__.parent or '').rsplit('.', 1)[0]}.resources",
    f"{__spec__.parent}._pathutil",
}

import os
from collections.abc import Mapping
from pathlib import Path

from ..resources import resources
from ._pathutil import (
    editable_rebuild_install_dir,
    is_module,
    is_trackable,
    module_loader_rank,
    path_to_module,
    scantree,
)

TYPE_CHECKING = False

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from ..settings.skbuild_model import ScikitBuildSettings

__all__ = [
    "collect_search_locations",
    "editable_inplace",
    "editable_inplace_files",
    "editable_redirect",
    "editable_redirect_files",
    "get_packages",
    "libdir_to_installed",
    "mapping_to_modules",
    "package_search_dirs",
]


def __dir__() -> list[str]:
    return __all__


def editable_redirect(
    *,
    modules: dict[str, str],
    installed: dict[str, str],
    directories: dict[str, list[str]],
    packages: Sequence[str],
    reload_dir: Path | None,
    rebuild: bool,
    verbose: bool,
    build_options: Sequence[str],
    install_options: Sequence[str],
    install_dir: str | None,
) -> str:
    """Prepare the redirect shim with its PEP 829 entry point."""
    editable_py = resources / "_editable_redirect.py"
    editable_txt: str = editable_py.read_text(encoding="utf-8")

    arguments = (
        modules,
        installed,
        directories,
        list(packages),
        os.fspath(reload_dir) if reload_dir else None,
        rebuild,
        verbose,
        build_options,
        install_options,
        install_dir,
    )
    arguments_str = ", ".join(repr(x) for x in arguments)
    editable_txt += f"\n\ndef entrypoint() -> None:\n    install({arguments_str})\n"
    return editable_txt


def editable_redirect_files(
    *,
    build_options: Sequence[str] = (),
    install_options: Sequence[str] = (),
    libdir: Path,
    mapping: dict[str, str],
    name: str,
    packages: Iterable[str],
    reload_dir: Path | None,
    settings: ScikitBuildSettings,
    install_prefix: str | None = None,
) -> dict[str, bytes]:
    """
    Build the editable redirect files for a package.

    ``install_prefix`` selects where the redirect looks for CMake-installed
    files. When ``None`` (the default), they are recorded relative to the
    redirect file -- the install tree ships in the wheel and lands in
    site-packages. When set (a rebuildable editable with a persistent build-dir),
    the install tree lives outside the wheel: ``installed`` and the install-tree
    search locations are absolute, and ``install_prefix`` is the
    ``cmake --install --prefix`` used on rebuild.
    """
    external_install = install_prefix is not None
    mapping_entries = _scan_mapping(mapping, libdir)
    installed_entries = _scan_installed(libdir)
    modules = _mapping_to_modules(mapping_entries)
    installed = _libdir_to_installed(installed_entries, absolute=external_install)
    directories, known_packages = _collect_search_locations(
        mapping_entries, installed_entries, absolute=external_install
    )
    rebuild = settings.editable.rebuild_on_import
    install_dir: str | None
    if install_prefix is not None:
        # The persistent install tree lives outside the wheel, so the shim is
        # given an absolute prefix (os.path.join drops DIR for an absolute path)
        # and references the installed files by absolute path.
        install_dir = install_prefix
    else:
        # The shim joins install_dir onto the platlib root for a manual
        # module.__loader__.rebuild(), available whenever a build-dir is set even
        # with rebuild off (#1403). A platlib/purelib selector reduces to its
        # remainder. When rebuild is enabled any other tree is a hard error;
        # otherwise it is baked as None (see editable_rebuild_install_dir) so
        # rebuild() refuses rather than install to a bogus (or root) path.
        install_dir = editable_rebuild_install_dir(
            settings.wheel.install_dir, strict=rebuild
        )
    editable_txt = editable_redirect(
        modules=modules,
        installed=installed,
        directories=directories,
        packages=known_packages,
        reload_dir=reload_dir,
        rebuild=rebuild,
        verbose=settings.editable.verbose,
        build_options=build_options,
        install_options=install_options,
        install_dir=install_dir,
    )
    return _startup_files(name, editable_txt, packages)


def _startup_files(name: str, shim: str, paths: Iterable[str]) -> dict[str, bytes]:
    # PEP 829 suppresses the matching .pth import on Python 3.15+.
    module = f"_editable_skbc_{name}"
    legacy = f"import {module}; {module}.entrypoint()"
    return {
        f"{module}.py": shim.encode(),
        f"{module}.start": f"{module}:entrypoint".encode("utf-8-sig"),
        f"{module}.pth": "\n".join([legacy, *paths, ""]).encode(),
    }


def editable_inplace(
    *,
    known_packages: Sequence[str],
    search_paths: Sequence[str],
    path: str | None,
    rebuild: bool,
    verbose: bool,
    build_options: Sequence[str],
) -> str:
    """
    Prepare the contents of the inplace editable shim.

    The entry point installs a finder that leaves import resolution to Python and adds
    ``module.__loader__.rebuild()`` to the inplace-built packages.
    """
    editable_py = resources / "_editable_redirect.py"
    editable_txt: str = editable_py.read_text(encoding="utf-8")

    arguments = (
        list(known_packages),
        list(search_paths),
        path,
        rebuild,
        verbose,
        list(build_options),
    )
    arguments_str = ", ".join(repr(x) for x in arguments)
    editable_txt += (
        f"\n\ndef entrypoint() -> None:\n    install_inplace({arguments_str})\n"
    )
    return editable_txt


def editable_inplace_files(
    *,
    name: str,
    packages: Mapping[str, str],
    package_paths: Sequence[str],
    source_dir: Path | None,
    build_options: Sequence[str] = (),
    settings: ScikitBuildSettings,
) -> dict[str, bytes]:
    """
    Build the inplace editable files for a package.

    Emits a shim that installs a finder exposing ``module.__loader__.rebuild()``
    (and, when :confval:`editable.rebuild` is on, rebuilds on first import), plus
    a ``.pth`` adding the package source directories to ``sys.path``. Mirrors the
    startup files of :func:`editable_redirect_files`.
    """
    # The importable top-level name is the first component of the package key
    # with any module suffix stripped -- a nested namespace package
    # (``myns/mypkg``) is imported as ``myns`` (not the leaf ``mypkg``), a plain
    # package keeps its name (``mypkg``), and a single-module entry drops the
    # extension (``hello.py`` -> ``hello``, #888). This matches the finder's
    # ``fullname.partition(".")[0]`` check.
    known_packages = sorted({Path(k).parts[0].partition(".")[0] for k in packages})
    editable_txt = editable_inplace(
        known_packages=known_packages,
        search_paths=list(package_paths),
        path=os.fspath(source_dir) if source_dir else None,
        rebuild=settings.editable.rebuild_on_import,
        verbose=settings.editable.verbose,
        build_options=build_options,
    )
    return _startup_files(name, editable_txt, package_paths)


def get_packages(
    *,
    packages: Sequence[str] | Mapping[str, str] | None,
    name: str,
) -> dict[str, str]:
    if packages is not None:
        if isinstance(packages, Mapping):
            return dict(packages)
        return {str(Path(p).name): p for p in packages}

    # ``name`` is the raw distribution name. A '.' may mark a namespace-package
    # (PEP 420) boundary; '-' always becomes '_' (importable)
    parts = [part.replace("-", "_") for part in name.split(".")]

    # The flat, single-directory name ("ns_pkg") is tried first. A dotted name
    # also tries the nested namespace layout ("ns/pkg"), where only the leaf
    # needs an ``__init__``.
    rel_candidates = ["_".join(parts)]
    if len(parts) > 1:
        rel_candidates.append("/".join(parts))

    for base_path in (Path("src"), Path("python"), Path()):
        for rel in rel_candidates:
            path = base_path / rel
            if path.is_dir() and (
                (path / "__init__.py").is_file() or (path / "__init__.pyi").is_file()
            ):
                return {rel: str(path)}

    return {}


def package_search_dirs(packages: Mapping[str, str]) -> list[str]:
    """
    Compute the ``sys.path`` search directories for a set of packages.

    Each package key records where the package lands relative to the platlib
    root, so its source directory must be stripped by as many levels as the key
    is deep to yield the directory to put on ``sys.path``: a nested namespace
    package ``{"myns/mypkg": "src/myns/mypkg"}`` yields ``src`` (so
    ``import myns.mypkg`` works), while a plain ``{"mypkg": "src/mypkg"}`` yields
    ``src`` too. Stripping only one level (``.parent``) breaks nested packages by
    exposing the leaf as a top-level import.
    """
    result: list[str] = []
    for key, value in packages.items():
        search = Path.cwd().joinpath(value)
        for _ in Path(key).parts:
            search = search.parent
        result.append(str(search.resolve()))
    return result


def _scan_mapping(mapping: dict[str, str], libdir: Path) -> list[tuple[Path, Path]]:
    """
    Pair each mapped source file (absolute, symlinks kept) with its target path
    relative to ``libdir``. Computed once and shared by the passes below.
    """
    return [
        (Path(source).absolute(), Path(target).relative_to(libdir))
        for source, target in mapping.items()
    ]


def _scan_installed(libdir: Path) -> list[tuple[Path, Path]]:
    """
    Pair each installed file with its path relative to ``libdir``. This is the
    only walk of the install tree; the passes below share the result.
    """
    return [(v, v.relative_to(libdir)) for v in scantree(libdir)]


def mapping_to_modules(mapping: dict[str, str], libdir: Path) -> dict[str, str]:
    """
    Map importable module names to their (absolute) source files.

    Only importable files are included; data/resource files are tracked
    separately by :func:`collect_search_locations` so that ``find_spec`` never
    resolves a name to a non-importable file.
    """
    return _mapping_to_modules(_scan_mapping(mapping, libdir))


def _mapping_to_modules(entries: Sequence[tuple[Path, Path]]) -> dict[str, str]:
    result: dict[str, str] = {}
    selected: dict[str, Path] = {}
    for source, rel in entries:
        if not is_trackable(rel) or not is_module(rel):
            continue
        module = path_to_module(rel)
        if module in result and not _prefer_module(rel, selected[module]):
            continue
        result[module] = str(source)
        selected[module] = rel
    return result


def libdir_to_installed(libdir: Path, *, absolute: bool = False) -> dict[str, str]:
    """
    Map importable module names to their installed files (relative to ``libdir``).

    Only importable files are included; data/resource files are tracked
    separately by :func:`collect_search_locations`.

    With ``absolute``, the paths are emitted absolute rather than relative to
    ``libdir`` -- used when the install tree lives outside the wheel (a
    rebuildable editable pointing at a persistent build-dir).
    """
    return _libdir_to_installed(_scan_installed(libdir), absolute=absolute)


def _libdir_to_installed(
    entries: Sequence[tuple[Path, Path]], *, absolute: bool = False
) -> dict[str, str]:
    result: dict[str, str] = {}
    selected: dict[str, Path] = {}
    for v, pth in entries:
        if not is_trackable(pth) or not is_module(pth):
            continue
        module = path_to_module(pth)
        if module in result and not _prefer_module(pth, selected[module]):
            continue
        result[module] = str(v if absolute else pth)
        selected[module] = pth
    return result


def collect_search_locations(
    mapping: dict[str, str], libdir: Path, *, absolute: bool = False
) -> tuple[dict[str, list[str]], list[str]]:
    """
    Build the package search-location map and the list of regular packages.

    Every tracked file -- importable modules *and* data/resource files -- adds
    its directory to its package's ``__path__``, so ``importlib.resources`` can
    reach data even in a directory that holds no importable module (e.g. CMake
    installs only data into a package dir). Keeping this separate from the
    module-resolution maps means a non-importable file is never a module's origin.

    Source-tree directories are absolute, install-tree ones relative to
    ``libdir`` (or absolute when ``absolute`` is set, for an install tree that
    lives outside the wheel). Returns ``(directories, packages)`` where
    ``packages`` are the modules whose directory holds an ``__init__`` (including
    ``.pxd``/``.pyx``).
    """
    return _collect_search_locations(
        _scan_mapping(mapping, libdir), _scan_installed(libdir), absolute=absolute
    )


def _collect_search_locations(
    mapping_entries: Sequence[tuple[Path, Path]],
    installed_entries: Sequence[tuple[Path, Path]],
    *,
    absolute: bool = False,
) -> tuple[dict[str, list[str]], list[str]]:
    # Collect (module, directory, is_init) entries. Source tree: the absolute
    # source file's parent. Install tree: the directory relative to libdir.
    entries: list[tuple[str, str, bool]] = []
    for src, rel in mapping_entries:
        if is_trackable(rel):
            entries.append((path_to_module(rel), str(src.parent), _is_init(src.name)))
    for v, rel in installed_entries:
        if is_trackable(rel):
            directory = str(v.parent if absolute else rel.parent)
            entries.append((path_to_module(rel), directory, _is_init(rel.name)))

    directories: dict[str, set[str]] = {}
    packages: set[str] = set()
    for module, directory, is_init in entries:
        if is_init:
            packages.add(module)
            parent = module
        else:
            parent = module.rpartition(".")[0]
        if parent:
            directories.setdefault(parent, set()).add(directory)
            # Register every namespace ancestor (PEP 420) of a *package* -- a
            # directory with an importable ``__init__`` -- so the redirect finder
            # can synthesize them. ``directory`` is then the package's own
            # directory, so each ancestor sits one level up (``myns/mypkg`` ->
            # ``myns``); without this a nested namespace package's top ancestor is
            # never registered and ``import myns`` fails. Only packages drive this:
            # a loose file's containing chain is not a namespace hierarchy, so a
            # ``wheel.install-dir`` prefix over a bare installed module (e.g.
            # ``other_pkg/simplest/_module.so``) must not synthesize ``other_pkg``,
            # which would shadow a real top-level package (#1427).
            if is_init:
                ancestor = parent
                ancestor_dir = directory
                while "." in ancestor:
                    ancestor = ancestor.rpartition(".")[0]
                    ancestor_dir = str(Path(ancestor_dir).parent)
                    directories.setdefault(ancestor, set()).add(ancestor_dir)

    # Second pass: extend already-registered ancestors with each loose file's
    # matching parent directories. An install tree holding only leaf files
    # under a namespace (e.g. ``myns/mypkg/_ext.so``, no install-tree
    # ``__init__``) otherwise leaves the namespace ancestor (``myns``) without
    # the install-tree path, and the finder truncates the shared namespace to
    # the source tree, hiding sibling distributions in site-packages (#1482).
    # Only ancestors registered above are extended, so an untracked containing
    # directory (a ``wheel.install-dir`` prefix) is still not synthesized.
    registered = frozenset(directories)
    for module, directory, is_init in entries:
        if is_init:
            continue
        ancestor = module.rpartition(".")[0]
        ancestor_dir = directory
        while "." in ancestor:
            ancestor = ancestor.rpartition(".")[0]
            ancestor_dir = str(Path(ancestor_dir).parent)
            if ancestor in registered:
                directories[ancestor].add(ancestor_dir)

    return (
        {pkg: sorted(dirs) for pkg, dirs in directories.items()},
        sorted(packages),
    )


def _is_init(name: str) -> bool:
    return name.partition(".")[0] == "__init__"


def _prefer_module(candidate: Path, current: Path) -> bool:
    """
    Whether ``candidate`` outranks ``current`` for the same module name, by
    import loader precedence (see :func:`module_loader_rank`).
    """
    return module_loader_rank(candidate) < module_loader_rank(current)
