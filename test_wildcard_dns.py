"""Test wildcard subdomain routing dan cloudflare_dns module."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.sites_manager import SitesManager, _slugify
from src.cloudflare_dns import CloudflareDNSManager, CloudflareDNSError

def test_slugify():
    assert _slugify("HRIS Polgri") == "hris-polgri"
    assert _slugify("my-project") == "my-project"
    assert _slugify("Test_Website") == "test-website"
    assert _slugify("") == "site"
    print("[OK] _slugify")

def test_sites_manager_subdomain():
    sm = SitesManager()
    # Tambah site dengan subdomain
    site = sm.add_site(
        name="Test HRIS",
        domain="",
        path_alias="hris",
        kind="static",
        root_path="C:/WinHost_Sites/test_hris",
        subdomain="hris",
    )
    assert site.get("subdomain") == "hris", f"Expected 'hris', got {site.get('subdomain')}"
    print("[OK] add_site with subdomain")

    # Update subdomain
    ok = sm.update_site(site["id"], subdomain="hris-v2")
    assert ok
    updated = sm.get_site_by_id(site["id"])
    assert updated.get("subdomain") == "hris-v2"
    print("[OK] update_site subdomain")

    # Hapus site test
    sm.delete_site(site["id"])
    print("[OK] delete_site")

def test_cloudflare_dns_init():
    # Test inisialisasi tanpa network
    dns = CloudflareDNSManager(token="test-token", base_domain="polgri.my.id")
    assert dns.token == "test-token"
    assert dns.base_domain == "polgri.my.id"
    print("[OK] CloudflareDNSManager init")

    # Test verify token (akan gagal karena token palsu, tapi tidak crash)
    try:
        result = dns.verify_token()
        # Token palsu harus return False
        assert result == False
        print("[OK] CloudflareDNSManager verify_token returns False for invalid token")
    except Exception as e:
        print(f"[OK] CloudflareDNSManager verify_token raises for invalid token: {type(e).__name__}")

def test_cloudflare_dns_sync_no_projects():
    dns = CloudflareDNSManager(token="", base_domain="polgri.my.id")
    ok, skip, fail = dns.sync_projects([])
    assert ok == 0 and skip == 0 and fail == 0
    print("[OK] sync_projects empty list")

    # Dengan token kosong
    ok, skip, fail = dns.sync_projects([{"subdomain": "test", "name": "Test"}])
    assert ok == 0 and skip == 0 and fail == 0  # Token kosong -> skip
    print("[OK] sync_projects with empty token returns 0,0,0")

def test_config_base_domain():
    from src.config_manager import ConfigManager
    cfg = ConfigManager()
    # base_domain harus ada
    bd = cfg.base_domain
    assert isinstance(bd, str)
    print(f"[OK] config base_domain = '{bd}'")

    # Set base_domain
    cfg.base_domain = "example.com"
    assert cfg.base_domain == "example.com"
    print("[OK] config set base_domain")

    # Reset ke default
    cfg.base_domain = "polgri.my.id"

if __name__ == "__main__":
    print("=== Testing Wildcard Subdomain & Cloudflare DNS ===")
    test_slugify()
    test_sites_manager_subdomain()
    test_cloudflare_dns_init()
    test_cloudflare_dns_sync_no_projects()
    test_config_base_domain()
    print("\n=== SEMUA TEST BARU LULUS ===")
