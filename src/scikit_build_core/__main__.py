from __future__ import annotations

__lazy_modules__ = {"argparse", "scikit_build_core._logging"}

import argparse

from scikit_build_core._logging import rich_error, rich_print

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

__all__ = ["main"]


def __dir__() -> list[str]:
    return __all__


def main_info(_args: argparse.Namespace | None = None, /) -> None:
    rich_print("{blue}The scikit-build-core CLI provides the following commands:")
    rich_print("  scikit-build build requires      {green}Get the build requirements")
    rich_print(
        "  scikit-build build project-table {green}Get the project table (with dynamic metadata)"
    )
    rich_print("  scikit-build builder             {green}Info about the system")
    rich_print(
        "  scikit-build builder wheel-tag   {green}Info about the computed wheel tag"
    )
    rich_print("  scikit-build builder sysconfig   {green}Info from sysconfig")
    rich_print("  scikit-build file-api query      {green}Request CMake file API")
    rich_print("  scikit-build file-api reply      {green}Process CMake file API")
    rich_print("  scikit-build init                {green}Generate a starter project")
    rich_print("  scikit-build rebuild             {green}Rebuild editable installs")
    rich_print(
        "  scikit-build settings list       {green}List the supported config-settings"
    )
    rich_print()


def _editable_finders(name: str) -> list[Any]:
    """Find the editable finders that own a top-level module name."""
    import sys

    finders = []
    for finder in sys.meta_path:
        # Each install has its own copy of the finder classes, so match by name.
        if type(finder).__name__ not in {
            "ScikitBuildRedirectingFinder",
            "ScikitBuildInplaceFinder",
        }:
            continue
        # The redirect shim registers namespace ancestors explicitly. Splitting
        # nested names also claims unrelated install prefixes (#1427) and data
        # directories. Probe the existing mappings without copying their keys.
        if (
            name in getattr(finder, "known_packages", ())
            or name in getattr(finder, "known_source_files", ())
            or name in getattr(finder, "known_wheel_files", ())
            or name in getattr(finder, "submodule_search_locations", ())
        ):
            finders.append(finder)
    return finders


def main_rebuild(args: argparse.Namespace, /) -> None:
    import importlib.util
    import subprocess

    done: list[Any] = []
    for name in args.modules:
        if "." in name:
            rich_error("Expected a top-level module name, got {name!r}", name=name)
        # A namespace package can be shared by several editable installs.
        finders = _editable_finders(name)
        if not finders:
            if importlib.util.find_spec(name) is None:
                rich_error("No module named {name!r}", name=name)
            rich_error("Module {name!r} does not support rebuilding", name=name)
        try:
            for finder in finders:
                if any(finder is other for other in done):
                    continue
                # Older redirect shims silently return when no build-dir was set.
                if (
                    type(finder).__name__ == "ScikitBuildRedirectingFinder"
                    and not finder.path
                ):
                    rich_error(
                        "Cannot rebuild {name!r} without a persistent build directory. "
                        "Reinstall with -Cbuild-dir=build.",
                        name=name,
                    )
                finder.rebuild()
                done.append(finder)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            rich_error("Failed to rebuild {name!r}: {error}", name=name, error=exc)


def main(argv: Sequence[str] | None = None) -> None:
    from .build import __main__ as build_main
    from .builder import __main__ as builder_main
    from .file_api import __main__ as file_api_main
    from .init import __main__ as init_main
    from .settings import __main__ as settings_main

    parser = argparse.ArgumentParser(
        prog="scikit-build",
        allow_abbrev=False,
        description="scikit-build-core command line interface.",
    )
    parser.set_defaults(func=main_info)
    subparsers = parser.add_subparsers(help="Commands")

    build_parser = subparsers.add_parser(
        "build",
        help="Build backend utilities",
        description="Build backend utilities.",
        allow_abbrev=False,
    )
    build_main.populate_parser(build_parser)

    builder_parser = subparsers.add_parser(
        "builder",
        help="Info about the system and build environment",
        description="Info about the system and build environment.",
        allow_abbrev=False,
    )
    builder_main.populate_parser(builder_parser)

    file_api_parser = subparsers.add_parser(
        "file-api",
        help="CMake file API utilities",
        description="CMake file API utilities.",
        allow_abbrev=False,
    )
    file_api_main.populate_parser(file_api_parser)

    init_parser = subparsers.add_parser(
        "init",
        help="Generate a starter project",
        description="Generate a minimal CMake + scikit-build-core starter project.",
        allow_abbrev=False,
    )
    init_main.populate_parser(init_parser)

    rebuild_parser = subparsers.add_parser(
        "rebuild",
        help="Rebuild editable installs",
        description="Rebuild editable installs in the given order, stopping on failure.",
        allow_abbrev=False,
    )
    rebuild_parser.add_argument(
        "modules", metavar="MODULE", nargs="+", help="Top-level Python import name"
    )
    rebuild_parser.set_defaults(func=main_rebuild)

    settings_parser = subparsers.add_parser(
        "settings",
        help="Settings utilities",
        description="Settings utilities.",
        allow_abbrev=False,
    )
    settings_main.populate_parser(settings_parser)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
