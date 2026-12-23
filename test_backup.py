"""Smoke test BackupManager - jalankan: python test_backup.py"""
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.backup_manager import BackupManager
from src.config_manager import ConfigManager

OK = 0
FAIL = 0


def check(label: str, cond: bool, detail: str = ""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"[OK] {label}")
    else:
        FAIL += 1
        print(f"[FAIL] {label} {detail}")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="winhost_backup_test_"))
    data_dir = tmp / "data"
    cf_dir = tmp / "cloudflared"
    data_dir.mkdir(parents=True)
    cf_dir.mkdir(parents=True)

    # Siapkan file data dummy
    (data_dir / "config.json").write_text(json.dumps({"port": 8000, "domain": "x.id"}), encoding="utf-8")
    (data_dir / "sites.json").write_text(json.dumps([{"id": "a1", "name": "Site A"}]), encoding="utf-8")
    (cf_dir / "config.yml").write_text("tunnel: abc\ningress:\n  - hostname: x.id\n", encoding="utf-8")
    (cf_dir / "abc.json").write_text('{"AccountTag":"x"}', encoding="utf-8")
    (cf_dir / "cert.pem").write_text("dummy", encoding="utf-8")  # harus dilewati

    bm = BackupManager(data_dir=data_dir, cloudflared_dir=cf_dir)

    # 1. create_backup
    path = bm.create_backup(note="unit-test")
    check("backup dibuat", path is not None and path.exists())
    check("nama file winhost-backup-*", path.name.startswith("winhost-backup-"), path.name if path else "")
    check("ada note unit-test", "unit-test" in path.name)

    # 2. isi zip
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    check("config.json di zip", "data/config.json" in names)
    check("sites.json di zip", "data/sites.json" in names)
    check("cloudflared config.yml di zip", "cloudflared/config.yml" in names)
    check("cloudflared credentials di zip", "cloudflared/abc.json" in names)
    check("cert.pem dilewati", not any(n.endswith("cert.pem") for n in names))
    check("manifest.json di zip", "manifest.json" in names)

    # 3. manifest valid
    manifest = BackupManager._read_manifest(path)
    check("manifest readable", manifest is not None)
    check("manifest note", (manifest or {}).get("note") == "unit-test")

    # 4. list_backups
    items = bm.list_backups()
    check("list_backups 1 item", len(items) == 1, f"got {len(items)}")
    check("list punya size > 0", items[0]["size"] > 0)

    # 5. prune_backups (buat 3 backup lagi, keep 2)
    bm.create_backup(note="b2")
    bm.create_backup(note="b3")
    bm.create_backup(note="b4")
    total_before = len(bm.list_backups())
    check("4 backup ada", total_before == 4, f"got {total_before}")
    removed = bm.prune_backups(keep=2)
    check("prune hapus 2", removed == 2, f"removed={removed}")
    check("sisa 2 backup", len(bm.list_backups()) == 2)

    # 6. restore (buat backup baru dulu agar tidak terhapus prune)
    bm.create_backup(note="restore-target")
    restore_path = bm.list_backups()[0]["path"]
    (data_dir / "config.json").write_text(json.dumps({"port": 9999}), encoding="utf-8")
    ok = bm.restore_backup(str(restore_path))
    check("restore sukses", ok)
    cfg = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    check("config restored ke 8000", cfg.get("port") == 8000, str(cfg))
    sites = json.loads((data_dir / "sites.json").read_text(encoding="utf-8"))
    check("sites restored", sites[0].get("name") == "Site A")

    # 7. maybe_auto_backup (data dir terpisah agar bersih)
    fresh_data = tmp / "fresh"
    fresh_cf = tmp / "fresh_cf"
    fresh_data.mkdir()
    fresh_cf.mkdir()
    (fresh_data / "config.json").write_text("{}", encoding="utf-8")
    bm2 = BackupManager(data_dir=fresh_data, cloudflared_dir=fresh_cf)
    created = bm2.maybe_auto_backup(enabled=True, interval_hours=24, retention=10)
    check("auto backup jalan pertama", created)
    created2 = bm2.maybe_auto_backup(enabled=True, interval_hours=24, retention=10)
    check("auto backup tidak dobel dalam interval", not created2)
    created3 = bm2.maybe_auto_backup(enabled=False, interval_hours=24, retention=10)
    check("auto backup skip bila disabled", not created3)

    # 8. delete_backup
    items = bm2.list_backups()
    ok_del = bm2.delete_backup(items[0]["path"])
    check("delete backup", ok_del)
    check("sisa berkurang", len(bm2.list_backups()) == len(items) - 1)

    # 9. ConfigManager punya properti backup
    cfg_mgr = ConfigManager()
    check("config backup_enabled", isinstance(cfg_mgr.backup_enabled, bool))
    cfg_mgr.backup_interval_hours = 6
    check("config interval 6", cfg_mgr.backup_interval_hours == 6)
    cfg_mgr.backup_interval_hours = 9999
    check("config interval capped 720", cfg_mgr.backup_interval_hours == 720)
    cfg_mgr.backup_retention = 0
    check("config retention min 1", cfg_mgr.backup_retention == 1)
    cfg_mgr.backup_include_projects = True
    check("config include_projects", cfg_mgr.backup_include_projects is True)

    # 10. backup dengan project roots
    proj = tmp / "proj"
    proj.mkdir()
    (proj / "index.php").write_text("<?php echo 1;", encoding="utf-8")
    (proj / "node_modules").mkdir()
    (proj / "node_modules" / "junk.js").write_text("x", encoding="utf-8")
    path3 = bm.create_backup(include_projects=True, project_roots=[str(proj)], note="with-projects")
    with zipfile.ZipFile(path3) as zf:
        names = zf.namelist()
    check("project file di zip", any(n.endswith("index.php") for n in names))
    check("node_modules dilewati", not any("node_modules" in n for n in names))

    print()
    print(f"TOTAL: {OK} lulus, {FAIL} gagal")
    if FAIL:
        sys.exit(1)
    print("SEMUA SMOKE TEST BACKUP LULUS")


if __name__ == "__main__":
    main()
