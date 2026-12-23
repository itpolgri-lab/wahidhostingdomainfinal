"""Test TunnelAutoManager - otomasi subdomain per proyek."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from src.tunnel_auto import TunnelAutoManager


class _TestTunnelAuto(TunnelAutoManager):
    """TunnelAutoManager dengan config di direktori sementara."""
    def __init__(self, tmp_dir: Path):
        super().__init__(cloudflared_path="cloudflared.exe", tunnel_name="test-tunnel")
        self._tmp = tmp_dir

    @property
    def config_dir(self) -> Path:
        return self._tmp

    @property
    def config_file(self) -> Path:
        return self._tmp / "config.yml"


def test_config_read_write():
    ta = _TestTunnelAuto(Path(tempfile.mkdtemp()))

    # Baca config yang belum ada
    hosts = ta.read_ingress_hosts()
    assert hosts == [], f"Expected empty, got {hosts}"
    print("[OK] read_ingress_hosts empty config")

    # Tambah hostname
    ok = ta.add_hostname("test1.example.com")
    assert ok, "add_hostname should return True"
    print("[OK] add_hostname")

    # Baca kembali
    hosts = ta.read_ingress_hosts()
    assert "test1.example.com" in hosts, f"Expected test1.example.com in {hosts}"
    print("[OK] read_ingress_hosts after add")

    # Duplikat tidak error
    ok = ta.add_hostname("test1.example.com")
    assert ok, "add_hostname duplicate should return True"
    print("[OK] add_hostname duplicate")

    # Tambah hostname kedua
    ok = ta.add_hostname("test2.example.com")
    assert ok
    hosts = ta.read_ingress_hosts()
    assert "test2.example.com" in hosts
    print("[OK] add_hostname second")

    # Verifikasi format config.yml
    content = ta.config_file.read_text(encoding="utf-8")
    assert "test1.example.com" in content
    assert "test2.example.com" in content
    assert "http://localhost:8000" in content
    assert "http_status:404" in content
    print("[OK] config.yml format valid")

    # Hapus hostname
    ok = ta.remove_hostname("test1.example.com")
    assert ok, "remove_hostname should return True"
    hosts = ta.read_ingress_hosts()
    assert "test1.example.com" not in hosts, f"Should be removed: {hosts}"
    assert "test2.example.com" in hosts, "test2 should still exist"
    print("[OK] remove_hostname")

    # Hapus hostname tidak ada
    ok = ta.remove_hostname("nonexistent.example.com")
    assert not ok, "remove_hostname nonexistent should return False"
    print("[OK] remove_hostname nonexistent")


def test_sync_project():
    ta = _TestTunnelAuto(Path(tempfile.mkdtemp()))

    ok = ta.sync_project("mysub", "example.com")
    assert ok, "sync_project should return True"
    hosts = ta.read_ingress_hosts()
    assert "mysub.example.com" in hosts, f"Expected mysub.example.com in {hosts}"
    print("[OK] sync_project adds hostname")

    ok = ta.unsync_project("mysub", "example.com")
    assert ok, "unsync_project should return True"
    hosts = ta.read_ingress_hosts()
    assert "mysub.example.com" not in hosts, "Should be removed"
    print("[OK] unsync_project removes hostname")


def test_sync_all():
    ta = _TestTunnelAuto(Path(tempfile.mkdtemp()))

    count = ta.sync_all(["sub1", "sub2", "sub3"], "example.com", restart=False)
    assert count == 3, f"Expected 3, got {count}"
    hosts = ta.read_ingress_hosts()
    for s in ["sub1", "sub2", "sub3"]:
        assert f"{s}.example.com" in hosts, f"{s}.example.com should exist"
    print("[OK] sync_all 3 subdomains")

    for s in ["sub1", "sub2", "sub3"]:
        ta.remove_hostname(f"{s}.example.com")
    print("[OK] cleanup")


def test_empty_domain():
    ta = _TestTunnelAuto(Path(tempfile.mkdtemp()))

    ok = ta.sync_project("sub", "")
    assert not ok, "sync_project with empty base should return False"
    ok = ta.sync_project("", "example.com")
    assert not ok, "sync_project with empty sub should return False"
    print("[OK] sync_project empty domain/sub")


def test_case_insensitive():
    ta = _TestTunnelAuto(Path(tempfile.mkdtemp()))

    ta.add_hostname("MySub.Example.COM")
    hosts = ta.read_ingress_hosts()
    assert "mysub.example.com" in hosts, f"Expected lowercase: {hosts}"
    print("[OK] hostname normalized to lowercase")

    ok = ta.remove_hostname("MYSUB.EXAMPLE.COM")
    assert ok, "remove should work case-insensitive"
    print("[OK] remove case-insensitive")


if __name__ == "__main__":
    print("=== Testing TunnelAutoManager ===")
    test_config_read_write()
    test_sync_project()
    test_sync_all()
    test_empty_domain()
    test_case_insensitive()
    print("\n=== SEMUA TEST TunnelAutoManager LULUS ===")
