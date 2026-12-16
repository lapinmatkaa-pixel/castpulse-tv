#!/usr/bin/env python3
import json, shutil, subprocess, sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CHANNELS_PATH = BASE_DIR / "dist" / "channels.json"

def fail(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)

def run_cast_command(cmd, label):
    res = subprocess.run(cmd)
    if res.returncode != 0:
        print(f"⚠️ {label} komutu hata koduyla döndü: {res.returncode}", file=sys.stderr)
    return res.returncode

def main():
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        fail("Kullanım: python3 scripts/cast_cli.py <kanal_no_veya_adi> [yedek_no]")
    query = sys.argv[1].strip().lstrip("#").casefold()
    backup_idx = 0
    if len(sys.argv) > 2:
        if not sys.argv[2].isdigit() or int(sys.argv[2]) < 1:
            fail(f"❌ Geçersiz yedek indeks: {sys.argv[2]} (1 veya büyük tam sayı olmalı)")
        backup_idx = int(sys.argv[2]) - 1

    if not CHANNELS_PATH.exists():
        fail(f"❌ Kanal veri dosyası bulunamadı: {CHANNELS_PATH}")

    with open(CHANNELS_PATH, "r", encoding="utf-8") as f:
        channels = json.load(f).get("channels", [])

    match = next((c for c in channels if str(c.get("chno", "")).casefold() == query), None) or next(
        (c for c in channels if query in c.get("name", "").casefold()), None
    )
    if not match:
        fail(f"❌ Kanal bulunamadı: {sys.argv[1]}")

    streams = match.get("streams") or []
    if not streams:
        fail(f"❌ Kanal için kayıtlı akış bulunamadı: {match.get('name', '?')}")
    if backup_idx >= len(streams):
        fail(f"❌ Yedek akış bulunamadı: {backup_idx + 1} (mevcut akış sayısı: {len(streams)})")

    st = streams[backup_idx]
    if not isinstance(st, dict) or not st.get("url"):
        fail("❌ Seçilen akış kaydında geçerli bir URL yok.")

    url = st["url"]
    print(f"📺 #{match.get('chno', '?')} {match.get('name', 'Bilinmeyen')} ({st.get('source', 'Bilinmeyen')} • {st.get('latency_ms', '?')}ms)\n🔗 {url}")

    if st.get("headers"):
        print("⚠️ Bu akış özel HTTP başlıkları gerektiriyor; harici cast araçları bu başlıkları göndermeyebilir.")
    if st.get("direct_web") is False:
        print("ℹ️ Bu akış tarayıcıda doğrudan oynatılamıyor olabilir.")

    if shutil.which("catt"):
        print("📡 Chromecast (catt) ile TV'ye yansıtılıyor...")
        code = run_cast_command(["catt", "cast", url], "catt")
    elif shutil.which("castnow"):
        print("📡 Chromecast (castnow) başlatılıyor...")
        code = run_cast_command(["castnow", url, "--type", "application/x-mpegURL"], "castnow")
    elif shutil.which("dlnacast"):
        print("📺 DLNA / Smart TV'ye aktarılıyor...")
        code = run_cast_command(["dlnacast", url], "dlnacast")
    elif shutil.which("am"):
        print("📱 Android TV / DLNA / VLC oynatıcı açılıyor...")
        code = run_cast_command(["am", "start", "-a", "android.intent.action.VIEW", "-d", url, "-t", "application/x-mpegURL"], "am")
    else:
        print("ℹ️ Yerel oynatıcı için URL hazır.")
        code = 0

    if code:
        sys.exit(code)

if __name__ == "__main__":
    main()
