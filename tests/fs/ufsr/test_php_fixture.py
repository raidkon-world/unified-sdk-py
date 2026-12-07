from __future__ import annotations

import hashlib
import os

import pytest

from raidkon.unified.fs.ufsr.ufsr_fs import UfsrFs

DEFAULT_PHP_UFSR_FIXTURE = (
    "/var/www/zetep/zetep-workspace/server/module-data-bridge/php-crypt/tests/glob/stub-ufsr/app.ufsr"
)
PACK_MOUNT = "/container/app"


def resolve_php_ufsr_fixture() -> str | None:
    if os.environ.get("SKIP_UFSR_FIXTURE") == "1":
        return None
    candidate = os.environ.get("RAIDKON_UFSR_FIXTURE", DEFAULT_PHP_UFSR_FIXTURE)
    return candidate if os.path.isfile(candidate) else None


@pytest.fixture(scope="module")
def php_fixture_path() -> str:
    path = resolve_php_ufsr_fixture()
    if path is None:
        pytest.skip("PHP UFSR fixture not available (set RAIDKON_UFSR_FIXTURE)")
    return path


def test_php_packed_ufsr_cross_read(php_fixture_path: str) -> None:
    ufsr = UfsrFs.fromFile(php_fixture_path, PACK_MOUNT, False)

    assert ufsr.getImagePath() == php_fixture_path
    assert ufsr.getRootDir() == PACK_MOUNT
    assert ufsr.isOwn(f"{PACK_MOUNT}/composer.json") is True

    root_entries = list(ufsr.entities(PACK_MOUNT))
    assert len(root_entries) > 0

    file_entry = next((e for e in root_entries if ufsr.getInfo(e).isFile()), None)
    assert file_entry is not None

    content = ufsr.getContent(file_entry)
    assert content is not None
    assert len(content) > 0

    info = ufsr.getInfo(file_entry)
    assert info.getSize() is not None and info.getSize() > 0
    assert ufsr.hash(file_entry, "sha256") == hashlib.sha256(content.encode()).hexdigest()


@pytest.mark.parametrize(
    "suite",
    [
        "glob",
        "twig",
        "phpunit",
        "monolog",
        "flysystem",
        "carbon",
        "guzzle-psr7",
        "ramsey-uuid",
        "brick-math",
        "php-parser",
        "php-spreadsheet",
        "doctrine-dbal",
    ],
)
def test_php_stub_ufsr_suites_readable(suite: str) -> None:
    if os.environ.get("SKIP_UFSR_FIXTURE") == "1":
        pytest.skip("SKIP_UFSR_FIXTURE=1")
    base = "/var/www/zetep/zetep-workspace/server/module-data-bridge/php-crypt/tests"
    path = os.path.join(base, suite, "stub-ufsr", "app.ufsr")
    if not os.path.isfile(path):
        pytest.skip(f"missing fixture: {path}")
    fs = UfsrFs.fromFile(path, PACK_MOUNT, False)
    entries = list(fs.entities(PACK_MOUNT))
    assert entries, f"empty root in {suite}"
    found = False
    for entry in entries:
        if fs.getInfo(entry).isFile() and fs.getContent(entry):
            found = True
            break
    assert found, f"could not read file content in {suite}"
