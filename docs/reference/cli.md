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
top-level Python import names in build order. For example, if `my_app` depends
on headers from `my_lib`, rebuild the library first:

```console
$ scikit-build rebuild my_lib my_app
```

The command rebuilds every editable install that provides the module, without
importing the module. If several editable installs share a namespace package, it
rebuilds all of them. It stops at the first failure. See
{ref}`triggering-a-rebuild-manually` for the build directory requirements and
the equivalent Python API.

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
