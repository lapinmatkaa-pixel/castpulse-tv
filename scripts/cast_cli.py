#!/usr/bin/env python3
import json, shutil, subprocess, sys

def main():
    if len(sys.argv) < 2:
        print("Kullanım: python3 scripts/cast_cli.py <kanal_no_veya_adi> [yedek_no]")
        sys.exit(1)
    query = sys.argv[1].strip().lstrip("#").lower()
    stream_idx = int(sys.argv[2]) - 1 if len(sys.argv) > 2 and sys.argv[2].isdigit() else 0

    with open("dist/channels.json", "r", encoding="utf-8") as f:
        channels = json.load(f).get("channels", [])

    match = next((c for c in channels if str(c.get("chno")) == query), None)
    if not match:
        match = next((c for c in channels if query in c.get("name", "").lower()), None)
    if not match:
        print(f"❌ Kanal bulunamadı: {sys.argv[1]}")
        sys.exit(1)

    streams = match.get("streams", [])
    st = streams[min(stream_idx, len(streams) - 1)]
    url = st["url"]
    print(f"📺 #{match['chno']} {match['name']} ({st['source']} • {st.get('latency_ms', '?')}ms)\n🔗 {url}")

    if shutil.which("castnow"):
        print("📡 Chromecast (castnow) başlatılıyor...")
        subprocess.run(["castnow", url, "--type", "application/x-mpegURL"])
    elif shutil.which("am"):
        print("📱 Android oynatıcı / Cast intent tetikleniyor...")
        subprocess.run(["am", "start", "-a", "android.intent.action.VIEW", "-d", url, "-t", "application/x-mpegURL"])
    else:
        print("ℹ️ Yerel oynatıcı için URL hazır.")

if __name__ == "__main__":
    main()
