"""Smoke test Cloudflare Domain Manager (tanpa jaringan / tanpa token).

Jalankan:  python test_cf_manager.py
"""

import unittest

from src.cloudflare_api import (
    CloudflareError,
    build_record_payload,
    display_record_name,
    is_apex_record,
    is_ipv4,
    is_ipv6,
    normalize_record_name,
    ttl_label,
    ttl_value,
    validate_record,
)
from src.config_manager import _decrypt_dpapi, _encrypt_dpapi, ConfigManager
from src.r2_storage import (
    R2Client,
    R2Error,
    _parse_list_buckets,
    _parse_list_objects,
    _uri_encode,
    format_size,
    sign_s3_request,
)
from src.winhost_sync import (
    collect_winhost_domains,
    find_record,
    load_winhost_token,
    looks_like_cf_api_token,
    match_zone,
    record_status_text,
    records_named,
    split_domains,
    winhost_token_note,
    zone_status_text,
)


class TestNameNormalization(unittest.TestCase):
    def test_empty_and_at_become_apex(self):
        self.assertEqual(normalize_record_name("", "example.com"), "example.com")
        self.assertEqual(normalize_record_name("@", "example.com"), "example.com")

    def test_relative_name_gets_zone_suffix(self):
        self.assertEqual(normalize_record_name("www", "example.com"), "www.example.com")
        self.assertEqual(normalize_record_name("blog.dev", "example.com"), "blog.dev.example.com")

    def test_fqdn_kept(self):
        self.assertEqual(normalize_record_name("www.example.com", "example.com"), "www.example.com")
        self.assertEqual(normalize_record_name("EXAMPLE.COM.", "example.com"), "example.com")

    def test_display_and_apex(self):
        self.assertEqual(display_record_name("example.com", "example.com"), "@")
        self.assertEqual(display_record_name("www.example.com", "example.com"), "www.example.com")
        self.assertTrue(is_apex_record("example.com", "example.com"))
        self.assertFalse(is_apex_record("www.example.com", "example.com"))


class TestIpValidation(unittest.TestCase):
    def test_ipv4(self):
        self.assertTrue(is_ipv4("192.0.2.1"))
        self.assertTrue(is_ipv4("255.255.255.255"))
        self.assertFalse(is_ipv4("999.1.1.1"))
        self.assertFalse(is_ipv4("abc"))
        self.assertFalse(is_ipv4("1.2.3"))

    def test_ipv6(self):
        self.assertTrue(is_ipv6("2001:db8::1"))
        self.assertFalse(is_ipv6("192.0.2.1"))


class TestTtl(unittest.TestCase):
    def test_roundtrip(self):
        self.assertEqual(ttl_value("1 jam (3600)"), 3600)
        self.assertEqual(ttl_value("Otomatis (1)"), 1)
        self.assertEqual(ttl_label(3600), "1 jam (3600)")
        self.assertEqual(ttl_label(1), "Otomatis (1)")
        self.assertEqual(ttl_label(999999), "Otomatis (1)")


class TestPayload(unittest.TestCase):
    def test_apex_a_record(self):
        payload = build_record_payload("A", "@", "192.0.2.1", "example.com", ttl=300, proxied=False)
        self.assertEqual(payload["type"], "A")
        self.assertEqual(payload["name"], "example.com")
        self.assertEqual(payload["content"], "192.0.2.1")
        self.assertEqual(payload["ttl"], 300)
        self.assertFalse(payload["proxied"])

    def test_proxied_forces_auto_ttl(self):
        payload = build_record_payload("A", "www", "192.0.2.1", "example.com", ttl=3600, proxied=True)
        self.assertEqual(payload["name"], "www.example.com")
        self.assertEqual(payload["ttl"], 1)
        self.assertTrue(payload["proxied"])

    def test_mx_with_priority(self):
        payload = build_record_payload(
            "MX", "@", "mail.example.com", "example.com", ttl=1, priority=10
        )
        self.assertEqual(payload["priority"], 10)
        self.assertNotIn("proxied", payload)

    def test_txt_no_priority_no_proxied(self):
        payload = build_record_payload("TXT", "@", "v=spf1 -all", "example.com")
        self.assertNotIn("priority", payload)
        self.assertNotIn("proxied", payload)


class TestValidation(unittest.TestCase):
    def test_valid_a(self):
        self.assertIsNone(validate_record("A", "www", "192.0.2.1", None))

    def test_invalid_a(self):
        self.assertIn("IPv4", validate_record("A", "www", "bukan-ip", None))

    def test_mx_needs_priority(self):
        self.assertIn("prioritas", validate_record("MX", "@", "mail.example.com", ""))

    def test_empty_content(self):
        self.assertIsNotNone(validate_record("A", "www", "   ", None))

    def test_unknown_type(self):
        self.assertIsNotNone(validate_record("NOPE", "www", "1.2.3.4", None))


class TestError(unittest.TestCase):
    def test_error_message(self):
        err = CloudflareError("[9109] Invalid access token", status_code=401)
        self.assertIn("9109", str(err))
        self.assertEqual(err.status_code, 401)


class TestConfigEncryption(unittest.TestCase):
    def test_dpapi_roundtrip(self):
        token = "cf_test_token_12345_ABCdef-xyz"
        encrypted = _encrypt_dpapi(token)
        self.assertNotEqual(encrypted, token)
        self.assertTrue(encrypted.startswith(("DPAPI:", "B64:")))
        self.assertEqual(_decrypt_dpapi(encrypted), token)

    def test_empty(self):
        self.assertEqual(_encrypt_dpapi(""), "")
        self.assertEqual(_decrypt_dpapi(""), "")


class TestWinHostSync(unittest.TestCase):
    def test_split_domains(self):
        self.assertEqual(split_domains("a.com, b.com"), ["a.com", "b.com"])
        self.assertEqual(split_domains("https://wahid.polgri.ac.id/path"), ["wahid.polgri.ac.id"])
        self.assertEqual(split_domains("A.COM; a.com, B.com"), ["a.com", "b.com"])
        self.assertEqual(split_domains(""), [])
        self.assertEqual(split_domains(None), [])

    def test_match_zone_longest_wins(self):
        zones = [
            {"id": "z1", "name": "ac.id"},
            {"id": "z2", "name": "polgri.ac.id"},
        ]
        zone = match_zone("wahid.polgri.ac.id", zones)
        self.assertEqual(zone["id"], "z2", "harus memilih zone induk terpanjang")
        self.assertEqual(match_zone("polgri.ac.id", zones)["id"], "z2")
        self.assertIsNone(match_zone("example.com", zones))
        self.assertIsNone(match_zone("", zones))

    def test_records_named_and_find(self):
        records = [
            {"id": "r1", "type": "MX", "name": "example.com", "content": "mail.example.com"},
            {"id": "r2", "type": "A", "name": "example.com", "content": "192.0.2.1"},
            {"id": "r3", "type": "A", "name": "www.example.com", "content": "192.0.2.2"},
        ]
        named = records_named("example.com", records)
        self.assertEqual(len(named), 2, "record subdomain www tidak boleh ikut")
        found = find_record("example.com", records)
        self.assertEqual(found["type"], "A", "preferensi record web (A) untuk tampilan")
        self.assertIsNone(find_record("blog.example.com", records))

    def test_status_text(self):
        zone = {"id": "z", "name": "example.com"}
        rec = {"type": "A", "name": "www.example.com", "content": "192.0.2.1", "proxied": True}
        self.assertEqual(zone_status_text(zone, True), "✓ example.com")
        self.assertEqual(zone_status_text(None, True), "✗ Tidak ada zone di akun")
        self.assertEqual(zone_status_text(None, False), "—")
        self.assertIn("✓ A → 192.0.2.1", record_status_text(rec, True))
        self.assertIn("☁", record_status_text(rec, True))
        self.assertEqual(record_status_text(None, True), "✗ Belum ada record")
        self.assertEqual(record_status_text(None, False), "—")

    def test_collect_from_temp_files(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sites = [
                {"name": "Portal", "domain": "wahid.polgri.ac.id", "kind": "static",
                 "path_alias": "portal", "is_default": True},
                {"name": "Toko", "domain": "toko.polgri.ac.id, www.toko.polgri.ac.id",
                 "kind": "php", "path_alias": "toko"},
                {"name": "Toko Cabang", "domain": "toko.polgri.ac.id", "kind": "php"},
            ]
            config = {"domain": "https://wahid.polgri.ac.id", "token_encrypted": "B64:dGVzdC10b2tlbg=="}
            sites_file = tmp / "sites.json"
            config_file = tmp / "config.json"
            sites_file.write_text(json.dumps(sites), encoding="utf-8")
            config_file.write_text(json.dumps(config), encoding="utf-8")

            entries = collect_winhost_domains(sites_file, config_file)
            domains = [e["domain"] for e in entries]
            self.assertEqual(
                domains,
                sorted(["wahid.polgri.ac.id", "toko.polgri.ac.id", "www.toko.polgri.ac.id"]),
            )
            # Domain proyek ganda digabung jadi satu entri
            toko = next(e for e in entries if e["domain"] == "toko.polgri.ac.id")
            self.assertEqual(toko["sites"], ["Toko", "Toko Cabang"])
            # Domain utama config tidak duplikat bila sudah terwakili proyek
            wahid = next(e for e in entries if e["domain"] == "wahid.polgri.ac.id")
            self.assertIn("Portal", wahid["sites"])

    def test_collect_empty_when_missing(self):
        from pathlib import Path
        entries = collect_winhost_domains(
            Path("/nonexistent/sites.json"), Path("/nonexistent/config.json")
        )
        self.assertEqual(entries, [])

    def test_collect_adds_main_domain_not_in_projects(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sites_file = tmp / "sites.json"
            config_file = tmp / "config.json"
            sites_file.write_text(
                json.dumps([{"name": "A", "domain": "a.example.com", "kind": "static"}]),
                encoding="utf-8",
            )
            config_file.write_text(
                json.dumps({"domain": "https://utama.example.com"}), encoding="utf-8"
            )
            entries = collect_winhost_domains(sites_file, config_file)
            domains = [e["domain"] for e in entries]
            self.assertIn("utama.example.com", domains)
            main = next(e for e in entries if e["domain"] == "utama.example.com")
            self.assertEqual(main["source"], "main")
            self.assertEqual(main["kind"], "main")

    # -------------------------------------------- validasi token WinHost/CF
    @staticmethod
    def _tunnel_token() -> str:
        """Token tunnel cloudflared seperti yang disimpan WinHost (base64 JSON)."""
        import base64
        import json

        payload = json.dumps(
            {"a": "28e0af3badc38ba1827b1e96ba52040d", "s": "AAAA", "t": "6a282a5e-1a2f"}
        ).encode()
        return base64.urlsafe_b64encode(payload).decode().rstrip("=")

    def test_looks_like_cf_api_token(self):
        # Ditolak: token tunnel cloudflared
        self.assertFalse(looks_like_cf_api_token(self._tunnel_token()))
        # Ditolak: JWT
        self.assertFalse(looks_like_cf_api_token("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc"))
        # Ditolak: spasi/kontrol, terlalu pendek, terlalu panjang
        self.assertFalse(looks_like_cf_api_token("abc def ghij klmno pqrst uvwxy"))
        self.assertFalse(looks_like_cf_api_token("pendek"))
        self.assertFalse(looks_like_cf_api_token("x" * 80))
        # Diterima: bentuk API token Cloudflare
        self.assertTrue(looks_like_cf_api_token("cfut_" + "a1b2c3d4" * 5))
        self.assertTrue(looks_like_cf_api_token("0123456789abcdef" * 2 + "012345"))

    def test_load_winhost_token_rejects_tunnel_token(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            config_file.write_text(
                json.dumps({"token_encrypted": _encrypt_dpapi(self._tunnel_token())}),
                encoding="utf-8",
            )
            self.assertEqual(load_winhost_token(config_file), "")
            note = winhost_token_note(config_file)
            self.assertIn("tunnel", note, "pesan harus menyebut token tunnel")

    def test_load_winhost_token_prefers_cf_api_field(self):
        import json
        import tempfile
        from pathlib import Path

        valid = "cfut_" + "f0e1d2c3" * 5
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "config.json"
            # token_encrypted = tunnel (ditolak), cf_api_token_encrypted = asli (dipakai)
            config_file.write_text(
                json.dumps(
                    {
                        "token_encrypted": _encrypt_dpapi(self._tunnel_token()),
                        "cf_api_token_encrypted": _encrypt_dpapi(valid),
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(load_winhost_token(config_file), valid)
            self.assertIn("ada", winhost_token_note(config_file))

    def test_load_winhost_token_empty_config(self):
        from pathlib import Path
        self.assertEqual(load_winhost_token(Path("/nonexistent/config.json")), "")
        self.assertIn("tidak ada", winhost_token_note(Path("/nonexistent/config.json")))


class TestR2Storage(unittest.TestCase):
    def test_sign_s3_request_structure(self):
        from datetime import datetime, timezone

        now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        payload = b"hello"
        headers = sign_s3_request(
            "GET",
            "https://acct.r2.cloudflarestorage.com/bucket?list-type=2&prefix=a%20b",
            "AKIAEXAMPLE",
            "secret123",
            payload=payload,
            now=now,
        )
        auth = headers["Authorization"]
        self.assertTrue(auth.startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/"))
        self.assertIn("/auto/s3/aws4_request", auth)
        self.assertIn("SignedHeaders=", auth)
        self.assertIn("Signature=", auth)
        sig = auth.split("Signature=")[1]
        self.assertEqual(len(sig), 64, "signature harus 64 hex chars")
        self.assertRegex(sig, r"^[0-9a-f]{64}$")
        self.assertEqual(headers["x-amz-date"], "20260102T030405Z")
        import hashlib

        self.assertEqual(headers["x-amz-content-sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(headers["host"], "acct.r2.cloudflarestorage.com")

    def test_sign_differs_by_secret_and_method(self):
        from datetime import datetime, timezone

        now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        url = "https://acct.r2.cloudflarestorage.com/b"
        a = sign_s3_request("GET", url, "AK", "satu", now=now)
        b = sign_s3_request("GET", url, "AK", "dua", now=now)
        c = sign_s3_request("PUT", url, "AK", "satu", now=now)
        sig = lambda h: h["Authorization"].split("Signature=")[1]
        self.assertNotEqual(sig(a), sig(b), "secret berbeda -> signature berbeda")
        self.assertNotEqual(sig(a), sig(c), "method berbeda -> signature berbeda")

    def test_parse_list_buckets(self):
        xml = """<?xml version="1.0"?>
        <ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
          <Owner><ID>x</ID></Owner>
          <Buckets>
            <Bucket><Name>assets</Name><CreationDate>2026-01-01T00:00:00Z</CreationDate></Bucket>
            <Bucket><Name>backup</Name><CreationDate>2026-02-01T00:00:00Z</CreationDate></Bucket>
          </Buckets>
        </ListAllMyBucketsResult>"""
        buckets = _parse_list_buckets(xml)
        self.assertEqual([b["name"] for b in buckets], ["assets", "backup"])
        self.assertEqual(buckets[0]["created"], "2026-01-01T00:00:00Z")

    def test_parse_list_objects(self):
        xml = """<?xml version="1.0"?>
        <ListBucketResult>
          <Name>assets</Name>
          <Prefix>img/</Prefix>
          <IsTruncated>true</IsTruncated>
          <NextContinuationToken>TOKEN123</NextContinuationToken>
          <CommonPrefixes><Prefix>img/2026/</Prefix></CommonPrefixes>
          <Contents>
            <Key>img/logo.png</Key><Size>2048</Size>
            <LastModified>2026-03-01T10:00:00Z</LastModified>
          </Contents>
          <Contents>
            <Key>img/</Key><Size>0</Size>
            <LastModified>2026-03-01T10:00:00Z</LastModified>
          </Contents>
        </ListBucketResult>"""
        page = _parse_list_objects(xml)
        self.assertEqual(page["prefixes"], ["img/2026/"])
        self.assertEqual([o["key"] for o in page["objects"]], ["img/logo.png", "img/"])
        self.assertEqual(page["objects"][0]["size"], 2048)
        self.assertEqual(page["next_token"], "TOKEN123")

    def test_parse_invalid_xml_returns_empty(self):
        self.assertEqual(_parse_list_buckets("bukan xml"), [])
        page = _parse_list_objects("<ListBucketResult>")
        self.assertEqual(page["objects"], [])

    def test_uri_encode(self):
        self.assertEqual(_uri_encode("a b/c.txt"), "a%20b/c.txt")
        self.assertEqual(_uri_encode("folder/", safe=""), "folder%2F")
        self.assertEqual(_uri_encode("nama-file_1.~x", safe=""), "nama-file_1.~x")

    def test_format_size(self):
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(2048), "2.0 KB")
        self.assertEqual(format_size(5 * 1024 * 1024), "5.0 MB")
        self.assertEqual(format_size("bukan angka"), "?")

    def test_r2_error_from_xml(self):
        import requests as _requests

        resp = _requests.Response()
        resp.status_code = 403
        resp._content = b"<Error><Code>AccessDenied</Code><Message>Access Denied</Message></Error>"
        resp.headers["content-type"] = "text/xml"
        with self.assertRaises(R2Error) as ctx:
            from src import r2_storage

            raise r2_storage._xml_error(resp)
        self.assertEqual(ctx.exception.code, "AccessDenied")
        self.assertIn("Kredensial R2 ditolak", ctx.exception.message)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_config_r2_credentials_roundtrip(self):
        cfg = ConfigManager()
        cfg.config = dict(ConfigManager.DEFAULT_CONFIG)  # jangan sentuh config asli
        self.assertFalse(cfg.has_r2_credentials)
        cfg.r2_credentials = {
            "account_id": "28e0af3badc38ba1827b1e96ba52040d",
            "access_key_id": "abc123",
            "secret": "s3cr3t-value",
        }
        cfg.save = lambda: None  # jangan tulis ke disk
        self.assertTrue(cfg.has_r2_credentials)
        creds = cfg.r2_credentials
        self.assertEqual(creds["account_id"], "28e0af3badc38ba1827b1e96ba52040d")
        self.assertEqual(creds["access_key_id"], "abc123")
        self.assertEqual(creds["secret"], "s3cr3t-value")
        # Tersimpan terenkripsi, bukan teks polos
        self.assertNotEqual(cfg.config["r2_secret_encrypted"], "s3cr3t-value")
        self.assertTrue(str(cfg.config["r2_secret_encrypted"]).startswith(("DPAPI:", "B64:")))

    def test_r2_client_endpoint(self):
        client = R2Client("acct123", "key", "secret")
        self.assertEqual(client._url("/"), "https://acct123.r2.cloudflarestorage.com/")
        self.assertEqual(
            client._object_path("bkt", "folder/file name.txt"),
            "/bkt/folder/file%20name.txt",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
