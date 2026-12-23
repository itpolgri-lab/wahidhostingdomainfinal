"""Client API Cloudflare v4 untuk mengelola domain (zone) dan DNS record.

Token dipakai sebagai Bearer token. Endpoint yang dipakai:
- GET  /user/tokens/verify               -> verifikasi token
- GET  /user                             -> identitas pemilik token (opsional)
- GET  /accounts                         -> daftar akun yang bisa diakses token
- GET  /zones                            -> daftar domain (zone) di akun
- POST /zones                            -> tambah domain baru ke akun
- PATCH /zones/{id}                      -> jeda/aktifkan zone
- GET  /zones/{id}/nameservers           -> nameserver zone
- GET  /zones/{id}/dns_records           -> daftar record DNS (domain utama & subdomain)
- POST /zones/{id}/dns_records           -> tambah record
- PUT  /zones/{id}/dns_records/{rec_id}  -> ubah record
- DELETE /zones/{id}/dns_records/{rec_id}-> hapus record
- GET  /accounts/{id}/workers/scripts    -> daftar Worker
- GET  /accounts/{id}/workers/domains    -> domain custom yang menempel ke Worker
- GET  /accounts/{id}/workers/subdomain  -> subdomain *.workers.dev akun
- GET  /accounts/{id}/pages/projects     -> proyek Cloudflare Pages
- GET  /zones/{id}/workers/routes        -> route Worker per zone
- GET  /accounts/{id}/storage/kv/namespaces           -> daftar namespace KV
- GET  .../namespaces/{ns}/keys          -> daftar key (prefix + cursor)
- GET/PUT/DELETE .../namespaces/{ns}/values/{key}     -> isi key KV

Izin token minimal: Zone:Read + DNS:Edit.
Untuk menambah/menjeda zone juga butuh Zone:Zone:Edit (Edit).
Halaman Workers & Pages butuh: Account:Read + Workers Scripts:Read + Pages:Read.
Halaman KV butuh: Workers KV Storage:Read + Workers KV Storage:Edit.
(R2 tidak memakai API ini — lihat modul r2_storage.py / S3 API.)
"""

from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import quote

import requests

API_BASE = "https://api.cloudflare.com/client/v4"
MAX_PAGES = 100  # pembatas pagination agar tidak lari tak terbatas


class CloudflareError(Exception):
    """Error dari API Cloudflare (token salah, izin kurang, rate limit, dsb.)."""

    def __init__(self, message: str, errors: Optional[list] = None, status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []
        self.status_code = status_code


def normalize_record_name(name: str, zone_name: str) -> str:
    """Normalisasi nama record menjadi FQDN yang diterima API Cloudflare.

    - "@" / kosong        -> nama zone (domain utama / apex)
    - "www"               -> "www.example.com"
    - "www.example.com"   -> dipertahankan
    """
    raw = (name or "").strip().rstrip(".").lower()
    zone = (zone_name or "").strip().rstrip(".").lower()
    if not raw or raw == "@":
        return zone or raw
    if zone and (raw == zone or raw.endswith("." + zone)):
        return raw
    if zone:
        return f"{raw}.{zone}"
    return raw


def display_record_name(name: str, zone_name: str) -> str:
    """Nama tampilan di tabel: '@' untuk domain utama, FQDN untuk subdomain."""
    raw = (name or "").strip().rstrip(".").lower()
    zone = (zone_name or "").strip().rstrip(".").lower()
    if zone and raw == zone:
        return "@"
    return raw


def is_apex_record(name: str, zone_name: str) -> bool:
    return (name or "").strip().rstrip(".").lower() == (zone_name or "").strip().rstrip(".").lower()


def is_ipv4(value: str) -> bool:
    parts = (value or "").strip().split(".")
    if len(parts) != 4:
        return False
    for part in parts:
        if not part.isdigit() or not 0 <= int(part) <= 255 or (len(part) > 1 and part[0] == "0"):
            return False
    return True


def is_ipv6(value: str) -> bool:
    value = (value or "").strip()
    if ":" not in value or any(c not in "0123456789abcdefABCDEF:." for c in value):
        return False
    return value.count(":") >= 2


def ttl_value(label: str) -> int:
    """Konversi label TTL ('5 menit (300)') menjadi angka detik."""
    import re
    match = re.search(r"\((\d+)\)", label or "")
    return int(match.group(1)) if match else 1


def ttl_label(value: int) -> str:
    """Konversi angka detik TTL menjadi label opsi."""
    for label in TTL_OPTIONS:
        if ttl_value(label) == int(value or 1):
            return label
    return TTL_OPTIONS[0]


TTL_OPTIONS = [
    "Otomatis (1)",
    "1 menit (60)",
    "5 menit (300)",
    "15 menit (900)",
    "30 menit (1800)",
    "1 jam (3600)",
    "2 jam (7200)",
    "4 jam (14400)",
    "8 jam (28800)",
    "12 jam (43200)",
    "1 hari (86400)",
]

RECORD_TYPES = ["A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA", "PTR"]
PROXIED_TYPES = {"A", "AAAA", "CNAME"}
PRIORITY_TYPES = {"MX", "SRV"}


class CloudflareClient:
    """Pembungkus ringkas REST API Cloudflare (satu token = satu sesi)."""

    def __init__(self, token: str, timeout: int = 25):
        self.token = (token or "").strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "Wahid-CF-Domain-Manager/1.0",
        })

    # ------------------------------------------------------------------ core
    def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        body: Optional[dict] = None,
    ) -> dict:
        url = API_BASE + path
        try:
            resp = self.session.request(method, url, params=params, json=body, timeout=self.timeout)
        except requests.RequestException as ex:
            raise CloudflareError(f"Gagal terhubung ke api.cloudflare.com: {ex}") from ex

        try:
            data = resp.json()
        except ValueError:
            raise CloudflareError(
                f"Respons bukan JSON (HTTP {resp.status_code}).", status_code=resp.status_code
            )

        if not isinstance(data, dict):
            raise CloudflareError(
                f"Respons tidak valid (HTTP {resp.status_code}).", status_code=resp.status_code
            )

        if not data.get("success", False):
            errors = data.get("errors") or []
            parts: List[str] = []
            for err in errors[:5]:
                if isinstance(err, dict):
                    code = err.get("code")
                    msg = err.get("message") or ""
                    parts.append(f"[{code}] {msg}" if code else str(msg))
                else:
                    parts.append(str(err))
            message = "; ".join(parts) or f"Permintaan ditolak (HTTP {resp.status_code})."
            if resp.status_code == 429:
                message = "Rate limit Cloudflare tercapai, coba lagi beberapa saat. " + message
            elif resp.status_code == 403:
                message = "Token tidak punya izin untuk sumber daya ini. " + message
            elif resp.status_code == 400 and not errors:
                message = f"Permintaan ditolak (HTTP 400): {message}"
            raise CloudflareError(message, errors=errors, status_code=resp.status_code)
        return data

    # ------------------------------------------------------- akun & token
    def verify_token(self) -> dict:
        """GET /user/tokens/verify -> {'id':..., 'status':'active', ...}"""
        return self._request("GET", "/user/tokens/verify").get("result") or {}

    def current_user(self) -> dict:
        """GET /user -> identitas pemilik token (email). Bila gagal, biarkan kosong."""
        return self._request("GET", "/user").get("result") or {}

    def list_accounts(self) -> list:
        return self._request("GET", "/accounts", params={"per_page": 50}).get("result") or []

    # ------------------------------------------------------------ zone
    def list_zones(self, page: int = 1, per_page: int = 50, name: Optional[str] = None) -> dict:
        params: Dict[str, Any] = {"page": page, "per_page": per_page}
        if name:
            params["name"] = name.strip().lower()
        return self._request("GET", "/zones", params=params)

    def iter_zones(self, name: Optional[str] = None) -> Iterator[dict]:
        """Iterasi semua zone (domain) di akun, mengikuti pagination."""
        page = 1
        while page <= MAX_PAGES:
            data = self.list_zones(page=page, name=name)
            result = data.get("result") or []
            yield from result
            info = data.get("result_info") or {}
            total_pages = int(info.get("total_pages") or 1)
            if page >= total_pages or not result:
                break
            page += 1

    def get_zone(self, zone_id: str) -> dict:
        return self._request("GET", f"/zones/{zone_id}").get("result") or {}

    def zone_nameservers(self, zone_id: str) -> list:
        return self._request("GET", f"/zones/{zone_id}/nameservers").get("result") or []

    def create_zone(self, name: str, account_id: Optional[str] = None, jump_start: bool = True) -> dict:
        body: Dict[str, Any] = {
            "name": (name or "").strip().rstrip(".").lower(),
            "jump_start": bool(jump_start),
        }
        if account_id:
            body["account"] = {"id": account_id}
        return self._request("POST", "/zones", body=body).get("result") or {}

    def set_zone_paused(self, zone_id: str, paused: bool) -> dict:
        return self._request("PATCH", f"/zones/{zone_id}", body={"paused": bool(paused)}).get("result") or {}

    # ------------------------------------------------------- DNS record
    def list_dns_records(
        self,
        zone_id: str,
        page: int = 1,
        per_page: int = 100,
        name: Optional[str] = None,
        record_type: Optional[str] = None,
    ) -> dict:
        params: Dict[str, Any] = {"page": page, "per_page": per_page}
        if name:
            params["name"] = name.strip()
        if record_type:
            params["type"] = record_type.strip().upper()
        return self._request("GET", f"/zones/{zone_id}/dns_records", params=params)

    def iter_dns_records(
        self,
        zone_id: str,
        name: Optional[str] = None,
        record_type: Optional[str] = None,
    ) -> Iterator[dict]:
        """Iterasi semua record DNS zone (domain utama + seluruh subdomain)."""
        page = 1
        while page <= MAX_PAGES:
            data = self.list_dns_records(zone_id, page=page, name=name, record_type=record_type)
            result = data.get("result") or []
            yield from result
            info = data.get("result_info") or {}
            total_pages = int(info.get("total_pages") or 1)
            if page >= total_pages or not result:
                break
            page += 1

    def create_dns_record(self, zone_id: str, record: dict) -> dict:
        return self._request("POST", f"/zones/{zone_id}/dns_records", body=record).get("result") or {}

    def update_dns_record(self, zone_id: str, record_id: str, record: dict) -> dict:
        return self._request(
            "PUT", f"/zones/{zone_id}/dns_records/{record_id}", body=record
        ).get("result") or {}

    def delete_dns_record(self, zone_id: str, record_id: str) -> bool:
        self._request("DELETE", f"/zones/{zone_id}/dns_records/{record_id}")
        return True

    # ------------------------------------------------------- Workers & Pages
    def _iter_paged(self, path: str, params: Optional[dict] = None) -> Iterator[dict]:
        """Iterasi generik dengan pagination (result + result_info)."""
        page = 1
        per_page = int((params or {}).get("per_page", 50))
        while page <= MAX_PAGES:
            merged: Dict[str, Any] = dict(params or {})
            merged.update({"page": page, "per_page": per_page})
            data = self._request("GET", path, params=merged)
            result = data.get("result") or []
            yield from result
            info = data.get("result_info") or {}
            total_pages = int(info.get("total_pages") or 1)
            if page >= total_pages or not result:
                break
            page += 1

    def iter_worker_scripts(self, account_id: str) -> Iterator[dict]:
        """Daftar Worker di akun (butuh izin Workers Scripts:Read)."""
        return self._iter_paged(f"/accounts/{account_id}/workers/scripts")

    def iter_worker_domains(self, account_id: str) -> Iterator[dict]:
        """Domain custom yang menempel ke Worker (workers/domains)."""
        return self._iter_paged(f"/accounts/{account_id}/workers/domains")

    def workers_subdomain(self, account_id: str) -> dict:
        """Subdomain *.workers.dev akun. Kosong bila izin tidak ada."""
        try:
            return (
                self._request("GET", f"/accounts/{account_id}/workers/subdomain").get("result")
                or {}
            )
        except CloudflareError:
            return {}

    def iter_pages_projects(self, account_id: str) -> Iterator[dict]:
        """Proyek Cloudflare Pages beserta subdomain/domainnya (butuh izin Pages:Read)."""
        return self._iter_paged(f"/accounts/{account_id}/pages/projects")

    def iter_zone_workers_routes(self, zone_id: str) -> Iterator[dict]:
        """Route Worker di zone (mis. example.com/* -> nama-worker)."""
        return self._iter_paged(f"/zones/{zone_id}/workers/routes")

    # ------------------------------------------------------------- Workers KV
    def iter_kv_namespaces(self, account_id: str) -> Iterator[dict]:
        """Daftar namespace Workers KV (butuh izin Workers KV Storage:Read)."""
        return self._iter_paged(f"/accounts/{account_id}/storage/kv/namespaces")

    def iter_kv_keys(
        self, account_id: str, namespace_id: str, prefix: str = ""
    ) -> Iterator[dict]:
        """Daftar key dalam namespace (mengikuti cursor pagination)."""
        cursor = ""
        for _ in range(MAX_PAGES):
            params: Dict[str, Any] = {"per_page": 100}
            if prefix:
                params["prefix"] = prefix
            if cursor:
                params["cursor"] = cursor
            data = self._request(
                "GET",
                f"/accounts/{account_id}/storage/kv/namespaces/{namespace_id}/keys",
                params=params,
            )
            yield from data.get("result") or []
            info = data.get("result_info") or {}
            cursor = str(info.get("cursor") or "")
            if not cursor:
                break

    def _kv_value_url(self, account_id: str, namespace_id: str, key: str) -> str:
        return (
            f"/accounts/{account_id}/storage/kv/namespaces/{namespace_id}"
            f"/values/{quote(key, safe='')}"
        )

    def _request_raw(
        self,
        method: str,
        path: str,
        data: Optional[bytes] = None,
        headers: Optional[dict] = None,
    ) -> requests.Response:
        """Request yang responsnya bukan envelope JSON standar (mis. isi value KV)."""
        url = API_BASE + path
        try:
            resp = self.session.request(
                method, url, data=data, headers=headers or {}, timeout=self.timeout
            )
        except requests.RequestException as ex:
            raise CloudflareError(f"Gagal terhubung ke api.cloudflare.com: {ex}") from ex
        if resp.status_code >= 400:
            try:
                payload = resp.json()
                errors = payload.get("errors") or []
                parts = [
                    f"[{e.get('code')}] {e.get('message')}"
                    if isinstance(e, dict)
                    else str(e)
                    for e in errors[:5]
                ]
                message = "; ".join(parts) or f"Permintaan ditolak (HTTP {resp.status_code})."
            except ValueError:
                message = f"Permintaan ditolak (HTTP {resp.status_code})."
            if resp.status_code == 403:
                message = "Token tidak punya izin untuk sumber daya ini. " + message
            raise CloudflareError(message, status_code=resp.status_code)
        return resp

    def get_kv_value(self, account_id: str, namespace_id: str, key: str) -> str:
        """Baca isi value sebuah key KV sebagai teks (binary -> UTF-8 replace)."""
        resp = self._request_raw("GET", self._kv_value_url(account_id, namespace_id, key))
        return resp.content.decode("utf-8", errors="replace")

    def put_kv_value(self, account_id: str, namespace_id: str, key: str, value: str) -> None:
        """Tulis/overwrite value sebuah key KV."""
        self._request_raw(
            "PUT",
            self._kv_value_url(account_id, namespace_id, key),
            data=(value or "").encode("utf-8"),
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )

    def delete_kv_value(self, account_id: str, namespace_id: str, key: str) -> None:
        """Hapus sebuah key KV beserta value-nya."""
        self._request_raw("DELETE", self._kv_value_url(account_id, namespace_id, key))


def build_record_payload(
    record_type: str,
    name: str,
    content: str,
    zone_name: str,
    ttl: int = 1,
    proxied: bool = False,
    priority: Optional[int] = None,
) -> Dict[str, Any]:
    """Susun body JSON untuk membuat/mengubah DNS record sesuai aturan Cloudflare."""
    rtype = (record_type or "A").strip().upper()
    payload: Dict[str, Any] = {
        "type": rtype,
        "name": normalize_record_name(name, zone_name),
        "content": (content or "").strip(),
    }
    if rtype in PROXIED_TYPES:
        payload["proxied"] = bool(proxied)
        # Record yang di-proxy wajib memakai TTL otomatis.
        payload["ttl"] = 1 if proxied else int(ttl or 1)
    else:
        payload["ttl"] = int(ttl or 1)
    if rtype in PRIORITY_TYPES and priority is not None:
        payload["priority"] = int(priority)
    return payload


def validate_record(record_type: str, name: str, content: str, priority: Optional[str]) -> Optional[str]:
    """Validasi sisi klien sebelum dikirim ke API. Mengembalikan pesan error atau None."""
    rtype = (record_type or "").strip().upper()
    if rtype not in RECORD_TYPES:
        return "Tipe record tidak dikenal."
    # Nama kosong atau "@" dianggap domain utama (apex) oleh normalize_record_name.
    if not (content or "").strip():
        return "Nilai (content) record wajib diisi."

    content = content.strip()
    if rtype == "A" and not is_ipv4(content):
        return "Nilai record A harus berupa alamat IPv4 yang valid, mis. 192.0.2.1"
    if rtype == "AAAA" and not is_ipv6(content):
        return "Nilai record AAAA harus berupa alamat IPv6 yang valid, mis. 2001:db8::1"
    if rtype in ("CNAME", "NS") and (" " in content or content.endswith(".")):
        # CNAME tidak boleh menunjuk ke dirinya sendiri dan tidak boleh ada spasi
        if " " in content:
            return f"Nilai record {rtype} tidak boleh mengandung spasi."
    if rtype in PRIORITY_TYPES:
        if priority is None or str(priority).strip() == "":
            return f"Record {rtype} wajib memiliki angka prioritas (mis. 10)."
        try:
            value = int(str(priority).strip())
        except ValueError:
            return "Prioritas harus berupa angka."
        if not 0 <= value <= 65535:
            return "Prioritas harus antara 0 dan 65535."
    if rtype == "MX" and (" " in content or "/" in content):
        return "Nilai MX harus berupa nama server mail saja (mis. mail.example.com)."
    return None
