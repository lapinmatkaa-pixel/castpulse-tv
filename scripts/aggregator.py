#!/usr/bin/env python3
import gzip, json, os, re, threading, time, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import requests
from requests.adapters import HTTPAdapter

_THREAD_LOCAL = threading.local()
MANIFEST_SAMPLE_LIMIT = 16384

def get_session():
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=0)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        _THREAD_LOCAL.session = sess
    return sess

def cors_allows_web(headers):
    acao = (headers.get("Access-Control-Allow-Origin") or "").strip()
    return acao == "*" or bool(re.match(r"^https?://[^\s,]+$", acao, flags=re.I))

def read_sample(resp, limit=MANIFEST_SAMPLE_LIMIT):
    buf = bytearray()
    for chunk in resp.iter_content(chunk_size=4096):
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) >= limit:
            break
    return bytes(buf[:limit]).decode("utf-8", errors="ignore")

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}

SOURCES = [
    {"name": "TiviMate-TR", "country": "TR", "url": "https://raw.githubusercontent.com/gsenbasak-stack/tivimate-tr/main/tr.m3u"},
    {"name": "TRCTV", "country": "TR", "url": "https://raw.githubusercontent.com/SelcukYolcu/trctv/main/trctv.m3u"},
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
    "trtspor": "TRT Spor", "trt spor": "TRT Spor", "trtbelgesel": "TRT Belgesel", "trt belgesel": "TRT Belgesel",
    "trtcocuk": "TRT Çocuk", "trt çocuk": "TRT Çocuk", "trtmuzik": "TRT Müzik", "trt müzik": "TRT Müzik",
    "atv": "ATV", "kanald": "Kanal D", "kanal d": "Kanal D", "showtv": "Show TV", "show tv": "Show TV",
    "startv": "Star TV", "star tv": "Star TV", "tv8": "TV8", "now": "NOW", "nowtv": "NOW", "fox": "NOW",
    "ntv": "NTV", "cnnturk": "CNN Türk", "cnn türk": "CNN Türk", "haberturk": "Habertürk", "habertürk": "Habertürk",
    "ahaber": "A Haber", "a haber": "A Haber", "aspor": "A Spor", "a spor": "A Spor",
    "halktv": "Halk TV", "halk tv": "Halk TV", "sozcutv": "Sözcü TV", "sözcü tv": "Sözcü TV",
    "yletv1": "Yle TV1", "yle tv1": "Yle TV1", "yletv2": "Yle TV2", "yle tv2": "Yle TV2",
    "yleteemafem": "Yle Teema & Fem", "mtv3": "MTV3", "nelonen": "Nelonen", "sub": "Sub", "jim": "Jim", "liv": "Liv"
}

BLACKLIST_PATTERNS = ["xxx", "adult", "porn", "erotic", "18+", "sex", "brazzers", "playboy"]

def normalize_name(raw):
    clean = re.sub(r"\[[^\]]*\]|\([^\)]*\)", "", raw).strip()
    clean = re.sub(r"\s+(HD|FHD|UHD|4K|SD|TR|FI|US)$", "", clean, flags=re.I).strip()
    key = re.sub(r"[^a-z0-9ğüşöçıäö]", "", clean.lower())
    return CHANNEL_ALIASES.get(key, clean)

def normalize_group(raw):
    g = (raw or "").lower()
    if any(k in g for k in ["sport", "spor", "futbol", "football"]): return "Spor"
    if any(k in g for k in ["news", "haber", "uutiset", "notizie"]): return "Haber"
    if any(k in g for k in ["doc", "belgesel", "history", "nature"]): return "Belgesel"
    if any(k in g for k in ["kid", "çocuk", "cocuk", "child", "cartoon", "lasten"]): return "Çocuk"
    if any(k in g for k in ["movie", "cinema", "sinema", "film", "dizi", "series"]): return "Sinema & Dizi"
    if any(k in g for k in ["yerel", "local", "regional"]): return "Yerel"
    if any(k in g for k in ["radio", "radyo"]): return "Radyo"
    if any(k in g for k in ["music", "müzik", "muzik", "musica"]): return "Müzik"
    return "Ulusal / Genel"

def infer_country(raw_c, name, grp, url):
    if raw_c and raw_c != "GLB": return raw_c
    s = f"{name} {grp} {url}".lower()
    if any(k in s for k in ["türkiye", "turkiye", "turk", "trt ", "atv", "kanal d", "show tv", "star tv", "tv8", "habertürk", "a haber", "halk tv", "sözcü", ".tr/"]): return "TR"
    if any(k in s for k in ["finland", "suomi", "yle ", "mtv3", "nelonen", "sub ", "jim ", "liv ", "kutonen", ".fi/"]): return "FI"
    if any(k in s for k in ["usa", "united states", "cnn ", "fox ", "nbc", "cbs", "abc ", "espn", "msnbc", "cnbc", ".us/"]): return "US"
    return raw_c or "GLB"

def canonical_url(u):
    return re.sub(r"^http://", "https://", u.strip()).rstrip("/")

def load_uptime_history():
    hist = {}
    try:
        with open("dist/channels.json", "r", encoding="utf-8") as f:
            for ch in json.load(f).get("channels", []):
                for st in ch.get("streams", []):
                    cu = canonical_url(st.get("url", ""))
                    if cu: hist[cu] = st.get("uptime_hits", 1) + 1
    except Exception:
        pass
    return hist

def load_iptv_org_meta():
    ch_map, logo_map = {}, {}
    try:
        r_ch = requests.get("https://iptv-org.github.io/api/channels.json", headers=HEADERS, timeout=12)
        if r_ch.status_code == 200:
            for it in r_ch.json():
                cid = it.get("id", "")
                if cid:
                    ch_map[cid.lower()] = {"country": (it.get("country") or "").upper(), "cats": it.get("categories") or [], "langs": it.get("languages") or []}
        r_lg = requests.get("https://iptv-org.github.io/api/logos.json", headers=HEADERS, timeout=12)
        if r_lg.status_code == 200:
            for lg in r_lg.json():
                cid = (lg.get("channel") or "").lower()
                if cid and cid not in logo_map and lg.get("url"): logo_map[cid] = lg["url"]
    except Exception as e:
        print(f"⚠️ iptv-org API meta uyarı: {e}")
    return ch_map, logo_map

def is_ipv6_stream(url, raw_name=""):
    u = url.lower()
    return bool(re.match(r"^https?://\[", u)) or ("ipv6" in raw_name.lower()) or ("ipv6" in u)

def parse_txt_channels(raw_text, source_meta):
    channels, cur_grp = [], "Ulusal / Genel"
    for line in raw_text.splitlines():
        line = line.strip()
        if not line: continue
        if "#genre#" in line.lower():
            cur_grp = normalize_group(line.split(",")[0].strip())
            continue
        if "," in line and "http" in line:
            parts = line.split(",", 1)
            raw_name, url = parts[0].strip(), parts[1].strip()
            if not url.startswith("http") or not raw_name: continue
            if any(b in raw_name.lower() for b in BLACKLIST_PATTERNS): continue
            channels.append({
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": "", "logo": "", "group": cur_grp,
                "res": 0, "geo_blocked": False, "ipv6": is_ipv6_stream(url, raw_name), "ipv6": is_ipv6_stream(url, raw_name),
                "country": infer_country(source_meta["country"], raw_name, cur_grp, url),
                "source": source_meta["name"], "url": url, "headers": {}, "kodiprops": []
            })
    return channels

def parse_embedded_streams(raw_text, source_meta):
    channels, seen = [], set()
    pat = re.compile(r"(?:(?:title|name|ad|channel)\s*[:=]\s*[\x22\x27]([^\x22\x27<>{}]{2,45})[\x22\x27][^\n]{0,160}?)?(https?://[^\s\x22\x27<>\\]+\.m3u8(?:\?[^\s\x22\x27<>\\]*)?)", re.I)
    for m in pat.finditer(raw_text):
        url = m.group(2).strip()
        if url in seen: continue
        seen.add(url)
        raw_name = (m.group(1) or url.split("/")[-1].split(".")[0].replace("_", " ").replace("-", " ")).strip()
        if len(raw_name) < 2 or any(b in raw_name.lower() for b in BLACKLIST_PATTERNS): continue
        channels.append({
            "name": normalize_name(raw_name) or raw_name,
            "tvg_id": "", "logo": "", "group": "Ulusal / Genel",
            "res": 0, "geo_blocked": False, "ipv6": is_ipv6_stream(url, raw_name),
            "country": infer_country(source_meta["country"], raw_name, "", url),
            "source": source_meta["name"], "url": url, "headers": {}, "kodiprops": []
        })
    return channels

def parse_m3u(text, source_meta):
    channels, current_meta, vlc_opts, kodi_props = [], {}, {}, []
    for line in text.splitlines():
        line = line.strip()
        if not line: continue
        if line.startswith("#EXTINF:"):
            tvg_id = re.search(r'tvg-id="([^"]*)"', line)
            logo = re.search(r'tvg-logo="([^"]*)"', line)
            grp = re.search(r'group-title="([^"]*)"', line)
            ctry = re.search(r'tvg-country="([A-Z]{2})"', line)
            raw_name = line.split(",")[-1].strip() if "," in line else "Bilinmeyen Kanal"
            if any(b in raw_name.lower() for b in BLACKLIST_PATTERNS):
                current_meta = {}; continue
            tvg_id_val = tvg_id.group(1).strip() if tvg_id else ""
            grp_raw = grp.group(1).strip() if grp else ""
            raw_c = ctry.group(1) if ctry else (tvg_id_val.split(".")[-1].upper() if "." in tvg_id_val and len(tvg_id_val.split(".")[-1]) == 2 else source_meta["country"])
            res_m = re.search(r"\((\d{3,4})p\)", raw_name)
            current_meta = {
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": tvg_id_val,
                "logo": logo.group(1).strip() if logo else "",
                "group": normalize_group(grp_raw),
                "res": int(res_m.group(1)) if res_m else 0,
                "geo_blocked": ("[geo-blocked]" in raw_name.lower()),
                "ipv6": is_ipv6_stream("", raw_name),
                "country": infer_country(raw_c, raw_name, grp_raw, ""),
                "source": source_meta["name"]
            }
        elif line.startswith("#KODIPROP:"):
            kodi_props.append(line)
        elif line.startswith("#EXTVLCOPT:"):
            kv = line.replace("#EXTVLCOPT:", "").split("=", 1)
            if len(kv) == 2:
                k = kv[0].lower()
                if "user-agent" in k: vlc_opts["User-Agent"] = kv[1]
                elif "referrer" in k: vlc_opts["Referer"] = kv[1]
        elif line.startswith("http") and current_meta:
            current_meta["url"] = line
            current_meta["ipv6"] = current_meta.get("ipv6", False) or is_ipv6_stream(line, current_meta["name"])
            current_meta["headers"] = vlc_opts.copy()
            current_meta["kodiprops"] = kodi_props.copy()
            channels.append(current_meta)
            current_meta, vlc_opts, kodi_props = {}, {}, []
    return channels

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
            grp_raw = str(it.get("group") or it.get("category") or it.get("kategori") or "")
            channels.append({
                "name": normalize_name(raw_name) or raw_name,
                "tvg_id": (it.get("tvg_id") or it.get("epgId") or "").strip(),
                "logo": (it.get("logo") or it.get("img") or it.get("image") or "").strip(),
                "group": normalize_group(grp_raw),
                "res": 0, "geo_blocked": False, "ipv6": is_ipv6_stream(url, raw_name),
                "country": infer_country(source_meta["country"], raw_name, grp_raw, url),
                "source": source_meta["name"], "url": url, "headers": {}, "kodiprops": []
            })
    except Exception:
        pass
    return channels

def fetch_repo_sources(owner_repo, default_country="GLB"):
    urls = []
    skip_json = ("package.json", "tsconfig.json", "manifest.json", "composer.json", "project.json", "components.json", "settings.json")
    try:
        api = f"https://api.github.com/repos/{owner_repo}/git/trees/main?recursive=1"
        r = requests.get(api, headers=HEADERS, timeout=10)
        if r.status_code != 200: r = requests.get(api.replace("/main?", "/master?"), headers=HEADERS, timeout=10)
        if r.status_code == 200:
            branch = "main" if "/main?" in r.url else "master"
            for item in r.json().get("tree", []):
                path = item.get("path", "")
                if item.get("type") == "blob" and path.lower().endswith((".m3u", ".m3u8", ".json", ".txt", ".html", ".js")):
                    if "ipv6" in path.lower() or "readme" in path.lower(): continue
                    if "/." in path or path.startswith(".") or path.lower().endswith(skip_json): continue
                    urls.append({"name": f"{owner_repo.split('/')[-1]}/{path}", "country": default_country, "url": f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{path}"})
    except Exception as e:
        print(f"⚠️ Repo tarama hatası ({owner_repo}): {e}")
    return urls

def validate_stream(ch):
    req_headers = {**HEADERS, **ch.get("headers", {})}
    sess = get_session()
    r, r2 = None, None
    try:
        t0 = time.monotonic()
        r = sess.get(ch["url"], headers=req_headers, timeout=(3, 4), stream=True, allow_redirects=True)
        if r.status_code not in (200, 206):
            return None
        ctype = r.headers.get("Content-Type", "").lower()
        cors_ok = cors_allows_web(r.headers)
        final_url = r.url
        chunk = read_sample(r)
        r.close()
        r = None
        is_hls = "#EXTM3U" in chunk or "mpegurl" in ctype or ch["url"].lower().split("?")[0].endswith(".m3u8")
        is_media = any(t in ctype for t in ["video/", "audio/", "octet-stream"])
        if not (is_hls or is_media):
            return None
        if "#EXT-X-STREAM-INF" in chunk:
            sub = next((l.strip() for l in chunk.splitlines() if l.strip() and not l.startswith("#")), "")
            if sub:
                sub_url = sub if sub.startswith("http") else requests.compat.urljoin(final_url, sub)
                r2 = sess.get(sub_url, headers=req_headers, timeout=(3, 4), stream=True, allow_redirects=True)
                if r2.status_code not in (200, 206):
                    return None
                c2 = read_sample(r2)
                r2.close()
                r2 = None
                if "#EXTINF" not in c2 and not any(ext in c2.lower() for ext in [".ts", ".m4s", ".mp4", ".aac"]):
                    return None
        elif is_hls and "#EXTINF" not in chunk and not any(ext in chunk.lower() for ext in [".ts", ".m4s", ".mp4", ".aac"]):
            return None
        ch["final_url"] = final_url
        ch["latency_ms"] = int((time.monotonic() - t0) * 1000)
        ch["direct_web"] = cors_ok and not bool(ch.get("headers"))
        return ch
    except Exception:
        return None
    finally:
        for resp in (r, r2):
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass

def fetch_epg(valid_ids):
    now_ts = int(datetime.now(timezone.utc).timestamp())
    epg_map = {}
    for url in EPG_URLS:
        try:
            print(f"📅 EPG indiriliyor: {url}...")
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200: continue
            raw = gzip.decompress(r.content) if url.endswith(".gz") else r.content
            root = ET.fromstring(raw)
            for prog in root.findall("programme"):
                cid = prog.attrib.get("channel", "")
                if cid not in valid_ids: continue
                s_str, e_str = prog.attrib.get("start", "")[:14], prog.attrib.get("stop", "")[:14]
                if len(s_str) < 14 or len(e_str) < 14: continue
                s_ts = int(datetime.strptime(s_str, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp())
                e_ts = int(datetime.strptime(e_str, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp())
                if e_ts < now_ts - 3600 or s_ts > now_ts + 43200: continue
                title_el = prog.find("title")
                title = title_el.text.strip() if title_el is not None and title_el.text else ""
                if title: epg_map.setdefault(cid, []).append({"s": s_ts, "e": e_ts, "t": title})
        except Exception as e:
            print(f"⚠️ EPG uyarısı ({url}): {e}")
    for cid in epg_map: epg_map[cid].sort(key=lambda x: x["s"])
    return epg_map

def fetch_source_channels(src):
    resp = None
    try:
        print(f"📥 İndiriliyor: {src['name']}...")
        resp = requests.get(src["url"], headers=HEADERS, timeout=15)
        if resp.status_code != 200:
            return []
        u_low = src["url"].lower()
        if u_low.endswith(".json"):
            return parse_json_channels(resp.text, src)
        if u_low.endswith(".txt"):
            return parse_txt_channels(resp.text, src)
        if u_low.endswith((".html", ".js")):
            return parse_embedded_streams(resp.text, src)
        return parse_m3u(resp.text, src)
    except Exception as e:
        print(f"⚠️ Kaynak hatası ({src['name']}): {e}")
        return []
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

def main():
    os.makedirs("dist", exist_ok=True)
    uptime_hist = load_uptime_history()
    org_ch_map, org_logo_map = load_iptv_org_meta()
    all_sources = fetch_repo_sources("tufanarel/knl", "TR") + fetch_repo_sources("YosemiteSam6/turkiye-iptv-m3u-m3u8", "TR") + list(SOURCES) + fetch_repo_sources("kegino/iptv-trimestral", "GLB") + fetch_repo_sources("HerbertHe/iptv-sources", "GLB") + fetch_repo_sources("selcuksports247/selcuksports", "TR") + fetch_repo_sources("hayatiptv/iptv", "TR") + fetch_repo_sources("oguzhan18/canl-tv-izle", "TR") + fetch_repo_sources("BL4st16/World_IPTV", "GLB") + fetch_repo_sources("Koodattu/suomiwow.vaarattu.tv", "FI") + fetch_repo_sources("konsensus-llc/plebflix-tv", "GLB") + fetch_repo_sources("kedegurpitmopix/natitjs", "TR") + fetch_repo_sources("sherkux/ujstjs", "TR")
    raw_channels, seen_urls = [], set()
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch_source_channels, src) for src in all_sources]
        source_results = [fut.result() for fut in futures]
    for parsed in source_results:
        for ch in parsed:
            cu = canonical_url(ch["url"])
            if cu not in seen_urls:
                seen_urls.add(cu)
                raw_channels.append(ch)

    print(f"🔍 Toplam {len(raw_channels)} benzersiz yayın bulundu. 2-Adımlı HLS ve CORS taraması başlıyor...")
    valid_channels = []
    with ThreadPoolExecutor(max_workers=100) as pool:
        futures = [pool.submit(validate_stream, ch) for ch in raw_channels]
        for fut in as_completed(futures):
            res = fut.result()
            if res: valid_channels.append(res)

    seen_final, deduped_valid, src_stats = set(), [], {}
    for ch in valid_channels:
        s_name = ch.get("source", "Bilinmeyen")
        st_rec = src_stats.setdefault(s_name, {"ok": 0, "latencies": []})
        st_rec["ok"] += 1
        st_rec["latencies"].append(ch.get("latency_ms", 999))
        f_cu = canonical_url(ch.get("final_url") or ch["url"])
        if f_cu not in seen_final:
            seen_final.add(f_cu)
            deduped_valid.append(ch)
    valid_channels = deduped_valid

    health_report = {s: {"ok": d["ok"], "avg_latency_ms": int(sum(d["latencies"]) / len(d["latencies"]))} for s, d in sorted(src_stats.items(), key=lambda x: -x[1]["ok"])}
    with open("dist/health.json", "w", encoding="utf-8") as hf:
        json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "sources": health_report}, hf, ensure_ascii=False, indent=2)

    for ch in valid_channels:
        meta = org_ch_map.get(ch.get("tvg_id", "").lower())
        if meta:
            if ch["country"] == "GLB" and len(meta["country"]) == 2: ch["country"] = meta["country"]
            if ch["group"] == "Ulusal / Genel" and meta["cats"]: ch["group"] = normalize_group(meta["cats"][0])
            ch["lang"] = meta["langs"][0] if meta["langs"] else ""
        if not ch.get("logo") and ch.get("tvg_id"): ch["logo"] = org_logo_map.get(ch["tvg_id"].lower(), "")

    grouped = {}
    for st in valid_channels:
        key = (st["country"], st["name"].lower())
        if key not in grouped:
            grouped[key] = {"name": st["name"], "country": st["country"], "group": st["group"], "logo": st["logo"], "tvg_id": st["tvg_id"], "lang": st.get("lang", ""), "direct_web": st["direct_web"], "streams": []}
        else:
            if not grouped[key]["logo"] and st["logo"]: grouped[key]["logo"] = st["logo"]
            if not grouped[key]["tvg_id"] and st["tvg_id"]: grouped[key]["tvg_id"] = st["tvg_id"]
            if st["direct_web"]: grouped[key]["direct_web"] = True
        grouped[key]["streams"].append({"url": st["url"], "direct_web": st["direct_web"], "latency_ms": st.get("latency_ms", 999), "res": st.get("res", 0), "geo_blocked": st.get("geo_blocked", False), "ipv6": st.get("ipv6", False), "uptime_hits": uptime_hist.get(canonical_url(st["url"]), 1), "source": st["source"], "headers": st.get("headers", {}), "kodiprops": st.get("kodiprops", [])})

    final_channels = list(grouped.values())
    COUNTRY_PRIO = {"TR": 0, "FI": 1, "US": 2}
    TR_ORDER = {"TRT 1": 1, "ATV": 2, "Kanal D": 3, "Show TV": 4, "Star TV": 5, "TV8": 6, "NOW": 7, "TRT Haber": 8, "NTV": 9, "CNN Türk": 10, "Habertürk": 11, "A Haber": 12, "Halk TV": 13, "Sözcü TV": 14, "TRT Spor": 15, "A Spor": 16, "TRT Belgesel": 17, "TRT Çocuk": 18, "TRT Müzik": 19}
    final_channels.sort(key=lambda x: (COUNTRY_PRIO.get(x["country"], 9), TR_ORDER.get(x["name"], 999) if x["country"] == "TR" else 999, x["country"], x["name"]))

    for idx, ch in enumerate(final_channels, 1):
        ch["chno"] = idx
        ch["streams"].sort(key=lambda x: (not x["direct_web"], x.get("ipv6", False), x.get("geo_blocked", False), -x.get("res", 0), -x.get("uptime_hits", 1), x.get("latency_ms", 999)))

    epg_data = fetch_epg({c["tvg_id"] for c in final_channels if c["tvg_id"]})
    with open("dist/epg.json", "w", encoding="utf-8") as ef: json.dump(epg_data, ef, ensure_ascii=False)

    epg_joined = ",".join(EPG_URLS)
    epg_line = f'#EXTM3U url-tvg="{epg_joined}" x-tvg-url="{epg_joined}"\n'
    files = {"all": open("dist/playlist.m3u8", "w", encoding="utf-8"), "web": open("dist/web_only.m3u8", "w", encoding="utf-8"), "TR": open("dist/tr.m3u8", "w", encoding="utf-8"), "FI": open("dist/fi.m3u8", "w", encoding="utf-8"), "US": open("dist/us.m3u8", "w", encoding="utf-8"), "sports": open("dist/sports.m3u8", "w", encoding="utf-8"), "news": open("dist/news.m3u8", "w", encoding="utf-8")}
    counts = {k: 0 for k in files}
    try:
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
    finally:
        for f in files.values():
            try:
                f.close()
            except Exception:
                pass

    catalog = [
        {"id": "all", "title": "Tüm Kanallar (Yedekli)", "path": "dist/playlist.m3u8", "count": counts["all"]},
        {"id": "web", "title": "Web / Tarayıcı Uyumlu", "path": "dist/web_only.m3u8", "count": counts["web"]},
        {"id": "tr", "title": "🇹🇷 Türkiye Kanalları", "path": "dist/tr.m3u8", "count": counts["TR"]},
        {"id": "fi", "title": "🇫🇮 Finlandiya Kanalları", "path": "dist/fi.m3u8", "count": counts["FI"]},
        {"id": "us", "title": "🇺🇸 ABD (USA) Kanalları", "path": "dist/us.m3u8", "count": counts["US"]},
        {"id": "sports", "title": "⚽ Spor Kanalları", "path": "dist/sports.m3u8", "count": counts["sports"]},
        {"id": "news", "title": "📰 Haber Kanalları", "path": "dist/news.m3u8", "count": counts["news"]}
    ]
    with open("dist/catalog.json", "w", encoding="utf-8") as cf: json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "playlists": catalog}, cf, ensure_ascii=False, indent=2)
    with open("dist/channels.json", "w", encoding="utf-8") as jf: json.dump({"updated_at": datetime.now(timezone.utc).isoformat(), "total_channels": len(final_channels), "channels": final_channels}, jf, ensure_ascii=False)
    print(f"✅ Tamamlandı! {len(final_channels)} kanal ({counts['all']} akış) üretildi.")

if __name__ == "__main__":
    main()
