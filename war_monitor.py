
import os
import re
import json
import html
import time
import hashlib
import logging
from datetime import datetime, timezone, timedelta

import requests
import feedparser

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")

STATE_FILE = "war_seen.json"
MAX_HISTORY = 5000
MAX_POSTS = 5
TIMEOUT = 20

IRAN_TZ = timezone(timedelta(hours=3, minutes=30))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "DailyNewsWarMonitor/1.0"
})

# منابع خبری
FEEDS = {
    "BBC فارسی": "https://feeds.bbci.co.uk/persian/rss.xml",
    "DW فارسی": "https://rss.dw.com/rdf/rss-fa-all",
    "الجزیره": "https://www.aljazeera.com/xml/rss/all.xml",
    "The Guardian": "https://www.theguardian.com/world/iran/rss",
    "Reuters": "https://feeds.reuters.com/Reuters/worldNews",
}

IRAN_KEYWORDS = [
    "iran", "iranian", "tehran",
    "ایران", "تهران", "جمهوری اسلامی",
    "iran-us", "iran us", "iranian forces",
    "ایران و آمریکا", "ایران و امریکا",
]

WAR_KEYWORDS = [
    "war", "attack", "strike", "missile",
    "military", "drone", "conflict",
    "pentagon", "sanction", "nuclear",
    "negotiation", "ceasefire", "hormuz",
    "جنگ", "حمله", "موشک", "پهپاد",
    "نظامی", "درگیری", "تحریم",
    "مذاکره", "آتش‌بس", "تنگه هرمز",
    "اسرائیل", "آمریکا", "امریکا",
]


def clean_text(value):
    value = html.unescape(str(value or ""))
    value = re.sub(
        r"<(script|style).*?</\1>",
        " ", value,
        flags=re.I | re.S
    )
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def make_hash(value):
    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        return {
            "urls": data.get("urls", []),
            "titles": data.get("titles", [])
        }

    except (OSError, ValueError):
        return {"urls": [], "titles": []}


def save_state(state):
    state["urls"] = state["urls"][-MAX_HISTORY:]
    state["titles"] = state["titles"][-MAX_HISTORY:]

    temp = STATE_FILE + ".tmp"

    with open(temp, "w", encoding="utf-8") as f:
        json.dump(
            state,
            f,
            ensure_ascii=False,
            indent=2
        )

    os.replace(temp, STATE_FILE)


def translate(text):
    text = clean_text(text)

    if not text:
        return ""

    if re.search(r"[\u0600-\u06FF]", text):
        return text

    result = []

    for start in range(0, min(len(text), 6000), 1500):
        chunk = text[start:start + 1500]

        try:
            response = SESSION.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": "auto",
                    "tl": "fa",
                    "dt": "t",
                    "q": chunk
                },
                timeout=TIMEOUT
            )

            response.raise_for_status()
            data = response.json()

            result.append(
                "".join(
                    part[0]
                    for part in data[0]
                    if part and part[0]
                )
            )

        except Exception as error:
            logging.warning("Translation error: %s", error)
            result.append(chunk)

    return " ".join(result).strip()


def is_relevant(title, summary):
    content = (title + " " + summary).lower()

    has_iran = any(
        word in content for word in IRAN_KEYWORDS
    )

    has_war = any(
        word in content for word in WAR_KEYWORDS
    )

    return has_iran and has_war


def fetch_news(state):
    articles = []
    now = datetime.now(timezone.utc)

    for source, feed_url in FEEDS.items():
        try:
            response = SESSION.get(
                feed_url,
                timeout=TIMEOUT
            )

            response.raise_for_status()

            feed = feedparser.parse(response.content)

            logging.info(
                "%s: %s entries",
                source,
                len(feed.entries)
            )

            for entry in feed.entries[:40]:

                title = clean_text(
                    entry.get("title")
                )

                summary = clean_text(
                    entry.get("summary")
                    or entry.get("description")
                )

                for item in entry.get("content", []):
                    if len(clean_text(item.get("value"))) > len(summary):
                        summary = clean_text(item.get("value"))

                url = entry.get("link", "").strip()

                if not title or not url:
                    continue

                if not is_relevant(title, summary):
                    continue

                published = entry.get("published_parsed")

                if published:
                    published = datetime(
                        *published[:6],
                        tzinfo=timezone.utc
                    )

                    if now - published > timedelta(hours=48):
                        continue

                url_hash = make_hash(url)
                title_hash = make_hash(title.lower())

                if (
                    url_hash in state["urls"]
                    or title_hash in state["titles"]
                ):
                    continue

                if not summary:
                    continue

                articles.append({
                    "source": source,
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "published": published
                })

        except Exception as error:
            logging.error(
                "Feed error %s: %s",
                source,
                error
            )

    articles.sort(
        key=lambda x: x["published"] or datetime.min.replace(
            tzinfo=timezone.utc
        ),
        reverse=True
    )

    return articles


def build_message(article):
    title = translate(article["title"])
    summary = translate(article["summary"])

    if not summary:
        return None

    title = html.escape(title)
    summary = html.escape(summary[:2400])

    source = html.escape(article["source"])
    url = html.escape(article["url"], quote=True)

    date_text = ""

    if article["published"]:
        date_text = article["published"].astimezone(
            IRAN_TZ
        ).strftime("%Y/%m/%d - %H:%M")

    date_line = ""

    if date_text:
        date_line = f"🕒 زمان انتشار: {date_text}\n"

    return (
        "🚨 <b>آخرین اخبار ایران و آمریکا</b>\n\n"
        f"📰 <b>{title}</b>\n\n"
        f"{summary}\n\n"
        f"{date_line}"
        f"🌐 منبع: {source}\n"
        f"🔗 <a href=\"{url}\">مشاهده خبر اصلی</a>\n\n"
        "<i>آلبرت و انیشتین | رصد اخبار</i>"
    )


def send_message(message):
    response = SESSION.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={
            "chat_id": CHANNEL_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        },
        timeout=TIMEOUT
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            result.get("description", "Telegram error")
        )


def main():
    if not BOT_TOKEN or not CHANNEL_ID:
        raise RuntimeError(
            "Telegram secrets are missing!"
        )

    logging.info("Starting Iran-US monitor")

    state = load_state()
    articles = fetch_news(state)

    logging.info(
        "New relevant articles: %s",
        len(articles)
    )

    sent = 0

    for article in articles[:MAX_POSTS]:
        try:
            message = build_message(article)

            if not message:
                continue

            if len(message) > 3900:
                message = message[:3850] + "\n..."

            send_message(message)

            state["urls"].append(
                make_hash(article["url"])
            )

            state["titles"].append(
                make_hash(article["title"].lower())
            )

            save_state(state)

            sent += 1

            logging.info(
                "Published: %s",
                article["title"]
            )

            time.sleep(1)

        except Exception:
            logging.exception(
                "Failed to publish article"
            )

    logging.info(
        "Monitor finished. Sent: %s",
        sent
    )


if __name__ == "__main__":
    main()
