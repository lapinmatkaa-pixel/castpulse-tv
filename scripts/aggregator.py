import re
import json
import requests
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

SOURCES = [
    {"name": "HayatIPTV", "country": "TR", "url": "https://raw.githubusercontent.com/hayatiptv/iptv/main/iptv.m3u"},
    {"name": "IPTV-Org TR", "country": "TR", "url": "https://iptv-org.github.io/iptv/countries/tr.m3u"},
    {"name": "Free-TV TR", "country": "TR", "url": "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_turkey.m3u8"},
    {"name": "IPTV-Org FI", "country": "FI", "url": "https://iptv-org.github.io/iptv/countries/fi.m3u"},
    {"name": "Free-TV FI", "country": "FI", "url": "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_finland.m3u8"},
    {"name": "IPTV-Italia", "country": "IT", "url": "https://raw.githubusercontent.com/Tundrak/IPTV-Italia/main/iptvit-epg.m3u"},
    {"name": "IPTV-Org ES", "country": "ES", "url": "https://iptv-org.github.io/iptv/countries/es.m3u"}
]

EPG_URLS = [
    "https://epgshare01.online/epgshare01/epg_ripper_TR1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_FI1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_IT1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_ES1.xml.gz"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
}

def normalize_name(name):
    clean = re.sub(r'\[[^\]]*\]|\([^\)]*\)', '', name)
    clean = re.sub(r'\b(HD|FHD|SD|4K|720p|1080p|Yedek|Backup|TR|FI|IT|ES)\b', '', clean, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', clean).strip()

def normalize_group(group):
    g = group.lower()
    if any(k in g for k in ["news", "haber", "notizie", "uutiset", "noticias"]): return "Haber"
    if any(k in g for k in ["sport", "spor", "urheilu", "deportes"]): return "Spor"
    if any(k in g for k in ["kid", "çocuk", "cocuk", "bambini", "lapset", "infantil"]): return "Çocuk"
    if any(k in g for k in ["doc", "belgesel", "dokument", "documental"]): return "Belgesel"
    if any(k in g for k in ["music", "müzik", "muzik", "musica"]): return "Müzik"
    if any(k in g for k in ["movie", "cinema", "sinema", "film", "elokuva", "cine"]): return "Sinema"
    return "Ulusal / Genel"

def parse_m3u(content, source_meta):
    channels = []
    current_meta = {}
    vlc_opts = {}

    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            tvg_id = re.search(r'tvg-id="([^"]*)"', line)
            tvg_logo = re.search(r'tvg-logo="([^"]*)"', line)
            group = re.search(r'group-title="([^"]*)"', line)
            raw_name = line.split(",")[-1].strip() if "," in line else "Bilinmeyen Kanal"
            
            current_meta = {
                "raw_name": raw_name,
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": tvg_id.group(1) if tvg_id else "",
                "logo": tvg_logo.group(1) if tvg_logo else "",
                "group": normalize_group(group.group(1) if group else ""),
                "country": source_meta["country"],
                "source": source_meta["name"]
            }
        elif line.startswith("#EXTVLCOPT:"):
            opt = line.replace("#EXTVLCOPT:", "")
            if "=" in opt:
                k, v = opt.split("=", 1)
                vlc_opts[k.strip().lower()] = v.strip()
        elif line.startswith("#EXTHTTP:"):
            try:
                ext_json = json.loads(line.replace("#EXTHTTP:", "").strip())
                for k, v in ext_json.items():
                    if k.lower() == "user-agent": vlc_opts["http-user-agent"] = v
                    elif k.lower() == "referer": vlc_opts["http-referrer"] = v
            except Exception:
                pass
        elif line.startswith("http"):
            if current_meta:
                current_meta["url"] = line
                current_meta["headers"] = vlc_opts.copy()
                channels.append(current_meta)
                current_meta = {}
                vlc_opts = {}
    return channels

def validate_stream(ch):
    req_headers = HEADERS.copy()
    if "http-user-agent" in ch["headers"]:
        req_headers["User-Agent"] = ch["headers"]["http-user-agent"]
    if "http-referrer" in ch["headers"]:
        req_headers["Referer"] = ch["headers"]["http-referrer"]

    try:
        r = requests.get(ch["url"], headers=req_headers, timeout=6, stream=True, allow_redirects=True)
        if r.status_code == 200:
            chunk = next(r.iter_content(chunk_size=512), b"").decode("utf-8", errors="ignore")
            r.close()
            if "#EXTM3U" in chunk or ".ts" in chunk or ".m3u8" in chunk or "video" in r.headers.get("Content-Type", ""):
                cors = r.headers.get("Access-Control-Allow-Origin", "")
                ch["direct_web"] = (cors == "*" or "http" in cors) and not bool(ch["headers"])
                return ch
    except Exception:
        pass
    return None

def main():
    raw_channels = []
    seen_urls = set()

    for src in SOURCES:
        print(f"📥 İndiriliyor: {src['name']}...")
        try:
            resp = requests.get(src["url"], headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                for ch in parse_m3u(resp.text, src):
                    if ch["url"] not in seen_urls:
                        seen_urls.add(ch["url"])
                        raw_channels.append(ch)
        except Exception as e:
            print(f"⚠️ Kaynak hatası ({src['name']}): {e}")

    print(f"🔍 Toplam {len(raw_channels)} benzersiz yayın bulundu. Sağlık, #EXTHTTP ve CORS taraması başlıyor...")

    valid_streams = []
    with ThreadPoolExecutor(max_workers=25) as executor:
        for res in executor.map(validate_stream, raw_channels):
            if res:
                valid_streams.append(res)

    grouped = {}
    for st in valid_streams:
        key = f"{st['country']}_{st['name'].lower()}"
        if key not in grouped:
            grouped[key] = {
                "name": st["name"],
                "country": st["country"],
                "group": st["group"],
                "logo": st["logo"],
                "tvg_id": st["tvg_id"],
                "streams": []
            }
        if not grouped[key]["logo"] and st["logo"]:
            grouped[key]["logo"] = st["logo"]
        grouped[key]["streams"].append({
            "url": st["url"],
            "direct_web": st["direct_web"],
            "source": st["source"],
            "headers": st["headers"]
        })

    final_channels = []
    for ch in grouped.values():
        ch["streams"].sort(key=lambda x: (not x["direct_web"], x["source"]))
        ch["direct_web"] = any(s["direct_web"] for s in ch["streams"])
        final_channels.append(ch)

    final_channels.sort(key=lambda x: (x["country"], x["name"]))

    with open("dist/channels.json", "w", encoding="utf-8") as jf:
        json.dump({
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_channels": len(final_channels),
            "total_streams": len(valid_streams),
            "epg_sources": EPG_URLS,
            "channels": final_channels
        }, jf, ensure_ascii=False, indent=2)

    epg_line = f'#EXTM3U url-tvg="{",".join(EPG_URLS)}"\n'
    with open("dist/playlist.m3u8", "w", encoding="utf-8") as mf, open("dist/web_only.m3u8", "w", encoding="utf-8") as wf:
        mf.write(epg_line)
        wf.write(epg_line)
        for ch in final_channels:
            for idx, st in enumerate(ch["streams"], 1):
                suffix = f" (Yedek {idx})" if idx > 1 else ""
                entry = f'#EXTINF:-1 tvg-id="{ch["tvg_id"]}" tvg-logo="{ch["logo"]}" group-title="{ch["country"]} | {ch["group"]}",{ch["name"]}{suffix}\n'
                for k, v in st["headers"].items():
                    entry += f"#EXTVLCOPT:{k}={v}\n"
                entry += f'{st["url"]}\n'
                mf.write(entry)
                if st["direct_web"]:
                    wf.write(entry)

    build_epg_json(final_channels)
    with open("dist/channels.json", "w", encoding="utf-8") as jf:
        json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "total_channels": len(final_channels), "total_streams": len(valid_streams), "epg_sources": EPG_URLS, "channels": final_channels}, jf, ensure_ascii=False, indent=2)
    print(f"✅ Tamamlandı! {len(final_channels)} kanal ({len(valid_streams)} akış) -> channels.json, playlist.m3u8 ve web_only.m3u8 üretildi.")



import gzip
import xml.etree.ElementTree as ET
from datetime import timedelta

def parse_xmltv_time(ts):
    # Format: 20261213033000 +0200
    m = re.match(r'^(\d{14})\s*([+-]\d{4})?', ts.strip())
    if not m:
        return None
    dt = datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
    tz = m.group(2)
    if tz:
        sign = 1 if tz[0] == '+' else -1
        offset = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * sign
        dt = dt - offset
    return dt.replace(tzinfo=timezone.utc).timestamp()

def build_epg_json(channels):
    id_map = {}
    name_map = {}
    for ch in channels:
        if ch.get("tvg_id"):
            id_map[ch["tvg_id"].lower()] = ch["tvg_id"]
        norm = normalize_name(ch["name"]).lower()
        if norm:
            name_map[norm] = ch.get("tvg_id") or ch["name"]
            if not ch.get("tvg_id"):
                ch["tvg_id"] = ch["name"]

    now_ts = datetime.now(timezone.utc).timestamp()
    min_ts = now_ts - 3 * 3600
    max_ts = now_ts + 12 * 3600
    epg_map = {}

    for url in EPG_URLS:
        print(f"📅 EPG indiriliyor: {url}...")
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200:
                continue
            raw = gzip.decompress(r.content) if r.content[:2] == b"\x1f\x8b" else r.content
            root = ET.fromstring(raw)
            xml_ch_to_target = {}
            for ch_el in root.findall("channel"):
                cid = ch_el.attrib.get("id", "")
                if cid.lower() in id_map:
                    xml_ch_to_target[cid] = id_map[cid.lower()]
                    continue
                for dn in ch_el.findall("display-name"):
                    if dn.text:
                        dn_norm = normalize_name(dn.text).lower()
                        if dn_norm in name_map:
                            xml_ch_to_target[cid] = name_map[dn_norm]
                            break

            for prog in root.findall("programme"):
                cid = prog.attrib.get("channel", "")
                target_id = xml_ch_to_target.get(cid) or id_map.get(cid.lower())
                if not target_id:
                    continue
                start = parse_xmltv_time(prog.attrib.get("start", ""))
                stop = parse_xmltv_time(prog.attrib.get("stop", ""))
                if not start or not stop or stop < min_ts or start > max_ts:
                    continue
                title_el = prog.find("title")
                title = title_el.text.strip() if title_el is not None and title_el.text else ""
                if title:
                    epg_map.setdefault(target_id, []).append({"s": int(start), "e": int(stop), "t": title})
        except Exception as e:
            print(f"⚠️ EPG hatası ({url}): {e}")

    for k in epg_map:
        epg_map[k].sort(key=lambda x: x["s"])

    with open("dist/epg.json", "w", encoding="utf-8") as ef:
        json.dump(epg_map, ef, ensure_ascii=False, separators=(",", ":"))
    print(f"📺 EPG tamamlandı: {len(epg_map)} kanal için program rehberi yazıldı.")

if __name__ == "__main__":
    main()
