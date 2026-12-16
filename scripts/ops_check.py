#!/usr/bin/env python3
import json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def check_js():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    if not scripts:
        sys.exit("HATA: index.html icinde <script> bulunamadi")
    subprocess.run(["node", "--check"], input=scripts[-1], text=True, check=True)
    print("OK: index.html JS sözdizimi temiz")

def check_py():
    for py in sorted((ROOT / "scripts").glob("*.py")):
        subprocess.run([sys.executable, "-W", "error", "-m", "py_compile", str(py)], check=True)
    print("OK: scripts/*.py derleme temiz")

def check_dist():
    ch_file = ROOT / "dist" / "channels.json"
    hl_file = ROOT / "dist" / "health.json"
    if ch_file.exists():
        data = json.loads(ch_file.read_text(encoding="utf-8"))
        print(f"OK: channels.json -> {data.get('total_channels', len(data.get('channels', [])))} kanal (Güncelleme: {data.get('updated_at', '?')})")
    if hl_file.exists():
        h = json.loads(hl_file.read_text(encoding="utf-8"))
        top = list(h.get("sources", {}).items())[:3]
        print("OK: En iyi kaynaklar ->", ", ".join(f"{k} ({v.get('ok')} kanal, {v.get('avg_latency_ms')}ms)" for k, v in top))

if __name__ == "__main__":
    check_js()
    check_py()
    check_dist()
