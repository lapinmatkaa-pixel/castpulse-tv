import time
import re
import json
import gzip
import requests
import xml.etree.ElementTree as ET
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

SOURCES = [
    {"name": "TRCTV", "country": "TR", "url": "https://raw.githubusercontent.com/SelcukYolcu/trctv/main/trctv.m3u"},
    {"name": "TRCTV-Alt", "country": "TR", "url": "https://raw.githubusercontent.com/SelcukYolcu/trctv/main/playlist.m3u"},
    {"name": "HayatIPTV", "country": "TR", "url": "https://raw.githubusercontent.com/hayatiptv/iptv/main/iptv.m3u"},
    {"name": "IPTV-Org TR", "country": "TR", "url": "https://iptv-org.github.io/iptv/countries/tr.m3u"},
    {"name": "Free-TV TR", "country": "TR", "url": "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_turkey.m3u8"},
    {"name": "IPTV-Org FI", "country": "FI", "url": "https://iptv-org.github.io/iptv/countries/fi.m3u"},
    {"name": "Free-TV FI", "country": "FI", "url": "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_finland.m3u8"},
    {"name": "IPTV-Org US", "country": "US", "url": "https://iptv-org.github.io/iptv/countries/us.m3u"},
    {"name": "Free-TV US", "country": "US", "url": "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_usa.m3u8"},
    {"name": "IPTV-Org Global", "country": "GLB", "url": "https://iptv-org.github.io/iptv/index.m3u"}
]

EPG_URLS = [
    "https://epgshare01.online/epgshare01/epg_ripper_TR1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_FI1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_US1.xml.gz"
]

CHANNEL_ALIASES = {
        "tv85": "TV8,5", "tv8,5": "TV8,5", "tv 8,5": "TV8,5", "tv 8.5": "TV8,5",
    "tlc": "TLC", "dmax": "DMAX", "beyaztv": "Beyaz TV", "beyaz tv": "Beyaz TV",
    "teve2": "teve2", "kanal7": "Kanal 7", "kanal 7": "Kanal 7",
    "haberglobal": "Haber Global", "haber global": "Haber Global",
    "ulketv": "Ülke TV", "ülke tv": "Ülke TV", "tvnet": "TVNET", "360": "360",
    "trt1": "TRT 1", "trt 1": "TRT 1", "trthaber": "TRT Haber", "trt haber": "TRT Haber",
    "trtspor": "TRT Spor", "trt spor": "TRT Spor", "trtcocuk": "TRT Çocuk", "trt çocuk": "TRT Çocuk",
    "trtbelgesel": "TRT Belgesel", "trt belgesel": "TRT Belgesel", "trtmuzik": "TRT Müzik",
    "atv": "ATV", "showtv": "Show TV", "show tv": "Show TV", "startv": "Star TV", "star tv": "Star TV",
    "kanald": "Kanal D", "kanal d": "Kanal D", "tv8": "TV8", "tv 8": "TV8",
    "fox": "NOW", "now": "NOW", "now tv": "NOW", "ntv": "NTV", "cnnturk": "CNN Türk", "cnn türk": "CNN Türk",
    "haberturk": "Habertürk", "habertürk": "Habertürk", "ahaber": "A Haber", "a haber": "A Haber",
    "halktv": "Halk TV", "halk tv": "Halk TV", "sozcutv": "Sözcü TV", "sözcü tv": "Sözcü TV",
    "yletv1": "Yle TV1", "yle tv1": "Yle TV1", "yletv2": "Yle TV2", "yle tv2": "Yle TV2",
    "yleteemafem": "Yle Teema & Fem", "mtv3": "MTV3", "nelonen": "Nelonen", "sub": "Sub", "tv5": "TV5"
}

BLACKLIST_PATTERNS = ("test", "offline", "placeholder", "promo", "sample", "not working")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
}

def normalize_name(name):
    clean = re.sub(r'\[[^\]]*\]|\([^\)]*\)', '', name)
    clean = re.sub(r'\b(HD|FHD|SD|4K|720p|1080p|Yedek|Backup|TR|FI|IT|ES)\b', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'\s+', ' ', clean).strip()
    key = re.sub(r'[^a-z0-9çğıöşüäå]', '', clean.lower())
    return CHANNEL_ALIASES.get(clean.lower()) or CHANNEL_ALIASES.get(key) or clean

def normalize_group(group):
    g = group.lower()
    if any(k in g for k in ["news", "haber", "notizie", "uutiset", "noticias"]): return "Haber"
    if any(k in g for k in ["sport", "spor", "urheilu", "deportes"]): return "Spor"
    if any(k in g for k in ["kid", "çocuk", "cocuk", "bambini", "lapset", "infantil"]): return "Çocuk"
    if any(k in g for k in ["doc", "belgesel", "dokument", "documental"]): return "Belgesel"
    if any(k in g for k in ["yerel", "local", "regional"]): return "Yerel"
    if any(k in g for k in ["radio", "radyo"]): return "Radyo"
    if any(k in g for k in ["music", "müzik", "muzik", "musica"]): return "Müzik"
    if any(k in g for k in ["movie", "cinema", "sinema", "film", "elokuva", "cine"]): return "Sinema"
    return "Ulusal / Genel"

def parse_m3u(content, source_meta):
    channels, current_meta, vlc_opts, kodi_props = [], {}, {}, []
    for line in content.splitlines():
        line = line.strip()
        if not line: continue
        if line.startswith("#EXTINF:"):
            tvg_id = re.search(r'tvg-id="([^"]*)"', line)
            tvg_logo = re.search(r'tvg-logo="([^"]*)"', line)
            group = re.search(r'group-title="([^"]*)"', line)
            raw_name = line.split(",")[-1].strip() if "," in line else "Bilinmeyen Kanal"
            if any(b in raw_name.lower() for b in BLACKLIST_PATTERNS):
                current_meta = {}
                continue
            current_meta = {
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": tvg_id.group(1) if tvg_id else "",
                "logo": tvg_logo.group(1) if tvg_logo else "",
                "group": normalize_group(group.group(1) if group else ""),
                "country": infer_country((re.search(r'tvg-country="([A-Z]{2})"', line).group(1) if re.search(r'tvg-country="([A-Z]{2})"', line) else (tvg_id.group(1).split(".")[-1].upper() if tvg_id and "." in tvg_id.group(1) and len(tvg_id.group(1).split(".")[-1]) == 2 else source_meta["country"])), raw_name, grp_raw, ""),
                "source": source_meta["name"]
            }
        elif line.startswith("#KODIPROP:"):
            kodi_props.append(line)
        elif line.startswith("#EXTVLCOPT:"):
            opt = line.replace("#EXTVLCOPT:", "")
            if "=" in opt:
                k, v = opt.split("=", 1)
                vlc_opts[k.strip().lower()] = v.strip()
        elif line.startswith("#EXTHTTP:"):
            try:
                for k, v in json.loads(line.replace("#EXTHTTP:", "").strip()).items():
                    if k.lower() == "user-agent": vlc_opts["http-user-agent"] = v
                    elif k.lower() == "referer": vlc_opts["http-referrer"] = v
            except Exception:
                pass
        elif line.startswith("http") and current_meta:
            current_meta["url"] = line
            current_meta["headers"] = vlc_opts.copy()
            current_meta["kodiprops"] = kodi_props.copy()
            channels.append(current_meta)
            current_meta, vlc_opts, kodi_props = {}, {}, []
    return channels

def validate_stream(ch):
    req_headers = HEADERS.copy()
    if "http-user-agent" in ch["headers"]: req_headers["User-Agent"] = ch["headers"]["http-user-agent"]
    if "http-referrer" in ch["headers"]: req_headers["Referer"] = ch["headers"]["http-referrer"]
    try:
        t0 = time.monotonic()
        r = requests.get(ch["url"], headers=req_headers, timeout=4, stream=True, allow_redirects=True)
        if r.status_code != 200: return None
        chunk = next(r.iter_content(chunk_size=1024), b"").decode("utf-8", errors="ignore")
        final_url = r.url
        cors = r.headers.get("Access-Control-Allow-Origin", "")
        ctype = r.headers.get("Content-Type", "")
        r.close()
        if not ("#EXTM3U" in chunk or ".ts" in chunk or ".m3u8" in chunk or "video" in ctype):
            return None
        if "#EXT-X-STREAM-INF" in chunk:
            sub_line = next((l.strip() for l in chunk.splitlines() if l.strip() and not l.startswith("#")), "")
            if sub_line:
                sub_r = requests.get(urljoin(final_url, sub_line), headers=req_headers, timeout=5, stream=True)
                ok = sub_r.status_code == 200
                sub_r.close()
                if not ok: return None
        ch["latency_ms"] = int((time.monotonic() - t0) * 1000)
        ch["direct_web"] = (cors == "*" or "http" in cors) and not bool(ch["headers"])
        return ch
    except Exception:
        return None

def parse_xmltv_time(ts):
    m = re.match(r'^(\d{14})\s*([+-]\d{4})?', ts.strip())
    if not m: return None
    dt = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    if m.group(2):
        sign = 1 if m.group(2)[0] == '+' else -1
        dt -= timedelta(hours=int(m.group(2)[1:3]), minutes=int(m.group(2)[3:5])) * sign
    return dt.replace(tzinfo=timezone.utc).timestamp()

def build_epg_json(channels):
    id_map, name_map = {}, {}
    for ch in channels:
        if ch.get("tvg_id"): id_map[ch["tvg_id"].lower()] = ch["tvg_id"]
        norm = normalize_name(ch["name"]).lower()
        if norm:
            name_map[norm] = ch.get("tvg_id") or ch["name"]
            if not ch.get("tvg_id"): ch["tvg_id"] = ch["name"]
    now_ts = datetime.now(timezone.utc).timestamp()
    min_ts, max_ts, epg_map = now_ts - 3 * 3600, now_ts + 12 * 3600, {}
    for url in EPG_URLS:
        print(f"📅 EPG indiriliyor: {url}...")
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200: continue
            raw = gzip.decompress(r.content) if r.content[:2] == b'\x1f\x8b' else r.content
            root = ET.fromstring(raw)
            xml_to_target = {}
            for ch_el in root.findall("channel"):
                cid = ch_el.attrib.get("id", "")
                if cid.lower() in id_map:
                    xml_to_target[cid] = id_map[cid.lower()]
                    continue
                for dn in ch_el.findall("display-name"):
                    if dn.text:
                        dn_norm = normalize_name(dn.text).lower()
                        if dn_norm in name_map:
                            xml_to_target[cid] = name_map[dn_norm]
                            break
            for prog in root.findall("programme"):
                cid = prog.attrib.get("channel", "")
                target_id = xml_to_target.get(cid) or id_map.get(cid.lower())
                if not target_id: continue
                start, stop = parse_xmltv_time(prog.attrib.get("start", "")), parse_xmltv_time(prog.attrib.get("stop", ""))
                if not start or not stop or stop < min_ts or start > max_ts: continue
                title_el = prog.find("title")
                title = title_el.text.strip() if title_el is not None and title_el.text else ""
                if title: epg_map.setdefault(target_id, []).append({"s": int(start), "e": int(stop), "t": title})
        except Exception as e:
            print(f"⚠️ EPG hatası ({url}): {e}")
    for k in epg_map: epg_map[k].sort(key=lambda x: x["s"])
    with open("dist/epg.json", "w", encoding="utf-8") as ef:
        json.dump(epg_map, ef, ensure_ascii=False, separators=(",", ":"))
    print(f"📺 EPG tamamlandı: {len(epg_map)} kanal için program rehberi yazıldı.")

def parse_json_channels(raw_text, source_meta):
    channels = []
    try:
        data = json.loads(raw_text)
        items = data if isinstance(data, list) else (data.get("channels") or data.get("kanallar") or data.get("list") or [])
        if not isinstance(items, list): return []
        for it in items:
            if not isinstance(it, dict): continue
            url = (it.get("url") or it.get("stream") or it.get("link") or it.get("m3u8") or "").strip()
            raw_name = (it.get("name") or it.get("title") or it.get("ad") or "").strip()
            if not url.startswith("http") or not raw_name: continue
            if any(b in raw_name.lower() for b in BLACKLIST_PATTERNS): continue
            channels.append({
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": (it.get("tvg_id") or it.get("epgId") or "").strip(),
                "logo": (it.get("logo") or it.get("img") or it.get("image") or "").strip(),
                "group": normalize_group(str(it.get("group") or it.get("category") or it.get("kategori") or "")),
                "country": source_meta["country"],
                "source": source_meta["name"],
                "url": url,
                "headers": {},
                "kodiprops": []
            })
    except Exception:
        pass
    return channels

def fetch_repo_m3us(owner_repo, default_country="GLB"):
    urls = []
    try:
        api = f"https://api.github.com/repos/{owner_repo}/git/trees/main?recursive=1"
        r = requests.get(api, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            r = requests.get(api.replace("/main?", "/master?"), headers=HEADERS, timeout=10)
        if r.status_code == 200:
            branch = "main" if "/main?" in r.url else "master"
            for item in r.json().get("tree", []):
                path = item.get("path", "")
                if item.get("type") == "blob" and path.lower().endswith((".m3u", ".m3u8", ".json")):
                    if path.lower().endswith(("package.json", "tsconfig.json", "manifest.json", "composer.json")): continue
                    urls.append({"name": f"{owner_repo.split('/')[-1]}/{path}", "country": default_country, "url": f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{path}"})
    except Exception as e:
        print(f"⚠️ Repo tarama hatası ({owner_repo}): {e}")
    return urls

def canonical_url(u):
    return re.sub(r"^http://", "https://", u.strip()).rstrip("/")

def load_uptime_history():
    hist = {}
    try:
        with open("dist/channels.json", "r", encoding="utf-8") as f:
            old = json.load(f)
            for ch in old.get("channels", []):
                for st in ch.get("streams", []):
                    cu = canonical_url(st.get("url", ""))
                    if cu:
                        hist[cu] = st.get("uptime_hits", 1) + 1
    except Exception:
        pass
    return hist

def infer_country(raw_c, name, grp, url):
    if raw_c and raw_c != "GLB": return raw_c
    s = f"{name} {grp} {url}".lower()
    if any(k in s for k in ["türkiye", "turkiye", "turk", "trt ", "atv", "kanal d", "show tv", "star tv", "tv8", "habertürk", "a haber", "halk tv", "sözcü", "beIN sports tr", ".tr/"]): return "TR"
    if any(k in s for k in ["finland", "suomi", "yle ", "mtv3", "nelonen", "sub ", "jim ", "liv ", "kutonen", ".fi/"]): return "FI"
    if any(k in s for k in ["usa", "united states", "cnn ", "fox ", "nbc", "cbs", "abc ", "espn", "msnbc", "cnbc", ".us/"]): return "US"
    return raw_c or "GLB"

def main():
    uptime_hist = load_uptime_history()
    all_sources = fetch_repo_m3us("tufanarel/knl", "TR") + fetch_repo_m3us("YosemiteSam6/turkiye-iptv-m3u-m3u8", "TR") + list(SOURCES) + fetch_repo_m3us("kegino/iptv-trimestral", "GLB")
    raw_channels, seen_urls = [], set()
    for src in all_sources:
        print(f"📥 İndiriliyor: {src['name']}...")
        try:
            resp = requests.get(src["url"], headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                parsed_list = parse_json_channels(resp.text, src) if src["url"].lower().endswith(".json") else parse_m3u(resp.text, src)
                for ch in parsed_list:
                    cu = canonical_url(ch["url"])
                    if cu not in seen_urls:
                        seen_urls.add(cu)
                        raw_channels.append(ch)
        except Exception as e:
            print(f"⚠️ Kaynak hatası ({src['name']}): {e}")

    print(f"🔍 Toplam {len(raw_channels)} benzersiz yayın bulundu. 2-Adımlı HLS ve CORS taraması başlıyor...")
    valid_streams = []
    with ThreadPoolExecutor(max_workers=100) as executor:
        for res in executor.map(validate_stream, raw_channels):
            if res: valid_streams.append(res)

    grouped = {}
    for st in valid_streams:
        key = f"{st['country']}_{st['name'].lower()}"
        if key not in grouped:
            grouped[key] = {"name": st["name"], "country": st["country"], "group": st["group"], "logo": st["logo"], "tvg_id": st["tvg_id"], "streams": []}
        if not grouped[key]["logo"] and st["logo"]: grouped[key]["logo"] = st["logo"]
        grouped[key]["streams"].append({"url": st["url"], "direct_web": st["direct_web"], "latency_ms": st.get("latency_ms", 999), "uptime_hits": uptime_hist.get(canonical_url(st["url"]), 1), "source": st["source"], "headers": st["headers"], "kodiprops": st.get("kodiprops", [])})

    final_channels = []
    for ch in grouped.values():
        ch["streams"].sort(key=lambda x: (not x["direct_web"], -x.get("uptime_hits", 1), x.get("latency_ms", 999)))
        ch["direct_web"] = any(s["direct_web"] for s in ch["streams"])
        final_channels.append(ch)
    final_channels.sort(key=lambda x: (x["country"], x["name"]))
    country_stats, group_stats = {}, {}
    for idx, ch in enumerate(final_channels, 1):
        ch["chno"] = idx
        country_stats[ch["country"]] = country_stats.get(ch["country"], 0) + 1
        group_stats[ch["group"]] = group_stats.get(ch["group"], 0) + 1

    build_epg_json(final_channels)

    with open("dist/channels.json", "w", encoding="utf-8") as jf:
        json.dump({
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_channels": len(final_channels),
            "total_streams": len(valid_streams),
            "stats": {"countries": country_stats, "groups": group_stats},
            "epg_sources": EPG_URLS,
            "channels": final_channels
        }, jf, ensure_ascii=False, indent=2)

    epg_line = f'#EXTM3U url-tvg="{",".join(EPG_URLS)}"\n'
    files = {
        "all": open("dist/playlist.m3u8", "w", encoding="utf-8"),
        "web": open("dist/web_only.m3u8", "w", encoding="utf-8"),
        "TR": open("dist/tr.m3u8", "w", encoding="utf-8"),
        "FI": open("dist/fi.m3u8", "w", encoding="utf-8"),
        "US": open("dist/us.m3u8", "w", encoding="utf-8"),
        "sports": open("dist/sports.m3u8", "w", encoding="utf-8"),
        "news": open("dist/news.m3u8", "w", encoding="utf-8")
    }
    counts = {k: 0 for k in files}
    for f in files.values(): f.write(epg_line)
    for ch in final_channels:
        for idx, st in enumerate(ch["streams"], 1):
            suffix = f" (Yedek {idx})" if idx > 1 else ""
            entry = f'#EXTINF:-1 tvg-chno="{ch["chno"]}" tvg-id="{ch["tvg_id"]}" tvg-logo="{ch["logo"]}" group-title="{ch["country"]} | {ch["group"]}",{ch["name"]}{suffix}\n'
            for kp in st.get("kodiprops", []): entry += f"{kp}\n"
            for k, v in st["headers"].items(): entry += f"#EXTVLCOPT:{k}={v}\n"
            entry += f'{st["url"]}\n'
            files["all"].write(entry); counts["all"] += 1
            if st["direct_web"]: files["web"].write(entry); counts["web"] += 1
            if ch["country"] in files: files[ch["country"]].write(entry); counts[ch["country"]] += 1
            if ch["group"] == "Spor": files["sports"].write(entry); counts["sports"] += 1
            if ch["group"] == "Haber": files["news"].write(entry); counts["news"] += 1
    for f in files.values(): f.close()
    catalog = [
        {"id": "all", "title": "Tüm Kanallar (Yedekli)", "path": "dist/playlist.m3u8", "count": counts["all"]},
        {"id": "web", "title": "Web / Tarayıcı Uyumlu", "path": "dist/web_only.m3u8", "count": counts["web"]},
        {"id": "tr", "title": "🇹🇷 Türkiye Kanalları", "path": "dist/tr.m3u8", "count": counts["TR"]},
        {"id": "fi", "title": "🇫🇮 Finlandiya Kanalları", "path": "dist/fi.m3u8", "count": counts["FI"]},
        {"id": "us", "title": "🇺🇸 ABD (USA) Kanalları", "path": "dist/us.m3u8", "count": counts["US"]},
        {"id": "sports", "title": "⚽ Spor Kanalları", "path": "dist/sports.m3u8", "count": counts["sports"]},
        {"id": "news", "title": "📰 Haber Kanalları", "path": "dist/news.m3u8", "count": counts["news"]}
    ]
    with open("dist/catalog.json", "w", encoding="utf-8") as cf:
        json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "playlists": catalog}, cf, ensure_ascii=False, indent=2)
    print(f"✅ Tamamlandı! {len(final_channels)} kanal ({len(valid_streams)} akış) -> playlist.m3u8, web_only.m3u8, tr.m3u8 ve fi.m3u8 üretildi.")

if __name__ == "__main__":
    main()
