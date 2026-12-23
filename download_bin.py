from pathlib import Path
from src.tunnel_manager import TunnelManager

def main():
    bin_dir = Path(__file__).resolve().parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    t = TunnelManager()
    t.bin_dir = bin_dir
    print(f"Downloading official cloudflared.exe to {bin_dir}...")
    exe = t.ensure_cloudflared()
    print(f"Successfully configured: {exe}")

if __name__ == "__main__":
    main()
