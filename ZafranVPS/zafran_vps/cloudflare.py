"""Cloudflare DNS and remotely-managed Tunnel configuration helpers."""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

API_ROOT = "https://api.cloudflare.com/client/v4"


class CloudflareError(RuntimeError):
    pass


class CloudflareClient:
    """Small, injectable Cloudflare API client used for explicit publish actions."""
    def __init__(self, api_token: str, timeout: float = 20, opener=None):
        if not api_token.strip():
            raise CloudflareError("API token Cloudflare kosong.")
        self._token = api_token.strip()
        self.timeout = timeout
        self.opener = opener or urllib.request.urlopen

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            API_ROOT + path,
            data=data,
            method=method,
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with self.opener(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Do not echo request headers or token into UI logs.
            try:
                error_body = json.loads(exc.read().decode("utf-8"))
                detail = "; ".join(str(item.get("message", "")) for item in error_body.get("errors", []) if isinstance(item, dict))
            except Exception:
                detail = ""
            raise CloudflareError(f"Cloudflare API menolak {method} ({exc.code})" + (f": {detail}" if detail else ".")) from None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise CloudflareError(f"Tidak dapat menghubungi Cloudflare API: {type(exc).__name__}.") from None
        if not isinstance(result, dict) or not result.get("success"):
            errors = result.get("errors", []) if isinstance(result, dict) else []
            detail = "; ".join(str(item.get("message", "")) for item in errors if isinstance(item, dict))
            raise CloudflareError("Cloudflare API gagal" + (f": {detail}" if detail else "."))
        return result

    @staticmethod
    def normalize_hostname(value: str) -> str:
        host = str(value).strip().lower().rstrip(".")
        if host.startswith("https://"):
            host = host[8:]
        elif host.startswith("http://"):
            host = host[7:]
        host = host.split("/", 1)[0].split(":", 1)[0].rstrip(".")
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise CloudflareError("Hostname berisi karakter yang tidak valid.") from None
        labels = host.split(".")
        if len(host) > 253 or len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
            raise CloudflareError(f"Hostname tidak valid: {value}")
        return host

    @classmethod
    def hostname_for_project(cls, project: dict, zone_name: str, managed_hostname: str = "") -> str:
        zone = cls.normalize_hostname(zone_name)
        supplied = str(project.get("domain", "")).strip()
        if supplied and managed_hostname:
            try:
                if cls.normalize_hostname(supplied.split(",", 1)[0]) == cls.normalize_hostname(managed_hostname):
                    supplied = ""
            except CloudflareError:
                pass
        if supplied:
            hostname = cls.normalize_hostname(supplied.split(",", 1)[0])
        else:
            raw_slug = project.get("alias") or project.get("name") or "project"
            slug = unicodedata.normalize("NFKD", str(raw_slug)).encode("ascii", "ignore").decode("ascii").lower()
            slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:50].strip("-") or "project"
            hostname = f"{slug}.{zone}"
        if hostname == zone or not hostname.endswith("." + zone):
            raise CloudflareError(f"Hostname proyek harus subdomain dari zone {zone}: {hostname}")
        return hostname

    def _records_for_name(self, zone_id: str, hostname: str) -> list[dict]:
        query = urllib.parse.urlencode({"name": hostname, "per_page": 100})
        result = self._request("GET", f"/zones/{urllib.parse.quote(zone_id, safe='')}/dns_records?{query}")
        return result.get("result", []) or []

    def _create_dns(self, zone_id: str, hostname: str, target: str, project_id: str) -> dict | None:
        records = self._records_for_name(zone_id, hostname)
        for record in records:
            if str(record.get("name", "")).lower().rstrip(".") != hostname:
                continue
            same = (record.get("type") == "CNAME"
                    and str(record.get("content", "")).lower().rstrip(".") == target
                    and bool(record.get("proxied")))
            if same:
                return None
            raise CloudflareError(f"DNS {hostname} sudah memiliki record {record.get('type')}; tidak ditimpa otomatis.")
        result = self._request("POST", f"/zones/{urllib.parse.quote(zone_id, safe='')}/dns_records", {
            "type": "CNAME", "name": hostname, "content": target,
            "proxied": True, "ttl": 1,
            "comment": f"Managed by Zafran VPS project {str(project_id)[:80]}",
        })
        return result.get("result") or {}

    def _delete_dns(self, zone_id: str, record_id: str) -> None:
        self._request("DELETE", f"/zones/{urllib.parse.quote(zone_id, safe='')}/dns_records/{urllib.parse.quote(record_id, safe='')}")

    def publish_projects(self, *, account_id: str, zone_id: str, zone_name: str,
                         tunnel_id: str, projects: list[dict], origins: dict[str, int],
                         previously_managed: dict[str, dict] | None = None) -> dict[str, dict]:
        account = str(account_id).strip()
        zone_id = str(zone_id).strip()
        tunnel = str(tunnel_id).strip()
        if not re.fullmatch(r"[a-fA-F0-9]{32}", account):
            raise CloudflareError("Account ID harus berisi 32 karakter hex.")
        if not re.fullmatch(r"[a-fA-F0-9]{32}", zone_id):
            raise CloudflareError("Zone ID harus berisi 32 karakter hex.")
        try:
            uuid.UUID(tunnel)
        except (ValueError, AttributeError):
            raise CloudflareError("Tunnel ID harus berupa UUID.")
        zone = self.normalize_hostname(zone_name)
        tunnel_target = f"{tunnel}.cfargotunnel.com"
        old_managed = previously_managed or {}
        desired: dict[str, dict] = {}
        for project in projects:
            pid = str(project.get("id", ""))
            port = origins.get(pid)
            if not pid or not port or not 1 <= int(port) <= 65535:
                raise CloudflareError(f"Port origin proyek {project.get('name', pid)} tidak valid.")
            old_route = old_managed.get(pid, {}) if isinstance(old_managed, dict) else {}
            hostname = self.hostname_for_project(project, zone, str(old_route.get("hostname", "")))
            if hostname in desired:
                raise CloudflareError(f"Hostname ganda: {hostname}")
            desired[hostname] = {"project_id": pid, "hostname": hostname, "port": int(port), "name": str(project.get("name", pid))}

        config_path = f"/accounts/{urllib.parse.quote(account, safe='')}/cfd_tunnel/{urllib.parse.quote(tunnel, safe='')}/configurations"
        current = self._request("GET", config_path).get("result", {}).get("config", {}) or {}
        ingress = current.get("ingress", []) or []
        old_hosts = {str(item.get("hostname", "")).lower() for item in old_managed.values() if item.get("hostname")}
        preserved, catchalls = [], []
        for rule in ingress:
            if not isinstance(rule, dict):
                continue
            rule_host = str(rule.get("hostname", "")).lower()
            if rule_host in old_hosts:
                continue
            if not rule_host and not rule.get("path"):
                catchalls.append(rule)
            else:
                preserved.append(rule)
        catchall = catchalls[-1] if catchalls else {"service": "http_status:404"}
        new_ingress = preserved + [
            {"hostname": item["hostname"], "service": f"http://127.0.0.1:{item['port']}", "originRequest": {}}
            for item in desired.values()
        ] + [catchall]

        created_records: list[str] = []
        new_managed: dict[str, dict] = {}
        try:
            for item in desired.values():
                record = self._create_dns(zone_id, item["hostname"], tunnel_target, item["project_id"])
                record_id = str((record or {}).get("id", ""))
                if record_id:
                    created_records.append(record_id)
                item["dns_record_id"] = record_id or next((str(old.get("dns_record_id", "")) for old in old_managed.values() if old.get("hostname") == item["hostname"]), "")
                new_managed[item["project_id"]] = item
            config_body = dict(current)
            config_body["ingress"] = new_ingress
            self._request("PUT", config_path, {"config": config_body})
        except Exception:
            for record_id in reversed(created_records):
                try: self._delete_dns(zone_id, record_id)
                except Exception: pass
            raise
        return new_managed
