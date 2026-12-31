# CLI Reference

Scikit-build-core has a few integrated CLI tools for scaffolding projects,
rebuilding editable installs, and inspecting your environment.

These are available through the `scikit-build` command (also runnable as
`python -m scikit_build_core`), with the modules exposed as subcommands.

```{program-output} scikit-build

```

## Build utilities

```{program-output} scikit-build build --help

```

### Build requirements

```{program-output} scikit-build build requires --help

```

:::{versionadded} 1.1

The `-C`/`--config-setting` and `--type` options.

:::

Example:

```{command-output} scikit-build build requires
:cwd: ../examples/generated/c

```

### Project table

```{program-output} scikit-build build project-table --help

```

Example:

```{command-output} scikit-build build project-table
:cwd: ../examples/generated/c

```

## Building environment info

```{program-output} scikit-build builder --help

```

Example:

```{command-output} scikit-build builder

```

### Wheel tag

```{program-output} scikit-build builder wheel-tag --help

```

Example:

```{command-output} scikit-build builder wheel-tag

```

### Sysconfig

```{program-output} scikit-build builder sysconfig --help

```

## File API tools

```{program-output} scikit-build file-api query --help

```

```{program-output} scikit-build file-api reply --help

```

## Rebuilding editable installs

```{program-output} scikit-build rebuild --help

```

Run this command in the environment where you installed the packages. Pass
Python import names in build order. If `my_app` depends on headers from
`my_lib`, rebuild the library first.

```console
$ scikit-build rebuild my_lib my_app
```

Each name selects every scikit-build-core editable install that provides it. For
a shared namespace, `scikit-build rebuild my_ns` selects all its providers in
finder order (`sys.meta_path`). To specify a dependency order, name the members
individually.

```console
$ scikit-build rebuild my_ns.lib my_ns.app
```

The command processes names from left to right without importing the modules or
their parents. Each matching install builds once, at its first match. A dotted
name selects the whole project, so the example also works if one project
provides both members. The command stops at the first failure and identifies the
failing install.

See {ref}`triggering-a-rebuild-manually` for build directory requirements and
the scope of the Python loader hook.

## Settings tools

```{program-output} scikit-build settings --help

```

### Config-settings

Lists the config-settings the current project accepts: the built-in
scikit-build-core settings plus any the project declares in
`tool.scikit-build.config-setting`.

:::{versionadded} 1.1

:::

```{program-output} scikit-build settings list --help

```

## Starter projects

The `init` command generates a minimal CMake + scikit-build-core project for the
selected binding backend. Run it without `--backend` to pick one interactively.

```{program-output} scikit-build init --help

```
