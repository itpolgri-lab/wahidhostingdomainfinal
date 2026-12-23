import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from src.sites_manager import SitesManager
from src.gateway_server import GatewayServer

def log_msg(msg, lvl="INFO"):
    print(f"[{lvl}] {msg}", flush=True)

mgr = SitesManager()
# Pastikan Wahid Display Web selalu aktif dan mengarah ke port 3009
for s in mgr.get_all_sites():
    if s.get("path_alias") == "wahid-display-web" or s.get("id") == "75ced9ab":
        s["enabled"] = True
        s["internal_port"] = 3009
mgr.save()

gw = GatewayServer(port=8000, sites_mgr=mgr, log_callback=log_msg)
if gw.start():
    print(f"Gateway running on port 8000 with {len(mgr.get_enabled_sites())} sites enabled", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        gw.stop()
else:
    print("Failed to start gateway", flush=True)
