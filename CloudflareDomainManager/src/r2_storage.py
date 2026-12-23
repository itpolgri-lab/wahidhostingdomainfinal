"""Klien object storage R2 Cloudflare lewat S3 API (murni stdlib + requests).

R2 TIDAK memakai API token Cloudflare biasa — operasi object (list/upload/
download/hapus) memakai S3 API dengan kredensial R2 yang dibuat di dashboard:

    dash.cloudflare.com -> R2 -> Manage R2 API Tokens -> Create API Token
    (pilih Object Read & Write, lalu salin Access Key ID + Secret Access Key)

Endpoint:  https://{account_id}.r2.cloudflarestorage.com
Region:    "auto" (khusus R2)

Tanda tangan request memakai AWS Signature V4 (service "s3", region "auto").
Daftar bucket/object berupa XML S3 standar yang diurai dengan ElementTree.
"""

import hashlib
import hmac
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import quote, urlparse

import requests


class R2Error(Exception):
    """Error dari S3 API R2 (kredensial salah, bucket tidak ada, dsb.)."""

    def __init__(self, message: str, code: str = "", status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def _uri_encode(value: str, safe: str = "/") -> str:
    """Percent-encode sesuai RFC 3986 (dipakai S3 untuk path & query)."""
    return quote(value, safe=safe)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_s3_request(
    method: str,
    url: str,
    access_key_id: str,
    secret_access_key: str,
    payload: bytes = b"",
    extra_headers: Optional[dict] = None,
    region: str = "auto",
    service: str = "s3",
    now: Optional[datetime] = None,
) -> dict:
    """Susun header bertanda tangan AWS Signature V4 untuk sebuah request S3.

    Mengembalikan dict header lengkap (host, x-amz-date, x-amz-content-sha256,
    Authorization, + header tambahan yang diberikan).
    """
    parsed = urlparse(url)
    now = now or datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = _sha256_hex(payload)

    # Query string: urutkan berdasarkan key, encode RFC 3986
    pairs = []
    if parsed.query:
        for item in parsed.query.split("&"):
            if not item:
                continue
            k, _, v = item.partition("=")
            pairs.append((_uri_encode(k, safe="-._~"), _uri_encode(v, safe="-._~")))
    pairs.sort()
    canonical_query = "&".join(f"{k}={v}" for k, v in pairs)

    headers = {"host": parsed.netloc, "x-amz-date": amz_date, "x-amz-content-sha256": payload_hash}
    for key, value in (extra_headers or {}).items():
        headers[key.lower()] = str(value).strip()

    signed_header_names = sorted(headers)
    canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in signed_header_names)
    signed_headers = ";".join(signed_header_names)

    canonical_request = "\n".join(
        [
            method.upper(),
            parsed.path or "/",
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            _sha256_hex(canonical_request.encode("utf-8")),
        ]
    )

    k_date = _hmac(f"AWS4{secret_access_key}".encode("utf-8"), date_stamp)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    k_signing = _hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return headers


def _xml_error(resp: requests.Response) -> R2Error:
    """Ubah respons error S3 (<Error><Code>..<Message>..) menjadi R2Error."""
    code = ""
    message = ""
    try:
        root = _strip_namespaces(ET.fromstring(resp.text))
        code = (root.findtext("Code") or "").strip()
        message = (root.findtext("Message") or "").strip()
    except Exception:
        message = (resp.text or "")[:300]
    if not message:
        message = f"Permintaan ditolak (HTTP {resp.status_code})."
    if resp.status_code in (401, 403):
        message = (
            "Kredensial R2 ditolak — periksa Access Key ID / Secret, atau token R2 "
            "tidak punya izin Object Read & Write. " + message
        )
    return R2Error(message, code=code, status_code=resp.status_code)


def _strip_namespaces(root: ET.Element) -> ET.Element:
    """Hapus namespace dari seluruh tag agar findall() sederhana tetap bekerja."""
    for elem in root.iter():
        elem.tag = elem.tag.split("}", 1)[-1]
    return root


def _parse_list_buckets(xml_text: str) -> List[dict]:
    """<ListAllMyBucketsResult><Buckets><Bucket><Name><CreationDate>..."""
    out: List[dict] = []
    try:
        root = _strip_namespaces(ET.fromstring(xml_text))
    except Exception:
        return out
    for bucket in root.findall("./Buckets/Bucket"):
        out.append(
            {
                "name": (bucket.findtext("Name") or "").strip(),
                "created": (bucket.findtext("CreationDate") or "").strip(),
            }
        )
    return out


def _parse_list_objects(xml_text: str) -> dict:
    """<ListBucketResult> ListObjectsV2 -> objek, folder (prefix), token lanjut."""
    out = {"objects": [], "prefixes": [], "next_token": ""}
    try:
        root = _strip_namespaces(ET.fromstring(xml_text))
    except Exception:
        return out
    for prefix in root.findall("CommonPrefixes/Prefix"):
        name = (prefix.text or "").strip()
        if name:
            out["prefixes"].append(name)
    for obj in root.findall("Contents"):
        key = (obj.findtext("Key") or "").strip()
        if not key:
            continue
        out["objects"].append(
            {
                "key": key,
                "size": int(obj.findtext("Size") or 0),
                "modified": (obj.findtext("LastModified") or "").strip(),
            }
        )
    out["next_token"] = (root.findtext("NextContinuationToken") or "").strip()
    return out


def format_size(num: int) -> str:
    """Ukuran byte -> teks ringkas (1.2 KB, 3.4 MB, ...)."""
    try:
        n = float(num)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(n)} {unit}"
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class R2Client:
    """Klien S3 untuk R2: daftar bucket, browse object, upload/download/hapus."""

    def __init__(
        self,
        account_id: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        timeout: int = 30,
    ):
        self.account_id = (account_id or "").strip()
        self.access_key_id = (access_key_id or "").strip()
        self.secret_access_key = (secret_access_key or "").strip()
        self.region = region or "auto"
        self.timeout = timeout

    def _url(self, path: str = "/") -> str:
        return f"https://{self.account_id}.r2.cloudflarestorage.com{path}"

    def _request(
        self,
        method: str,
        path: str = "/",
        params: Optional[dict] = None,
        data: Optional[bytes] = None,
        extra_headers: Optional[dict] = None,
    ) -> requests.Response:
        url = self._url(path)
        if params:
            query = "&".join(
                f"{_uri_encode(str(k), safe='-._~')}={_uri_encode(str(v), safe='-._~')}"
                for k, v in params.items()
                if v is not None and v != ""
            )
            if query:
                url = f"{url}?{query}"
        payload = data or b""
        headers = sign_s3_request(
            method,
            url,
            self.access_key_id,
            self.secret_access_key,
            payload=payload,
            extra_headers=extra_headers,
            region=self.region,
        )
        try:
            resp = requests.request(
                method, url, data=payload or None, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as ex:
            raise R2Error(f"Gagal terhubung ke endpoint R2: {ex}") from ex
        if resp.status_code >= 400:
            raise _xml_error(resp)
        return resp

    # --------------------------------------------------------------- bucket
    def list_buckets(self) -> List[dict]:
        resp = self._request("GET", "/")
        return _parse_list_buckets(resp.text)

    def create_bucket(self, name: str) -> None:
        self._request("PUT", f"/{_uri_encode((name or '').strip(), safe='-._~')}")

    # --------------------------------------------------------------- object
    def list_objects(
        self, bucket: str, prefix: str = "", delimiter: str = "/", token: str = ""
    ) -> dict:
        """ListObjectsV2. Mengembalikan {objects, prefixes, next_token}."""
        params: dict = {"list-type": "2"}
        if prefix:
            params["prefix"] = prefix
        if delimiter:
            params["delimiter"] = delimiter
        if token:
            params["continuation-token"] = token
        path = f"/{_uri_encode(bucket, safe='-._~')}"
        resp = self._request("GET", path, params=params)
        return _parse_list_objects(resp.text)

    def iter_objects(self, bucket: str, prefix: str = "", delimiter: str = "/"):
        """Iterasi semua object (mengikuti continuation token)."""
        token = ""
        for _ in range(1000):
            page = self.list_objects(bucket, prefix=prefix, delimiter=delimiter, token=token)
            yield from page["objects"]
            token = page.get("next_token") or ""
            if not token:
                break

    def _object_path(self, bucket: str, key: str) -> str:
        encoded_key = "/".join(_uri_encode(seg, safe="-._~") for seg in (key or "").split("/"))
        return f"/{_uri_encode(bucket, safe='-._~')}/{encoded_key}"

    def get_object(self, bucket: str, key: str) -> bytes:
        resp = self._request("GET", self._object_path(bucket, key))
        return resp.content

    def put_object(
        self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        self._request(
            "PUT",
            self._object_path(bucket, key),
            data=data,
            extra_headers={"Content-Type": content_type},
        )

    def delete_object(self, bucket: str, key: str) -> None:
        self._request("DELETE", self._object_path(bucket, key))

    def delete_prefix(self, bucket: str, prefix: str) -> int:
        """Hapus semua object di bawah prefix (folder). Mengembalikan jumlah yang dihapus."""
        count = 0
        for obj in list(self.iter_objects(bucket, prefix=prefix, delimiter="")):
            self.delete_object(bucket, obj["key"])
            count += 1
        return count
