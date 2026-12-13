import urllib.request, concurrent.futures, time, re, os, json
from urllib.parse import urljoin

BASE_DIR = os.path.expanduser("~/castpulse-tv")
PUB_DIR = os.path.join(BASE_DIR, "public")
SYNC_FILE = os.path.join(BASE_DIR, "sync_state.json")
OUT_M3U = os.path.join(PUB_DIR, "verified_fast.m3u")

UA = "Mozilla/5.0 (Linux; Android 15; Pixel 9 Pro) AppleWebKit/537.36 Chrome/131.0.0.0 Mobile Safari/537.36"
BLACKLIST = ["example.com", "0.0.0.0", "127.0.0.1"]

# Kanal takma ad (Alias) normalizasyonu (Guovin/iptv-api mantığı)
def normalize_name(name):
    n = re.sub(r'\b(HD|FHD|UHD|4K|SD|1080p|720p|TR|TV)\b', '', name, flags=re.I)
    n = re.sub(r'[^a-zA-Z0-9ğüşıöçĞÜŞİÖÇ]', '', n).upper()
    return n if len(n) >= 2 else name.strip().upper()

def collect_local_channels():
    channels = []
    for fn in sorted(os.listdir(PUB_DIR)):
        if not fn.endswith(".m3u") or fn in ("verified_fast.m3u", "iptv_org_global.m3u", "cache_by_country.m3u", "cache_by_category.m3u"):
            continue
        path = os.path.join(PUB_DIR, fn)
        meta = None
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if s.startswith("#EXTINF:"):
                    cname = s.split(",")[-1].strip()
                    lg = re.search(r'tvg-logo="([^"]+)"', s, re.I)
                    gr = re.search(r'group-title="([^"]+)"', s, re.I)
                    meta = {
                        "name": cname,
                        "logo": lg.group(1) if lg else "",
                        "group": (gr.group(1).split(";")[0] if gr else "Genel") or "Genel"
                    }
                elif s.startswith("http") and meta:
                    if not any(b in s for b in BLACKLIST):
                        channels.append({**meta, "url": s, "source": fn})
                    meta = None
    return channels

def benchmark_stream(ch):
    url = ch["url"]
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=5) as r:
            if r.status not in (200, 206):
                return None
            body = r.read(4096).decode("utf-8", errors="ignore")
            if "#EXTM3U" not in body:
                return None
            # İlk alt akış veya segmentin gerçek indirme hızını ölç
            seg_url = None
            for ln in body.splitlines():
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    seg_url = urljoin(r.geturl(), ln)
                    break
            if seg_url:
                req2 = urllib.request.Request(seg_url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req2, timeout=4) as r2:
                    chunk = r2.read(32768)
                    if len(chunk) < 100:
                        return None
            latency_ms = int((time.time() - t0) * 1000)
            return {**ch, "latency": latency_ms}
    except Exception:
        return None

print("🔍 Yerel listeler taranıyor ve kanal havuzu oluşturuluyor...")
raw_list = collect_local_channels()
# Tekil URL'leri ayıkla
unique_by_url = {c["url"]: c for c in raw_list}.values()
print(f"📡 Toplam {len(unique_by_url)} benzersiz akış hız & segment testine alınıyor...")

verified = []
with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
    for res in ex.map(benchmark_stream, unique_by_url):
        if res:
            verified.append(res)

# En düşük gecikmeye (ms) göre sırala ve aynı kanalın yedek akışlarını grupla
verified.sort(key=lambda x: x["latency"])
grouped = {}
for item in verified:
    key = normalize_name(item["name"])
    grouped.setdefault(key, []).append(item)

with open(OUT_M3U, "w", encoding="utf-8") as f:
    f.write("#EXTM3U\n")
    for key, streams in grouped.items():
        best = streams[0]
        backups = "|".join(s["url"] for s in streams[1:4])
        b_attr = f' tvg-backup="{backups}"' if backups else ""
        f.write(f'#EXTINF:-1 tvg-logo="{best["logo"]}" group-title="{best["group"]}"{b_attr},{best["name"]} [{best["latency"]}ms]\n{best["url"]}\n')

try:
    with open(SYNC_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
except Exception:
    data = {"updatedAt": int(time.time()*1000), "devices": {}, "playlists": [], "activeCast": None}

entry = {
    "id": "pl_verified_fast",
    "name": f"⚡ Hız Testli & Yedekli ({len(grouped)} Kanal)",
    "type": "m3u",
    "url": "http://127.0.0.1:8095/verified_fast.m3u",
    "count": len(grouped)
}
data["playlists"] = [p for p in data.get("playlists", []) if p["id"] != "pl_verified_fast"]
data["playlists"].insert(0, entry)
with open(SYNC_FILE, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"\n✅ Optimizasyon tamamlandı: {len(grouped)} benzersiz kanal ({len(verified)} aktif akış) -> verified_fast.m3u")
