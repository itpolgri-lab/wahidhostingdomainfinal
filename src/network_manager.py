import os
import sys
import socket
import subprocess
import ctypes
import psutil
from typing import Optional, Tuple, List, Dict

class NetworkManager:
    @staticmethod
    def is_admin() -> bool:
        """Checks if current process has Administrator privileges."""
        try:
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except Exception:
            return False

    @staticmethod
    def get_local_ip() -> str:
        """
        Detects the active private IPv4 address used for LAN/Wi-Fi communication.
        """
        # Method 1: Connect UDP socket to public DNS to find preferred outbound route
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            # Doesn't actually send traffic, just resolves routing
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                return ip
        except Exception:
            pass

        # Method 2: Scan psutil network interfaces for private IPs
        try:
            interfaces = psutil.net_if_addrs()
            for iface, addrs in interfaces.items():
                for addr in addrs:
                    if addr.family == socket.AF_INET:
                        ip = addr.address
                        if (ip.startswith("192.168.") or 
                            ip.startswith("10.") or 
                            (ip.startswith("172.") and 16 <= int(ip.split(".")[1]) <= 31)):
                            return ip
        except Exception:
            pass

        # Fallback
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"

    @staticmethod
    def get_network_interfaces() -> List[Dict[str, str]]:
        """Returns all active IPv4 interfaces with name and IP."""
        results = []
        try:
            stats = psutil.net_if_stats()
            addrs = psutil.net_if_addrs()
            for name, stat in stats.items():
                if stat.isup and name in addrs:
                    for addr in addrs[name]:
                        if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                            results.append({
                                "name": name,
                                "ip": addr.address,
                                "speed": f"{stat.speed}Mbps" if stat.speed else "Active"
                            })
        except Exception:
            pass
        return results

    @staticmethod
    def check_port_status(port: int, host: str = "127.0.0.1") -> Tuple[bool, Optional[str]]:
        """
        Checks if a port is listening.
        Returns: (is_listening, process_name)
        """
        is_listening = False
        process_name = None

        # Try socket connect
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.4)
                res = s.connect_ex((host, port))
                if res == 0:
                    is_listening = True
        except Exception:
            pass

        # Find process name using psutil
        try:
            for conn in psutil.net_connections(kind='inet'):
                if conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
                    is_listening = True
                    if conn.pid:
                        try:
                            p = psutil.Process(conn.pid)
                            process_name = f"{p.name()} (PID {conn.pid})"
                        except Exception:
                            process_name = f"PID {conn.pid}"
                    break
        except Exception:
            pass

        return is_listening, process_name

    @staticmethod
    def get_port_process(port: int) -> Optional[Dict]:
        """Returns details about the process listening on a port (pid, name, cwd, cmdline)."""
        try:
            for conn in psutil.net_connections(kind="inet"):
                if conn.laddr and conn.laddr.port == port and conn.status == psutil.CONN_LISTEN and conn.pid:
                    try:
                        p = psutil.Process(conn.pid)
                        cwd_val = ""
                        try:
                            cwd_val = p.cwd()
                        except Exception:
                            pass
                        cmd_val = ""
                        try:
                            cmd_val = " ".join(p.cmdline())
                        except Exception:
                            pass
                        return {
                            "pid": conn.pid,
                            "name": p.name(),
                            "cwd": cwd_val,
                            "cmdline": cmd_val,
                            "ip": conn.laddr.ip,
                        }
                    except Exception:
                        return {"pid": conn.pid, "name": f"PID {conn.pid}", "cwd": "", "cmdline": "", "ip": conn.laddr.ip}
        except Exception:
            pass
        return None

    @staticmethod
    def kill_process_by_pid(pid: int) -> bool:
        """Forcefully terminates a process by PID."""
        if not pid or pid == os.getpid():
            return False
        try:
            if sys.platform == "win32":
                res = subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    creationflags=0x08000000,
                )
                return res.returncode == 0
            else:
                p = psutil.Process(pid)
                p.kill()
                return True
        except Exception:
            return False

    @staticmethod
    def add_firewall_rule(port: int) -> Tuple[bool, str]:
        """
        Adds an inbound Windows Defender Firewall rule for the given TCP port.
        """
        rule_name = f"WinHost_Relay_{port}"
        cmd = [
            "netsh", "advfirewall", "firewall", "add", "rule",
            f"name={rule_name}",
            "dir=in",
            "action=allow",
            "protocol=TCP",
            f"localport={port}",
            "profile=any"
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            if result.returncode == 0:
                return True, f"Firewall rule '{rule_name}' added successfully."
            else:
                err = result.stderr.strip() or result.stdout.strip()
                return False, f"Firewall configuration error: {err}"
        except Exception as e:
            return False, f"Failed to execute netsh: {str(e)}"

    @staticmethod
    def remove_firewall_rule(port: int) -> Tuple[bool, str]:
        """
        Removes the inbound Windows Defender Firewall rule for the given TCP port.
        """
        rule_name = f"WinHost_Relay_{port}"
        cmd = [
            "netsh", "advfirewall", "firewall", "delete", "rule",
            f"name={rule_name}"
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            if result.returncode == 0:
                return True, f"Firewall rule '{rule_name}' removed."
            else:
                return True, "No active rule found or rule removed."
        except Exception as e:
            return False, f"Failed to remove rule: {str(e)}"
