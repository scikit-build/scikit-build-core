import base64
import csv
import hashlib
import os
import shutil
import stat
import sys
import time
import zipfile
from pathlib import Path

import pytest
from packaging.tags import Tag

import scikit_build_core.build._wheelfile
from scikit_build_core._reproducible import MAX_TIMESTAMP, get_reproducible_epoch
from scikit_build_core._vendor.pyproject_metadata import StandardMetadata
from scikit_build_core.build._wheelfile import WheelWriter


def _make_writer(tmp_path: Path, *, reproducible: bool = True) -> WheelWriter:
    metadata = StandardMetadata.from_pyproject(
        {"project": {"name": "something", "version": "1.2.3"}},
        metadata_version="2.3",
    )
    return scikit_build_core.build._wheelfile.WheelWriter(
        metadata,
        tmp_path / "out",
        {Tag("py3", "none", "any")},
        scikit_build_core.build._wheelfile.WheelMetadata(),
        None,
        reproducible=reproducible,
    )


@pytest.mark.parametrize("reproducible", [True, False])
@pytest.mark.parametrize("targetlib", ["platlib", "purelib"])
def test_direct_sources_match_staged_wheel(
    tmp_path, monkeypatch, reproducible, targetlib
):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1234567890")
    source = tmp_path / "source"
    source.mkdir()
    mapping = {}
    staged = tmp_path / "staged"
    direct = tmp_path / "direct"
    # Filtering must use the destination, not the source filename.
    for index, name in enumerate(
        [
            "pkg/__init__.py",
            "pkg/data",
            "pkg/skip.pyc",
            "old.dist-info/METADATA",
            "pkg/excluded",
        ]
    ):
        src = source / str(index)
        src.write_bytes(f"payload {index}".encode())
        os.utime(src, (1234567890, 1234567890))
        dst = staged / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        mapping[str(src)] = str(direct / name)

    results = []
    for root, sources in [(staged, None), (direct, mapping)]:
        # CMake and force-include staging files override package sources.
        override = root / "pkg/data"
        override.parent.mkdir(parents=True, exist_ok=True)
        override.write_bytes(b"installed override")
        os.utime(override, (1234567890, 1234567890))
        scripts = root.parent / "scripts"
        scripts.mkdir(exist_ok=True)
        script = scripts / "tool"
        script.write_bytes(b"#!/usr/bin/env python\n")
        os.utime(script, (1234567890, 1234567890))
        wheel = _make_writer(root, reproducible=reproducible)
        wheel.folder = tmp_path / f"out-{root.name}"
        with wheel:
            wheel.build(
                {targetlib: root, "scripts": scripts},
                exclude=["pkg/excluded"],
                source_mapping=sources,
            )
        with zipfile.ZipFile(wheel.wheelpath) as archive:
            results.append(
                [
                    (
                        entry.filename,
                        entry.date_time,
                        entry.external_attr,
                        archive.read(entry),
                    )
                    for entry in archive.infolist()
                ]
            )
    assert results[0] == results[1]
    assert not (direct / "pkg/__init__.py").exists()
    assert {entry[0] for entry in results[1]} >= {"pkg/__init__.py", "pkg/data"}
    assert not any(entry[0].endswith(("skip.pyc", "excluded")) for entry in results[1])


def test_staged_symlink_to_package_source(tmp_path):
    # CMake may install a relative symlink whose target comes from the package
    # sources, which are no longer copied into staging.
    source = tmp_path / "source.txt"
    source.write_bytes(b"data")
    platlib = tmp_path / "platlib"
    (platlib / "pkg").mkdir(parents=True)
    try:
        (platlib / "pkg/alias.txt").symlink_to("data.txt")
    except OSError:
        pytest.skip("symlinks not supported")
    wheel = _make_writer(tmp_path)
    with wheel:
        wheel.build(
            {"platlib": platlib},
            source_mapping={str(source): str(platlib / "pkg/data.txt")},
        )
    with zipfile.ZipFile(wheel.wheelpath) as archive:
        assert archive.read("pkg/data.txt") == b"data"
        assert archive.read("pkg/alias.txt") == b"data"


def test_wheel_timestamp_reproducible_fixed_epoch(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    wheel = _make_writer(tmp_path)
    expected = time.gmtime(get_reproducible_epoch())[0:6]
    # A per-file mtime is ignored in reproducible mode.
    assert wheel.timestamp(0) == expected
    assert wheel.timestamp() == expected


@pytest.mark.parametrize("mtime", [0, 1234567890])
def test_wheel_timestamp_non_reproducible_uses_mtime(tmp_path, monkeypatch, mtime):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    wheel = _make_writer(tmp_path, reproducible=False)
    expected = (1980, 1, 1, 0, 0, 0) if mtime == 0 else time.gmtime(mtime)[0:6]
    source = tmp_path / "source.txt"
    source.write_text("data", encoding="utf-8")
    os.utime(source, (mtime, mtime))
    with wheel:
        wheel.write(str(source), "source.txt")
    with zipfile.ZipFile(wheel.wheelpath) as archive:
        assert archive.getinfo("source.txt").date_time == expected
    assert wheel.timestamp(mtime) == expected


def test_wheel_timestamp_non_reproducible_missing_mtime(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    monkeypatch.setattr(time, "time", lambda: 1234567890)
    wheel = _make_writer(tmp_path, reproducible=False)
    assert wheel.timestamp() == time.gmtime(1234567890)[0:6]


@pytest.mark.parametrize("reproducible", [True, False])
def test_wheel_timestamp_clamps_epoch_beyond_zip_range(
    tmp_path, monkeypatch, reproducible
):
    # A SOURCE_DATE_EPOCH beyond 2107-12-31 23:59:59 UTC (e.g. a milliseconds-epoch
    # mistake) cannot be represented in the ZIP date format and must be clamped
    # rather than crash deep inside zipfile with a struct.error. The expected
    # value is hardcoded because time.gmtime(MAX_TIMESTAMP) overflows on 32-bit
    # time_t platforms (which is also why timestamp() must not use time.gmtime).
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(MAX_TIMESTAMP + 1))
    wheel = _make_writer(tmp_path, reproducible=reproducible)
    assert wheel.timestamp() == (2107, 12, 31, 23, 59, 59)

    # The resulting date must actually be writable to a real ZIP archive (the DOS
    # date format only stores even seconds, so the last field may round down).
    with wheel:
        wheel.writestr("data.txt", b"hello")
    with zipfile.ZipFile(wheel.wheelpath) as zf:
        assert zf.getinfo("data.txt").date_time[:5] == (2107, 12, 31, 23, 59)


def test_reproducible_epoch_non_integer_errors(monkeypatch, capsys):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1.7e9")
    with pytest.raises(SystemExit):
        get_reproducible_epoch()
    assert "SOURCE_DATE_EPOCH" in capsys.readouterr().err


def test_wheel_timestamp_non_reproducible_non_integer_epoch_errors(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "")
    wheel = _make_writer(tmp_path, reproducible=False)
    with pytest.raises(SystemExit):
        wheel.timestamp()
    assert "SOURCE_DATE_EPOCH" in capsys.readouterr().err


def test_wheel_record_without_readback(tmp_path, monkeypatch):
    wheel = _make_writer(tmp_path)
    source = tmp_path / "source"
    payload = b"abc" * 400_000
    source.write_bytes(payload)
    original_open = zipfile.ZipFile.open

    def write_only(self, name, mode="r", *args, **kwargs):
        assert mode == "w", "RECORD should not require decompressing the archive"
        return original_open(self, name, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(zipfile.ZipFile, "open", write_only)
        with wheel:
            wheel.write(str(source), "pkg/one,two")
            wheel.writestr("pkg/empty", b"")

    record = f"{wheel.dist_info}/RECORD"
    with zipfile.ZipFile(wheel.wheelpath) as zf:
        assert zf.read("pkg/one,two") == payload
        rows = list(csv.reader(zf.read(record).decode().splitlines()))
        assert [row[0] for row in rows] == zf.namelist()
        assert rows.pop() == [record, "", ""]
        for name, digest, size in rows:
            data = zf.read(name)
            sha = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
            assert digest == f"sha256={sha.rstrip(b'=').decode()}"
            assert size == str(len(data))


def test_wheel_write_normalizes_permissions(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    src = tmp_path / "src.txt"
    src.write_text("data")
    src.chmod(0o600)

    wheel = _make_writer(tmp_path)
    with wheel:
        wheel.write(str(src), "src.txt")
    with zipfile.ZipFile(wheel.wheelpath) as zf:
        info = zf.getinfo("src.txt")
        # A non-executable file normalizes to 0o644 on every platform.
        assert stat.S_IMODE(info.external_attr >> 16) == 0o644


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX permissions")
def test_wheel_write_permissions_posix(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    src = tmp_path / "exe"
    src.write_text("data")
    src.chmod(0o777)

    out_dir = tmp_path / "out"
    # Reproducible mode normalizes an executable to 0o755; otherwise the raw mode
    # is preserved.
    for reproducible, expected in [(True, 0o755), (False, 0o777)]:
        wheel = _make_writer(tmp_path, reproducible=reproducible)
        wheel.folder = out_dir / str(reproducible)
        with wheel:
            wheel.write(str(src), "exe")
        with zipfile.ZipFile(wheel.wheelpath) as zf:
            info = zf.getinfo("exe")
            assert stat.S_IMODE(info.external_attr >> 16) == expected


def test_wheel_reproducible_normalizes_generated_metadata(tmp_path, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    wheel = _make_writer(tmp_path)
    platlib = tmp_path / "platlib"
    platlib.mkdir()
    with wheel:
        wheel.build({"platlib": platlib})
    with zipfile.ZipFile(wheel.wheelpath) as zf:
        # Generated .dist-info entries are written via writestr, not write; they
        # must be normalized too in reproducible mode.
        for info in zf.infolist():
            assert stat.S_IMODE(info.external_attr >> 16) == 0o644


def test_wheel_metadata() -> None:
    metadata = scikit_build_core.build._wheelfile.WheelMetadata(
        generator="scikit-build-core 1.2.3"
    )
    assert (
        metadata.as_bytes()
        == b"Wheel-Version: 1.0\nGenerator: scikit-build-core 1.2.3\nRoot-Is-Purelib: false\n\n"
    )


def test_wheel_writer_simple(tmp_path, monkeypatch):
    metadata = StandardMetadata.from_pyproject(
        {
            "project": {
                "name": "something",
                "version": "1.2.3",
            },
        },
        metadata_version="2.3",
    )
    out_dir = tmp_path / "out"

    wheel = scikit_build_core.build._wheelfile.WheelWriter(
        metadata,
        out_dir,
        {Tag("py3", "none", "any")},
        scikit_build_core.build._wheelfile.WheelMetadata(),
        None,
    )
    wheel.wheel_metadata.generator = "scikit-build-core 1.2.3"

    monkeypatch.setenv("SOURCE_DATE_EPOCH", "315532800")
    assert wheel.timestamp() == (1980, 1, 1, 0, 0, 0)

    assert wheel.name_ver == "something-1.2.3"
    assert wheel.wheelpath.name == "something-1.2.3-py3-none-any.whl"
    assert wheel.basename == "something-1.2.3-py3-none-any"

    dist_info = wheel.dist_info_contents()
    assert dist_info == {
        "METADATA": b"Metadata-Version: 2.3\nName: something\nVersion: 1.2.3\n\n",
        "WHEEL": b"Wheel-Version: 1.0\nGenerator: scikit-build-core 1.2.3\nRoot-Is-Purelib: false\nTag: py3-none-any\n\n",
    }

    platlib = tmp_path / "platlib"

    with wheel:
        wheel.build({"platlib": platlib})

    assert (out_dir / "something-1.2.3-py3-none-any.whl").exists()

    with zipfile.ZipFile(out_dir / "something-1.2.3-py3-none-any.whl") as zf:
        assert zf.namelist() == [
            "something-1.2.3.dist-info/METADATA",
            "something-1.2.3.dist-info/WHEEL",
            "something-1.2.3.dist-info/RECORD",
        ]

        assert zf.read("something-1.2.3.dist-info/METADATA") == dist_info["METADATA"]
        assert zf.read("something-1.2.3.dist-info/WHEEL") == dist_info["WHEEL"]

        for info in zf.infolist():
            assert info.external_attr == (0o664 | stat.S_IFREG) << 16
            assert info.compress_type == zipfile.ZIP_DEFLATED


def test_wheel_writer_variant(tmp_path):
    metadata = StandardMetadata.from_pyproject(
        {
            "project": {
                "name": "something",
                "version": "1.2.3",
            },
        },
        metadata_version="2.3",
    )
    out_dir = tmp_path / "out"

    wheel = scikit_build_core.build._wheelfile.WheelWriter(
        metadata,
        out_dir,
        {Tag("py3", "none", "any")},
        scikit_build_core.build._wheelfile.WheelMetadata(),
        None,
        variant_label="cpu",
        variant_dist_info_contents=b'{"variant":"cpu"}',
    )

    assert wheel.wheelpath.name == "something-1.2.3-py3-none-any-cpu.whl"
    assert wheel.dist_info_contents()["variant.json"] == b'{"variant":"cpu"}'


def test_wheel_writer_variant_metadata_dir_conflict(tmp_path):
    metadata = StandardMetadata.from_pyproject(
        {
            "project": {
                "name": "something",
                "version": "1.2.3",
            },
        },
        metadata_version="2.3",
    )
    metadata_dir = tmp_path / "metadata"
    metadata_dir.mkdir()
    (metadata_dir / "variant.json").write_bytes(b'{"variant":"override"}')

    wheel = scikit_build_core.build._wheelfile.WheelWriter(
        metadata,
        tmp_path / "out",
        {Tag("py3", "none", "any")},
        scikit_build_core.build._wheelfile.WheelMetadata(),
        metadata_dir,
        variant_label="cpu",
        variant_dist_info_contents=b'{"variant":"cpu"}',
    )

    with pytest.raises(ValueError, match=r"variant\.json"):
        wheel.dist_info_contents()
