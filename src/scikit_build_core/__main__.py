from __future__ import annotations

__lazy_modules__ = {"argparse", "scikit_build_core._logging"}

import argparse

from scikit_build_core._logging import rich_error, rich_print

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Sequence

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


def main_rebuild(args: argparse.Namespace, /) -> None:
    import importlib.util
    import subprocess

    for name in args.modules:
        # Looking up a dotted name would import its parent package.
        if "." in name:
            rich_error("Expected a top-level module name, got {name!r}", name=name)
        try:
            spec = importlib.util.find_spec(name)
            if spec is None:
                rich_error("No module named {name!r}", name=name)
            rebuild = getattr(spec.loader, "rebuild", None)
            if not callable(rebuild):
                rich_error("Module {name!r} does not support rebuilding", name=name)

            # With rebuild-on-import, find_spec itself can trigger the build.
            finder = getattr(spec.loader, "_skbuild_finder", None)
            if not getattr(finder, "rebuilt", False):
                rebuild()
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
