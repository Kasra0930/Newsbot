
import os
import re
import json
import time
import html
import logging
import requests
import feedparser
import jdatetime

from datetime import datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from rapidfuzz import fuzz
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode


# ==================================================
# CONFIG
# ==================================================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DESTINATION_CHANNEL = os.getenv("DESTINATION_CHANNEL")

FARS_KHABARI_CHANNEL = "FarsKhabari"

TEHRAN = ZoneInfo("Asia/Tehran")

CHECK_INTERVAL = 600
DAILY_REPORT_HOUR = 22

STATE_FILE = "state.json"

MAX_HISTORY = 1000
SIMILARITY_THRESHOLD = 88
PUBLISHED_THRESHOLD = 93

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120 Safari/537.36"
    )
}


# ==================================================
# RSS SOURCES
# ==================================================

RSS_SOURCES = {
    "BBC فارسی":
        "https://feeds.bbci.co.uk/persian/rss.xml",

    "دویچه‌وله فارسی":
        "https://rss.dw.com/rdf/rss-fa-all",

    "الجزیره":
        "https://www.aljazeera.com/xml/rss/all.xml",

    "گاردین":
        "https://www.theguardian.com/world/iran/rss",

    "فرانس ۲۴":
        "https://www.france24.com/en/rss",

    "NPR":
        "https://feeds.npr.org/1004/rss.xml",

    "Google News فارسی":
        "https://news.google.com/rss/search?"
        "q=ایران+آمریکا+جنگ+OR+حمله+OR+موشک+OR+مذاکره"
        "&hl=fa&gl=IR&ceid=IR:fa",

    "Google News انگلیسی":
        "https://news.google.com/rss/search?"
        "q=Iran+US+war+OR+attack+OR+strike+OR+military"
        "&hl=en-US&gl=US&ceid=US:en"
}


# ==================================================
# RELEVANCE FILTER
# ==================================================

IRAN_WORDS = [
    "ایران",
    "ایرانی",
    "تهران",
    "iran",
    "iranian",
    "tehran"
]

EVENT_WORDS = [
    "جنگ",
    "حمله",
    "موشک",
    "پهپاد",
    "انفجار",
    "درگیری",
    "آمریکا",
    "اسرائیل",
    "نظامی",
    "ارتش",
    "تحریم",
    "مذاکره",
    "آتش‌بس",
    "حمله هوایی",
    "پایگاه",
    "نیروی دریایی",
    "war",
    "attack",
    "strike",
    "missile",
    "drone",
    "military",
    "israel",
    "united states",
    "ceasefire",
    "nuclear",
    "sanction",
    "bombing",
    "airstrike"
]

PERSIAN_PATTERN = re.compile(r"[\u0600-\u06FF]")


# ==================================================
# LOGGING
# ==================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)


# ==================================================
# STATE MANAGEMENT
# ==================================================

def load_state():

    if not os.path.exists(STATE_FILE):
        return {
            "published": [],
            "daily_report_date": None,
            "daily_report_message_id": None
        }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)

        state.setdefault("published", [])
        state.setdefault("daily_report_date", None)
        state.setdefault("daily_report_message_id", None)

        return state

    except Exception:
        logging.exception("State loading failed")

        return {
            "published": [],
            "daily_report_date": None,
            "daily_report_message_id": None
        }


def save_state(state):

    temporary_file = STATE_FILE + ".tmp"

    with open(temporary_file, "w", encoding="utf-8") as file:
        json.dump(
            state,
            file,
            ensure_ascii=False,
            indent=2
        )

    os.replace(temporary_file, STATE_FILE)


# ==================================================
# TEXT TOOLS
# ==================================================

def clean_text(text):

    text = BeautifulSoup(
        text or "",
        "html.parser"
    ).get_text(" ")

    text = html.unescape(text)

    text = re.sub(r"\s+", " ", text)

    return text.strip()


def normalize_url(url):

    try:

        parsed = urlparse(url)

        ignored_parameters = {
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_term",
            "utm_content",
            "fbclid",
            "gclid"
        }

        query = [
            (key, value)
            for key, value in parse_qsl(parsed.query)
            if key.lower() not in ignored_parameters
        ]

        return urlunparse((
            parsed.scheme,
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            "",
            urlencode(query),
            ""
        ))

    except Exception:
        return url


def is_relevant(text):

    text = text.lower()

    has_iran = any(
        word in text
        for word in IRAN_WORDS
    )

    has_event = any(
        word in text
        for word in EVENT_WORDS
    )

    return has_iran and has_event


# ==================================================
# TRANSLATION
# ==================================================

def translate_to_persian(text):

    if not text:
        return ""

    if PERSIAN_PATTERN.search(text):
        return text

    try:

        response = requests.get(
            "https://translate.googleapis.com/translate_a/single",

            params={
                "client": "gtx",
                "sl": "auto",
                "tl": "fa",
                "dt": "t",
                "q": text[:4500]
            },

            headers=HEADERS,
            timeout=15
        )

        response.raise_for_status()

        data = response.json()

        translated = "".join(
            part[0]
            for part in data[0]
            if part and part[0]
        )

        return translated.strip() or text

    except Exception:

        logging.warning("Translation failed")

        return text


# ==================================================
# RSS READER
# ==================================================

def read_rss():

    articles = []

    for source_name, feed_url in RSS_SOURCES.items():

        try:

            response = requests.get(
                feed_url,
                headers=HEADERS,
                timeout=20
            )

            response.raise_for_status()

            feed = feedparser.parse(response.content)

            for entry in feed.entries[:30]:

                title = clean_text(
                    entry.get("title", "")
                )

                summary = clean_text(
                    entry.get("summary", "")
                    or entry.get("description", "")
                )

                link = entry.get("link", "")

                if not title or not link:
                    continue

                combined = title + " " + summary

                if not is_relevant(combined):
                    continue

                articles.append({
                    "title": title,
                    "summary": summary,
                    "url": normalize_url(link),
                    "source": source_name
                })

            logging.info(
                "%s: %s entries",
                source_name,
                len(feed.entries)
            )

        except Exception:

            logging.exception(
                "RSS error: %s",
                source_name
            )

    return articles


# ==================================================
# FARSKHABARI READER
# ==================================================

def read_fars_khabari():

    articles = []

    url = f"https://t.me/s/{FARS_KHABARI_CHANNEL}"

    try:

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=20
        )

        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        messages = soup.select(
            ".tgme_widget_message"
        )

        for message in messages:

            # Skip forwarded posts
            forwarded = message.select_one(
                ".tgme_widget_message_forwarded_from"
            )

            if forwarded:
                continue

            text_element = message.select_one(
                ".tgme_widget_message_text"
            )

            if not text_element:
                continue

            title = clean_text(
                text_element.get_text(" ", strip=True)
            )

            if len(title) < 30:
                continue

            if not is_relevant(title):
                continue

            post_id = message.get("data-post", "")

            if not post_id:
                continue

            articles.append({
                "title": title[:250],
                "summary": title,
                "url": f"https://t.me/{post_id}",
                "source": "فارس‌خبری"
            })

        logging.info(
            "FarsKhabari: %s entries",
            len(articles)
        )

    except Exception:

        logging.exception(
            "FarsKhabari reading failed"
        )

    return articles


# ==================================================
# DUPLICATE DETECTOR
# ==================================================

def similar_titles(title1, title2):

    return fuzz.token_set_ratio(
        title1.lower(),
        title2.lower()
    )


def group_articles(articles):

    groups = []

    for article in articles:

        found_group = None

        for group in groups:

            score = similar_titles(
                article["title"],
                group[0]["title"]
            )

            if score >= SIMILARITY_THRESHOLD:

                found_group = group
                break

        if found_group is None:

            groups.append([article])

        else:

            # Avoid duplicate URLs inside a group
            existing_urls = {
                item["url"]
                for item in found_group
            }

            if article["url"] not in existing_urls:
                found_group.append(article)

    return groups


def already_published(title, url, state):

    normalized_url = normalize_url(url)

    for old in state.get("published", []):

        old_url = normalize_url(
            old.get("url", "")
        )

        if normalized_url and normalized_url == old_url:
            return True

        old_title = old.get("title", "")

        if not old_title:
            continue

        score = similar_titles(
            title,
            old_title
        )

        if score >= PUBLISHED_THRESHOLD:
            return True

    return False


# ==================================================
# TELEGRAM API
# ==================================================

def telegram_request(method, payload):

    if not BOT_TOKEN:
        logging.error("BOT_TOKEN is missing")
        return None

    url = (
        f"https://api.telegram.org/"
        f"bot{BOT_TOKEN}/{method}"
    )

    try:

        response = requests.post(
            url,
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            logging.error(
                "Telegram API error: %s",
                result
            )
            return None

        return result.get("result")

    except Exception:

        logging.exception(
            "Telegram request failed: %s",
            method
        )

        return None


def send_telegram(text):

    if not DESTINATION_CHANNEL:
        logging.error("Destination channel missing")
        return None

    result = telegram_request(
        "sendMessage",
        {
            "chat_id": DESTINATION_CHANNEL,
            "text": text,
            "disable_web_page_preview": True
        }
    )

    if result:
        return result.get("message_id")

    return None


def pin_telegram_message(message_id):

    result = telegram_request(
        "pinChatMessage",
        {
            "chat_id": DESTINATION_CHANNEL,
            "message_id": message_id,
            "disable_notification": True
        }
    )

    return result is not None


def unpin_telegram_message(message_id):

    if not message_id:
        return False

    result = telegram_request(
        "unpinChatMessage",
        {
            "chat_id": DESTINATION_CHANNEL,
            "message_id": message_id
        }
    )

    return result is not None


# ==================================================
# NEWS POST CREATOR
# ==================================================

def create_news_post(group):

    main_article = group[0]

    title = translate_to_persian(
        main_article["title"]
    )

    summary = translate_to_persian(
        main_article["summary"]
    )

    if not summary:
        summary = title

    if len(summary) > 2500:

        summary = (
            summary[:2500].rsplit(" ", 1)[0]
            + "..."
        )

    lines = [
        f"📰 {title}",
        "",
        summary,
        "",
        "منابع:"
    ]

    unique_sources = {}

    for article in group:

        unique_sources[
            article["source"]
        ] = article["url"]

    for source_name, source_url in unique_sources.items():

        lines.append(
            f"• {source_name}: {source_url}"
        )

    lines.extend([
        "",
        "— Iran News Monitor"
    ])

    return "\n".join(lines)


# ==================================================
# MAIN NEWS MONITOR
# ==================================================

def run_monitor():

    state = load_state()

    logging.info("Checking news sources...")

    articles = read_rss()

    articles.extend(
        read_fars_khabari()
    )

    logging.info(
        "Collected %s articles",
        len(articles)
    )

    groups = group_articles(articles)

    for group in groups:

        title = group[0]["title"]
        url = group[0]["url"]

        if already_published(
            title,
            url,
            state
        ):
            continue

        post = create_news_post(group)

        message_id = send_telegram(post)

        if not message_id:
            continue

        # Store all source links and original content
        sources = []

        for article in group:

            sources.append({
                "name": article["source"],
                "url": article["url"]
            })

        state["published"].append({
            "title": title,
            "body": group[0]["summary"],
            "url": url,
            "sources": sources,
            "time": int(time.time())
        })

        state["published"] = (
            state["published"][-MAX_HISTORY:]
        )

        save_state(state)

        logging.info(
            "Published: %s",
            title[:100]
        )

        time.sleep(2)

    logging.info("News check finished.")


# ==================================================
# DAILY REPORT DATA
# ==================================================

def get_today_news(state):

    now = datetime.now(TEHRAN)

    today = now.date()

    result = []

    for article in state.get("published", []):

        timestamp = article.get("time")

        if not timestamp:
            continue

        article_date = datetime.fromtimestamp(
            timestamp,
            TEHRAN
        ).date()

        if article_date == today:
            result.append(article)

    return result


# ==================================================
# DAILY REPORT CREATOR
# ==================================================

def create_daily_report(articles):

    if not articles:
        return None

    # Sort from oldest to newest
    articles = sorted(
        articles,
        key=lambda item: item.get("time", 0)
    )

    now = datetime.now(TEHRAN)

    jalali_date = jdatetime.date.fromgregorian(
        date=now.date()
    )

    jalali_text = jalali_date.strftime("%Y/%m/%d")

    gregorian_text = now.strftime("%Y-%m-%d")

    lines = [
        "📊 مرور تحولات امروز",
        f"📅 تاریخ شمسی: {jalali_text}",
        f"🌐 تاریخ میلادی: {gregorian_text}",
        "",
        "━━━━━━━━━━━━━━━━",
        "",
        "مهم‌ترین اخبار امروز:",
        ""
    ]

    # Limit report to 15 news items
    selected_articles = articles[-15:]

    for index, article in enumerate(
        selected_articles,
        start=1
    ):

        title = translate_to_persian(
            article.get("title", "")
        )

        body = translate_to_persian(
            article.get("body", "")
        )

        timestamp = article.get("time", 0)

        time_text = datetime.fromtimestamp(
            timestamp,
            TEHRAN
        ).strftime("%H:%M")

        lines.append(
            f"{index}. {title}"
        )

        lines.append(
            f"🕒 ساعت {time_text}"
        )

        if body and body != article.get("title", ""):

            short_body = body[:350]

            if len(body) > 350:
                short_body += "..."

            lines.append(short_body)

        sources = article.get("sources", [])

        if sources:

            source_names = []

            for source in sources[:3]:

                name = source.get(
                    "name",
                    "منبع"
                )

                url = source.get("url", "")

                if url:
                    source_names.append(
                        f"{name}: {url}"
                    )

            if source_names:

                lines.append(
                    "منابع: " + " | ".join(source_names)
                )

        elif article.get("url"):

            lines.append(
                "منبع: " + article["url"]
            )

        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━")
        lines.append("")

    lines.append(
        "— Iran News Monitor"
    )

    report = "\n".join(lines)

    # Telegram message limit
    if len(report) > 4000:

        report = report[:3950]

        report += "\n\nادامه گزارش در آرشیو اخبار موجود است."

    return report


# ==================================================
# DAILY REPORT SCHEDULER
# ==================================================

def check_daily_report():

    state = load_state()

    now = datetime.now(TEHRAN)

    # Wait until 22:00
    if now.hour < DAILY_REPORT_HOUR:
        return

    today_key = now.strftime("%Y-%m-%d")

    # Prevent duplicate daily reports
    if state.get("daily_report_date") == today_key:
        return

    articles = get_today_news(state)

    if not articles:

        logging.info(
            "No published news for daily report."
        )

        return

    report = create_daily_report(articles)

    if not report:
        return

    message_id = send_telegram(report)

    if not message_id:
        return

    old_message_id = state.get(
        "daily_report_message_id"
    )

    pinned = pin_telegram_message(
        message_id
    )

    if pinned:

        if old_message_id:

            unpin_telegram_message(
                old_message_id
            )

        state["daily_report_message_id"] = message_id

    else:

        logging.error(
            "Daily report sent but pin failed."
        )

    state["daily_report_date"] = today_key

    save_state(state)

    logging.info(
        "Daily report published for %s",
        today_key
    )


# ==================================================
# MAIN LOOP
# ==================================================

def main():

    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN is missing from .env"
        )

    if not DESTINATION_CHANNEL:
        raise SystemExit(
            "DESTINATION_CHANNEL is missing from .env"
        )

    logging.info(
        "Iran News Monitor started."
    )

    last_news_check = 0

    while True:

        try:

            current_time = time.time()

            if (
                current_time - last_news_check
                >= CHECK_INTERVAL
            ):

                run_monitor()

                last_news_check = time.time()

            check_daily_report()

        except Exception:

            logging.exception(
                "Main loop error"
            )

        time.sleep(30)


# ==================================================
# START
# ==================================================

if __name__ == "__main__":
    main()
