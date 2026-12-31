import stat
import sys
import zipfile
from pathlib import Path

import pytest

from scikit_build_core.build import build_wheel


@pytest.mark.compile
@pytest.mark.configure
@pytest.mark.parametrize("package", ["simple_purelib_package"], indirect=True)
@pytest.mark.usefixtures("package")
def test_pep517_wheel(virtualenv, tmp_path: Path):
    dist = tmp_path / "dist"
    out = build_wheel(str(dist), {})
    (wheel,) = dist.glob("purelib_example-0.0.1-*-none-any.whl")
    wheel = wheel.resolve()  # Windows mingw64 and UCRT now requires this
    assert wheel == dist / out

    virtualenv.install(wheel)

    version = virtualenv.execute(
        "import purelib_example; print(purelib_example.__version__)",
    )
    assert version.strip() == "1.2.3"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX permissions")
@pytest.mark.parametrize("package", ["simple_purelib_package"], indirect=True)
def test_wheel_preserves_package_file_execute_bit(package, tmp_path: Path):
    src = package.workdir / "src/purelib_example"
    tool = src / "tool"
    tool.touch()
    tool.chmod(0o755)
    module = src / "__init__.py"
    module.chmod(0o644)
    if not (tool.stat().st_mode & stat.S_IXUSR) or module.stat().st_mode & stat.S_IXUSR:
        pytest.skip("filesystem does not support changing the execute bit")

    wheel = build_wheel(str(tmp_path), {})
    with zipfile.ZipFile(tmp_path / wheel) as archive:
        tool_mode = archive.getinfo("purelib_example/tool").external_attr >> 16
        module_mode = archive.getinfo("purelib_example/__init__.py").external_attr >> 16
        assert tool_mode & stat.S_IXUSR
        assert not module_mode & stat.S_IXUSR
