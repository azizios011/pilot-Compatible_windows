from __future__ import annotations

from pilot.axeane.helpers.doctor import _read_pins


def test_doctor_reads_setup_version_defaults(tmp_path):
    common = tmp_path / "common.sh"
    common.write_text(
        'export MARIADB_VERSION="${MARIADB_VERSION:-11.8.6}"\n'
        'export REDIS_VERSION="${REDIS_VERSION:-8.0.5}"\n',
        encoding="utf-8",
    )

    assert _read_pins(common) == {"MARIADB_VERSION": "11.8.6", "REDIS_VERSION": "8.0.5"}
