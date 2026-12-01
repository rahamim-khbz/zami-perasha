#!/usr/bin/env python3
"""Generate a Pocket Casts–compatible RSS 2.0 feed for Abe Zami Weekly Perasha + Haftara.

Uses only the Python 3 standard library so it runs cleanly in GitHub Actions with zero
pip dependencies. Queries Hebcal (Diaspora schedule) for the rolling 2-week window
(previous Shabbat + upcoming Shabbat), maps to Pizmonim.org MP3 URLs from catalog.json,
and writes zami-perasha/feed.xml.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import re
import urllib.parse
import urllib.request
from xml.etree import ElementTree as ET

BASE_SITE_URL = "https://rahamim-khbz.github.io/zami-perasha"
FEED_URL = f"{BASE_SITE_URL}/feed.xml"
HEBCAL_SHABBAT_URL = "https://www.hebcal.com/shabbat"
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class PerashaInfo:
    number: int
    pizmonim_name: str
    hebrew_name: str
    sefer: str
    hebcal_aliases: tuple[str, ...]


PERASHIYOT: tuple[PerashaInfo, ...] = (
    # Bereshit (01-12)
    PerashaInfo(1, "Bereshit", "בראשית", "Bereshit", ("Bereshit", "Bereishit", "Bereshis")),
    PerashaInfo(2, "Noah", "נח", "Bereshit", ("Noah", "Noach")),
    PerashaInfo(3, "Lekh Lekha", "לך לך", "Bereshit", ("Lekh Lekha", "Lech-Lecha", "Lech Lecha")),
    PerashaInfo(4, "Vayera", "וירא", "Bereshit", ("Vayera", "Vayeira")),
    PerashaInfo(5, "Haye Sarah", "חיי שרה", "Bereshit", ("Haye Sarah", "Chayei Sara", "Chayei Sarah")),
    PerashaInfo(6, "Toledot", "תולדות", "Bereshit", ("Toledot", "Toldot")),
    PerashaInfo(7, "Vayesse", "ויצא", "Bereshit", ("Vayesse", "Vayetzei", "Vayeitzei", "Vayetze")),
    PerashaInfo(8, "Vayishlah", "וישלח", "Bereshit", ("Vayishlah", "Vayishlach")),
    PerashaInfo(9, "Vayesheb", "וישב", "Bereshit", ("Vayesheb", "Vayeshev")),
    PerashaInfo(10, "Miqes", "מקץ", "Bereshit", ("Miqes", "Miketz", "Mikeitz")),
    PerashaInfo(11, "Vayigash", "ויגש", "Bereshit", ("Vayigash",)),
    PerashaInfo(12, "Vayehi", "ויחי", "Bereshit", ("Vayehi", "Vayechi")),
    # Shemot (13-23)
    PerashaInfo(13, "Shemot", "שמות", "Shemot", ("Shemot", "Shemos")),
    PerashaInfo(14, "Vaera", "וארא", "Shemot", ("Vaera", "Va'eira", "Vaeira")),
    PerashaInfo(15, "Bo", "בא", "Shemot", ("Bo",)),
    PerashaInfo(16, "Beshalah", "בשלח", "Shemot", ("Beshalah", "Beshalach")),
    PerashaInfo(17, "Yitro", "יתרו", "Shemot", ("Yitro", "Yisro")),
    PerashaInfo(18, "Mishpatim", "משפטים", "Shemot", ("Mishpatim",)),
    PerashaInfo(19, "Terumah", "תרומה", "Shemot", ("Terumah", "Teruma")),
    PerashaInfo(20, "Tessave", "תצוה", "Shemot", ("Tessave", "Tetzaveh", "Tetzave")),
    PerashaInfo(21, "Ki Tisa", "כי תשא", "Shemot", ("Ki Tisa", "Ki Tissa", "Ki Sisa")),
    PerashaInfo(22, "Vayaqhel", "ויקהל", "Shemot", ("Vayaqhel", "Vayakhel")),
    PerashaInfo(23, "Pequdei", "פקודי", "Shemot", ("Pequdei", "Pekudei")),
    # Vayikra (24-33)
    PerashaInfo(24, "Vayiqra", "ויקרא", "Vayikra", ("Vayiqra", "Vayikra")),
    PerashaInfo(25, "Sav", "צו", "Vayikra", ("Sav", "Tzav")),
    PerashaInfo(26, "Shemini", "שמיני", "Vayikra", ("Shemini", "Shmini")),
    PerashaInfo(27, "Tazria", "תזריע", "Vayikra", ("Tazria",)),
    PerashaInfo(28, "Mesora", "מצורע", "Vayikra", ("Mesora", "Metzora")),
    PerashaInfo(29, "Ahare", "אחרי מות", "Vayikra", ("Ahare", "Ahare Mot", "Achrei Mot", "Acharei Mot")),
    PerashaInfo(30, "Qedoshim", "קדושים", "Vayikra", ("Qedoshim", "Kedoshim")),
    PerashaInfo(31, "Emor", "אמור", "Vayikra", ("Emor",)),
    PerashaInfo(32, "Behar", "בהר", "Vayikra", ("Behar",)),
    PerashaInfo(33, "Behuqotai", "בחוקתי", "Vayikra", ("Behuqotai", "Bechukotai", "Bechukosai")),
    # Bemidbar (34-43)
    PerashaInfo(34, "Bemidbar", "במדבר", "Bemidbar", ("Bemidbar", "Bamidbar")),
    PerashaInfo(35, "Naso", "נשא", "Bemidbar", ("Naso", "Nasso")),
    PerashaInfo(36, "Behaalotekha", "בהעלותך", "Bemidbar", ("Behaalotekha", "Beha'alotcha", "Behaalotcha")),
    PerashaInfo(37, "Shelah", "שלח", "Bemidbar", ("Shelah", "Sh'lach", "Shlach", "Shelach")),
    PerashaInfo(38, "Qorah", "קרח", "Bemidbar", ("Qorah", "Korach")),
    PerashaInfo(39, "Huqat", "חוקת", "Bemidbar", ("Huqat", "Chukat", "Chukas")),
    PerashaInfo(40, "Balaq", "בלק", "Bemidbar", ("Balaq", "Balak")),
    PerashaInfo(41, "Pinehas", "פינחס", "Bemidbar", ("Pinehas", "Pinchas", "Pinhas")),
    PerashaInfo(42, "Matot", "מטות", "Bemidbar", ("Matot", "Matos")),
    PerashaInfo(43, "Masei", "מסעי", "Bemidbar", ("Masei", "Masa'ei")),
    # Devarim (44-54)
    PerashaInfo(44, "Debarim", "דברים", "Devarim", ("Debarim", "Devarim")),
    PerashaInfo(45, "Vaethanan", "ואתחנן", "Devarim", ("Vaethanan", "Vaetchanan", "Va'etchanan")),
    PerashaInfo(46, "Eqeb", "עקב", "Devarim", ("Eqeb", "Eikev")),
    PerashaInfo(47, "Reeh", "ראה", "Devarim", ("Reeh", "Re'eh")),
    PerashaInfo(48, "Shofetim", "שופטים", "Devarim", ("Shofetim", "Shoftim")),
    PerashaInfo(49, "Ki Tesse", "כי תצא", "Devarim", ("Ki Tesse", "Ki Teitzei", "Ki Tetzei", "Ki Seitzei")),
    PerashaInfo(50, "Ki Tabo", "כי תבוא", "Devarim", ("Ki Tabo", "Ki Tavo", "Ki Savo")),
    PerashaInfo(51, "Nissabim", "נצבים", "Devarim", ("Nissabim", "Nitzavim")),
    PerashaInfo(52, "Vayelekh", "וילך", "Devarim", ("Vayelekh", "Vayeilech", "Vayelech")),
    PerashaInfo(53, "Haazinu", "האזינו", "Devarim", ("Haazinu", "Ha'azinu")),
    PerashaInfo(54, "VeZot HaBerakha", "וזאת הברכה", "Devarim", ("VeZot HaBerakha", "Vezot Haberakhah", "V'Zot HaBerachah", "Vezot HaBracha")),
)


def _norm(name: str) -> str:
    s = name.strip().lower()
    s = re.sub(r"^(parashat|perashat|parashah|perashah|parsha|persha)\s+", "", s)
    s = s.replace("'", "").replace("\u2019", "").replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


_BY_NORM: dict[str, PerashaInfo] = {}
for _p in PERASHIYOT:
    _BY_NORM[_norm(_p.pizmonim_name)] = _p
    for _alias in _p.hebcal_aliases:
        _BY_NORM[_norm(_alias)] = _p


def resolve_hebcal_title(title: str) -> list[PerashaInfo]:
    if not title:
        return []
    single = _BY_NORM.get(_norm(title))
    if single is not None:
        return [single]
    cleaned = re.sub(r"^(parashat|perashat)\s+", "", title.strip(), flags=re.IGNORECASE)
    if "-" in cleaned:
        parts = [p.strip() for p in cleaned.split("-") if p.strip()]
        if len(parts) == 2:
            p1 = _BY_NORM.get(_norm(parts[0]))
            p2 = _BY_NORM.get(_norm(parts[1]))
            if p1 is not None and p2 is not None:
                return [p1, p2]
    return []


def fetch_hebcal_shabbat(target_date: date, israel: bool = False) -> tuple[date | None, list[PerashaInfo]]:
    params = {
        "cfg": "json",
        "gy": str(target_date.year),
        "gm": str(target_date.month),
        "gd": str(target_date.day),
    }
    if israel:
        params["i"] = "on"
    url = f"{HEBCAL_SHABBAT_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    parashat_item = next(
        (it for it in data.get("items", []) if it.get("category") == "parashat"),
        None,
    )
    if not parashat_item:
        return None, []

    raw_date = parashat_item.get("date", "")
    shabbat_dt = date.fromisoformat(raw_date[:10]) if raw_date else None
    resolved = resolve_hebcal_title(parashat_item.get("title", ""))
    return shabbat_dt, resolved


def fetch_content_length(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": BROWSER_UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            val = resp.headers.get("Content-Length")
            return int(val) if val and val.isdigit() else 0
    except Exception:
        return 0


def build_feed(
    catalog_path: Path,
    output_path: Path,
    ref_date: date,
    weeks: int = 2,
    israel: bool = False,
) -> Path:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))

    # Index Torah tracks (1..7 only; excludes Full) by perasha_number
    tracks_by_perasha: dict[int, list[dict]] = {}
    for tr in catalog["tracks"]:
        if 1 <= int(tr["track_number"]) <= 7:
            tracks_by_perasha.setdefault(int(tr["parasha_number"]), []).append(tr)
    for num in tracks_by_perasha:
        tracks_by_perasha[num].sort(key=lambda t: int(t["track_number"]))

    haftarot: dict[str, dict] = catalog.get("haftarot", {})

    # Collect Shabbatot for the rolling window (e.g., previous week + upcoming week).
    # On Saturday (weekday == 5), advance by 1 day so Hebcal resolves NEXT Shabbat's
    # Perasha (while keeping today's Shabbat as the prior week in the 2-week window).
    effective_date = ref_date + timedelta(days=1) if ref_date.weekday() == 5 else ref_date

    # Walk backwards from effective_date by 7-day steps; if a holiday Shabbat has no
    # regular Perasha, look one week further back so the feed still has active episodes.
    shabbat_entries: list[tuple[date, list[PerashaInfo]]] = []
    seen_shabbat: set[date] = set()
    for offset_weeks in range(weeks + 2):
        probe = effective_date - timedelta(days=7 * offset_weeks)
        shabbat_dt, perashiyot = fetch_hebcal_shabbat(probe, israel=israel)
        if shabbat_dt and perashiyot and shabbat_dt not in seen_shabbat:
            seen_shabbat.add(shabbat_dt)
            shabbat_entries.append((shabbat_dt, perashiyot))
        if len(shabbat_entries) >= weeks:
            break

    # Sort chronologically (oldest Shabbat -> newest Shabbat)
    shabbat_entries.sort(key=lambda x: x[0])

    # Build episode records
    episodes: list[dict] = []
    for shabbat_dt, perashiyot in shabbat_entries:
        # Publish timestamp: Saturday 22:00 UTC one week prior (Shabbat - 7 days),
        # so when the Saturday 23:00 UTC Action runs, all staggered timestamps
        # (22:01..22:08 UTC) are already in the past and sort cleanly Oldest -> Newest.
        release_saturday = shabbat_dt - timedelta(days=7)
        base_dt = datetime(
            release_saturday.year,
            release_saturday.month,
            release_saturday.day,
            22,
            0,
            0,
            tzinfo=timezone.utc,
        )

        minute_offset = 1
        for p in perashiyot:
            sefer_img = f"{BASE_SITE_URL}/artwork/{p.sefer}.jpg"
            # Tracks 1..7 (Aliyot — Hazzan Abe Zami)
            for tr in tracks_by_perasha.get(p.number, []):
                tnum = int(tr["track_number"])
                aliya = tr["aliya"]
                pub_dt = base_dt + timedelta(minutes=minute_offset)
                minute_offset += 1
                episodes.append(
                    {
                        "guid": f"zami-perasha-{shabbat_dt.isoformat()}-{p.number:02d}-{tnum}",
                        "title": f"{p.pizmonim_name} — {tnum}. {aliya}",
                        "description": (
                            f"Perashat {p.pizmonim_name} ({p.hebrew_name}) — Aliyah {tnum} ({aliya}). "
                            f"Shabbat {shabbat_dt.isoformat()}. "
                            f"Torah reading by Hazzan Abe Zami via Pizmonim.org."
                        ),
                        "link": tr["recording_url"],
                        "mp3_url": tr["mp3_url"],
                        "author": "Hazzan Abe Zami",
                        "season": p.number,
                        "episode": tnum,
                        "image": sefer_img,
                        "pub_dt": pub_dt,
                    }
                )

            # Track 8 (Haftara — Hazzan Meyer Mickey Kairey / I. Cabasso for VeZot HaBerakha)
            haft = haftarot.get(str(p.number))
            if haft:
                pub_dt = base_dt + timedelta(minutes=minute_offset)
                minute_offset += 1
                episodes.append(
                    {
                        "guid": f"zami-perasha-{shabbat_dt.isoformat()}-{p.number:02d}-8-haftara",
                        "title": f"{p.pizmonim_name} — 8. Haftara ({haft['hazzan_short']})",
                        "description": (
                            f"Haftarat Perashat {p.pizmonim_name} ({p.hebrew_name}). "
                            f"Shabbat {shabbat_dt.isoformat()}. "
                            f"Recited by {haft['hazzan']} via Pizmonim.org."
                        ),
                        "link": haft["recording_url"],
                        "mp3_url": haft["mp3_url"],
                        "author": haft["hazzan"],
                        "season": p.number,
                        "episode": 8,
                        "image": sefer_img,
                        "pub_dt": pub_dt,
                    }
                )

    # Fetch exact byte sizes in parallel for clean RSS enclosures
    with ThreadPoolExecutor(max_workers=8) as ex:
        lengths = list(ex.map(fetch_content_length, [e["mp3_url"] for e in episodes]))
    for ep, length in zip(episodes, lengths):
        ep["length"] = length

    # Assemble RSS 2.0 XML
    ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
    ATOM_NS = "http://www.w3.org/2005/Atom"
    PODCAST_NS = "https://podcastindex.org/namespace/1.0"
    ET.register_namespace("itunes", ITUNES_NS)
    ET.register_namespace("atom", ATOM_NS)
    ET.register_namespace("podcast", PODCAST_NS)

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = "Abe Zami — Weekly Perasha"
    ET.SubElement(channel, "link").text = "https://www.pizmonim.org/hazzan.php?hazzan=AZami"
    ET.SubElement(channel, "description").text = (
        "Weekly Diaspora Perasha audio (7 Aliyot by Hazzan Abe Zami + Haftara by "
        "Hazzan Meyer Mickey Kairey) from Pizmonim.org. Automatically updated every Saturday "
        "with a rolling 2-week window."
    )
    ET.SubElement(channel, "language").text = "he"
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        {"href": FEED_URL, "rel": "self", "type": "application/rss+xml"},
    )
    ET.SubElement(channel, f"{{{ITUNES_NS}}}author").text = "Hazzan Abe Zami"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}explicit").text = "false"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}type").text = "episodic"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}block").text = "yes"
    ET.SubElement(channel, f"{{{PODCAST_NS}}}locked").text = "yes"
    ET.SubElement(
        channel,
        f"{{{ITUNES_NS}}}category",
        {"text": "Religion & Spirituality"},
    )
    ET.SubElement(
        channel,
        f"{{{ITUNES_NS}}}image",
        {"href": f"{BASE_SITE_URL}/artwork/cover.jpg"},
    )

    image_el = ET.SubElement(channel, "image")
    ET.SubElement(image_el, "url").text = f"{BASE_SITE_URL}/artwork/cover.jpg"
    ET.SubElement(image_el, "title").text = "Abe Zami — Weekly Perasha"
    ET.SubElement(image_el, "link").text = "https://www.pizmonim.org/hazzan.php?hazzan=AZami"

    if episodes:
        latest_pub = max(e["pub_dt"] for e in episodes)
        ET.SubElement(channel, "lastBuildDate").text = format_datetime(latest_pub)

    # Emit newest-first in XML (standard RSS convention; Pocket Casts sorts by pubDate)
    for ep in reversed(episodes):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = ep["title"]
        ET.SubElement(item, "description").text = ep["description"]
        ET.SubElement(item, "link").text = ep["link"]
        guid = ET.SubElement(item, "guid", {"isPermaLink": "false"})
        guid.text = ep["guid"]
        ET.SubElement(item, "pubDate").text = format_datetime(ep["pub_dt"])
        ET.SubElement(
            item,
            "enclosure",
            {
                "url": ep["mp3_url"],
                "length": str(ep["length"]),
                "type": "audio/mpeg",
            },
        )
        ET.SubElement(item, f"{{{ITUNES_NS}}}author").text = ep["author"]
        ET.SubElement(item, f"{{{ITUNES_NS}}}season").text = str(ep["season"])
        ET.SubElement(item, f"{{{ITUNES_NS}}}episode").text = str(ep["episode"])
        ET.SubElement(item, f"{{{ITUNES_NS}}}episodeType").text = "full"
        ET.SubElement(item, f"{{{ITUNES_NS}}}explicit").text = "false"
        ET.SubElement(item, f"{{{ITUNES_NS}}}image", {"href": ep["image"]})

    ET.indent(rss, space="  ")
    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        rss, encoding="utf-8"
    ) + b"\n"
    output_path.write_bytes(xml_bytes)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Abe Zami Weekly Perasha RSS feed.")
    default_dir = Path(__file__).resolve().parent
    parser.add_argument("--catalog", type=Path, default=default_dir / "catalog.json")
    parser.add_argument("--output", type=Path, default=default_dir / "feed.xml")
    parser.add_argument("--weeks", type=int, default=2, help="Rolling number of weeks to include")
    parser.add_argument("--date", type=str, default=None, help="Override reference date (YYYY-MM-DD)")
    parser.add_argument("--israel", action="store_true", help="Use Israel schedule instead of Diaspora")
    args = parser.parse_args()

    ref_date = date.fromisoformat(args.date) if args.date else datetime.now(timezone.utc).date()
    out = build_feed(
        catalog_path=args.catalog,
        output_path=args.output,
        ref_date=ref_date,
        weeks=args.weeks,
        israel=args.israel,
    )
    print(f"Generated {out} for reference date {ref_date} (weeks={args.weeks}, israel={args.israel})")


if __name__ == "__main__":
    main()
