import os
import re
import json
import time
import logging
import html
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

import requests
import feedparser
import jdatetime

from bs4 import BeautifulSoup
from rapidfuzz import fuzz


# =========================================================
# CONFIGURATION
# =========================================================

BOT_TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_BOT_TOKEN")
)

DESTINATION_CHANNEL = (
    os.environ.get("CHANNEL_ID")
    or os.environ.get("DESTINATION_CHANNEL")
)

if not BOT_TOKEN:
    raise RuntimeError(
        "Missing Telegram bot token. Configure BOT_TOKEN or TELEGRAM_BOT_TOKEN."
    )

if not DESTINATION_CHANNEL:
    raise RuntimeError(
        "Missing destination channel. Configure CHANNEL_ID or DESTINATION_CHANNEL."
    )

TELEGRAM_NEWS_CHANNELS = [
    {"username": "khabari_18", "name": "خبری ۱۸"},
    {"username": "EthadNews", "name": "اتحاد نیوز"},
    {"username": "FarsKhabari", "name": "فارس خبری"},
]

TEHRAN = ZoneInfo("Asia/Tehran")

STATE_FILE = "state.json"

CHECK_INTERVAL = 10 * 60

MAX_HISTORY = 500
MAX_MESSAGE_LENGTH = 3900
MAX_NEWS_PER_RUN = 3
MAX_NEWS_AGE_HOURS = 2

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    )
})


# =========================================================
# LOGGING
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("IranNewsMonitor")


# =========================================================
# RSS SOURCES
# =========================================================

RSS_SOURCES = [
    {
        "name": "BBC فارسی",
        "url": "https://feeds.bbci.co.uk/persian/rss.xml"
    },
    {
        "name": "دویچه وله فارسی",
        "url": "https://rss.dw.com/rdf/rss-fa-all"
    },
    {
        "name": "الجزیره",
        "url": "https://www.aljazeera.com/xml/rss/all.xml"
    },
    {
        "name": "گاردین",
        "url": "https://www.theguardian.com/world/iran/rss"
    },
    {
        "name": "فرانس ۲۴",
        "url": "https://www.france24.com/en/rss"
    },
    {
        "name": "NPR",
        "url": "https://feeds.npr.org/1004/rss.xml"
    },
    {
        "name": "Google News ایران",
        "url": (
            "https://news.google.com/rss/search?"
            "q=Iran+OR+Tehran&hl=en-US&gl=US&ceid=US:en"
        )
    },
    {
        "name": "Google News اسرائیل",
        "url": (
            "https://news.google.com/rss/search?"
            "q=Israel+OR+Middle+East&hl=en-US&gl=US&ceid=US:en"
        )
    },
    {
        "name": "Google News فارسی",
        "url": (
            "https://news.google.com/rss/search?"
            "q=ایران+OR+اسرائیل+OR+آمریکا&"
            "hl=fa&gl=IR&ceid=IR:fa"
        )
    }
]


# =========================================================
# KEYWORDS
# =========================================================

REGION_KEYWORDS = [
    "iran", "iranian", "tehran",
    "israel", "israeli",
    "united states", "united states of america",
    "usa", "american", "washington",
    "middle east", "persian gulf",
    "gaza", "palestine", "palestinian",
    "lebanon", "hezbollah",
    "syria", "iraq", "yemen",
    "ایران", "ایرانی", "تهران",
    "اسرائیل", "اسرائیلی",
    "آمریکا", "ایالات متحده",
    "خاورمیانه", "خلیج فارس",
    "غزه", "فلسطین", "لبنان",
    "حزب الله", "سوریه", "عراق", "یمن"
]

SCHOOL_KEYWORDS = [
    "مدرسه", "مدارس", "تعطیلی", "غیرحضوری", "غیر حضوری",
    "آموزش و پرورش", "آموزش‌وپرورش", "دانش آموز", "دانش‌آموز",
    "امتحانات", "کلاس درس", "مهدکودک", "مهد کودک", "دانشگاه",
    "school", "schools", "education ministry", "class suspended"
]


# =========================================================
# STATE MANAGEMENT
# =========================================================

def load_state():
    if not os.path.exists(STATE_FILE):
        return {
            "published": [],
            "daily_report_date": None,
            "daily_report_message_id": None
        }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        data.setdefault("published", [])
        data.setdefault("daily_report_date", None)
        data.setdefault("daily_report_message_id", None)

        return data

    except Exception as error:
        log.error("State loading error: %s", error)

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


# =========================================================
# TEXT UTILITIES
# =========================================================

def clean_text(value):
    if not value:
        return ""

    soup = BeautifulSoup(str(value), "html.parser")
    text = soup.get_text(" ", strip=True)

    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def clean_message_text(element):
    """Keep inline emoji/text together and preserve only real paragraph breaks."""
    from bs4 import NavigableString

    for br in element.find_all("br"):
        br.replace_with(NavigableString("\n"))

    text = element.get_text("", strip=True)
    text = html.unescape(text).replace("\r", "")
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Remove common Telegram channel signature / engagement footer lines.
    cleaned_lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append("")
            continue
        if re.fullmatch(r"[@|💬✍️🚩📣🔔\s\w.]+", stripped) and (
            "@" in stripped or stripped in {"|", "💬", "✍️", "🚩", "💬 | ✍️ 🚩"}
        ):
            continue
        if re.search(r"@[\w\d_]{3,}", stripped):
            stripped = re.sub(r"@[\w\d_]{3,}", "", stripped).strip(" |•—-")
            if not stripped:
                continue
        if stripped in {"|", "✍️", "🚩", "💬"}:
            continue
        cleaned_lines.append(stripped)

    text = "\n".join(cleaned_lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def contains_persian(text):
    return bool(re.search(r"[\u0600-\u06FF]", text))


BLOCKED_PROMO_TERMS = [
    "پروکسی", "proxy", "پراکسی", "فیلترشکن",
    "vpn", "وی‌پی‌ان", "وی پی ان", "کانفیگ", "config",
    "v2ray", "vmess", "vless", "خرید اشتراک",
    "فروش اشتراک", "سرور اختصاصی"
]


def is_blocked_promotion(text):
    lowered = text.lower()
    return any(term in lowered for term in BLOCKED_PROMO_TERMS)


def is_relevant(text):
    text = text.lower()
    if is_blocked_promotion(text):
        return False
    return any(
        keyword.lower() in text
        for keyword in REGION_KEYWORDS + SCHOOL_KEYWORDS
    )


def current_time():
    return datetime.now(TEHRAN)


def format_time(value=None):
    if value is None:
        value = current_time()

    return value.strftime("%Y/%m/%d - %H:%M")


def format_dates():
    now = current_time()

    jalali = jdatetime.datetime.fromgregorian(
        datetime=now.replace(tzinfo=None)
    )

    gregorian_date = now.strftime("%Y/%m/%d")

    jalali_date = (
        f"{jalali.year}/{jalali.month:02d}/{jalali.day:02d}"
    )

    return jalali_date, gregorian_date


# =========================================================
# TRANSLATION
# =========================================================

def translate_to_persian(text):
    text = clean_text(text)

    if not text:
        return ""

    if contains_persian(text):
        return text

    try:
        response = SESSION.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": "auto",
                "tl": "fa",
                "dt": "t",
                "q": text[:4500]
            },
            timeout=20
        )

        response.raise_for_status()

        data = response.json()

        translated = "".join(
            part[0]
            for part in data[0]
            if part and part[0]
        )

        return clean_text(translated) or text

    except Exception as error:
        log.warning("Translation error: %s", error)
        return text


# =========================================================
# RSS READER
# =========================================================

def read_rss_sources():
    articles = []

    for source in RSS_SOURCES:
        try:
            log.info("Reading RSS: %s", source["name"])

            response = SESSION.get(
                source["url"],
                timeout=25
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

                link = entry.get("link", "").strip()

                if not title or not link:
                    continue

                combined_text = title + " " + summary

                if not is_relevant(combined_text):
                    continue

                published_at = None
                parsed_date = entry.get("published_parsed") or entry.get("updated_parsed")
                if parsed_date:
                    try:
                        published_at = datetime.fromtimestamp(
                            time.mktime(parsed_date),
                            TEHRAN
                        )
                    except (OverflowError, OSError, TypeError, ValueError):
                        published_at = None

                if published_at is None:
                    continue

                if current_time() - published_at > timedelta(hours=MAX_NEWS_AGE_HOURS):
                    continue

                articles.append({
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source": source["name"],
                    "timestamp": published_at.isoformat(),
                    "origin": "rss"
                })

        except Exception as error:
            log.warning(
                "RSS error (%s): %s",
                source["name"],
                error
            )

    return articles


# =========================================================
# TELEGRAM CHANNEL READERS
# =========================================================
def read_telegram_channels():
    articles = []
    cutoff = current_time() - timedelta(hours=MAX_NEWS_AGE_HOURS)

    for channel in TELEGRAM_NEWS_CHANNELS:
        username = channel["username"]
        source_name = channel["name"]
        url = f"https://t.me/s/{username}"

        try:
            log.info("Reading Telegram channel: @%s", username)
            response = SESSION.get(url, timeout=25)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "html.parser")
            messages = soup.select(".tgme_widget_message")

            for message in messages:
                # Forwarded posts are skipped to reduce reposts.
                if message.select_one(".tgme_widget_message_forwarded_from"):
                    continue

                text_element = message.select_one(".tgme_widget_message_text")
                date_element = message.select_one(".tgme_widget_message_date")
                if not text_element or not date_element:
                    continue

                text = clean_message_text(text_element)
                if len(text) < 40:
                    continue

                date_value = date_element.select_one("time")
                date_value = date_value.get("datetime") if date_value else None
                if not date_value:
                    continue

                try:
                    published_at = datetime.fromisoformat(
                        date_value.replace("Z", "+00:00")
                    ).astimezone(TEHRAN)
                except (TypeError, ValueError):
                    continue

                # Ignore old posts on first run and after downtime.
                if published_at < cutoff:
                    continue

                if not is_relevant(text):
                    continue

                link = date_element.get("href", "")
                if not link:
                    continue

                lines = [line.strip() for line in text.splitlines() if line.strip()]
                title = lines[0][:250] if lines else text[:250]
                summary = "\n".join(lines[1:]).strip() or text
                articles.append({
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source": source_name,
                    "timestamp": published_at.isoformat(),
                    "origin": username
                })

        except Exception as error:
            log.warning(
                "Telegram channel reader error (@%s): %s",
                username,
                error
            )

    return articles


# =========================================================
# DUPLICATE DETECTION
# =========================================================

def normalize_title(title):
    title = title.lower()

    title = re.sub(
        r"[^\w\s\u0600-\u06FF]",
        " ",
        title
    )

    title = re.sub(r"\s+", " ", title)

    return title.strip()


def are_duplicates(article_a, article_b):
    title_a = normalize_title(article_a["title"])
    title_b = normalize_title(article_b["title"])

    if not title_a or not title_b:
        return False

    score = fuzz.token_set_ratio(
        title_a,
        title_b
    )

    return score >= 88


def group_articles(articles):
    groups = []

    for article in articles:

        matched_group = None

        for group in groups:

            if any(
                are_duplicates(article, existing)
                for existing in group
            ):
                matched_group = group
                break

        if matched_group is not None:
            matched_group.append(article)
        else:
            groups.append([article])

    return groups


def already_published(article, history):
    now = current_time()

    for old in history:

        if article["url"] == old.get("url"):
            return True

        old_time = old.get("published_at")

        if not old_time:
            continue

        try:
            old_datetime = datetime.fromisoformat(
                old_time
            )

            if old_datetime.tzinfo is None:
                old_datetime = old_datetime.replace(
                    tzinfo=TEHRAN
                )

            if now - old_datetime > timedelta(hours=36):
                continue

        except Exception:
            continue

        old_title = normalize_title(
            old.get("title", "")
        )

        new_title = normalize_title(
            article["title"]
        )

        if fuzz.token_set_ratio(
            old_title,
            new_title
        ) >= 92:
            return True

    return False


# =========================================================
# TELEGRAM API
# =========================================================

def telegram_request(method, payload):
    url = (
        f"https://api.telegram.org/"
        f"bot{BOT_TOKEN}/{method}"
    )

    response = SESSION.post(
        url,
        json=payload,
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            result.get("description", "Telegram API error")
        )

    return result["result"]


def send_message(text, disable_preview=True):
    return telegram_request(
        "sendMessage",
        {
            "chat_id": DESTINATION_CHANNEL,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_preview
        }
    )


def pin_message(message_id):
    return telegram_request(
        "pinChatMessage",
        {
            "chat_id": DESTINATION_CHANNEL,
            "message_id": message_id,
            "disable_notification": True
        }
    )


def unpin_message(message_id):
    try:
        return telegram_request(
            "unpinChatMessage",
            {
                "chat_id": DESTINATION_CHANNEL,
                "message_id": message_id
            }
        )

    except Exception as error:
        log.warning(
            "Could not unpin previous report: %s",
            error
        )

        return None


# =========================================================
# NEWS MESSAGE BUILDER
# =========================================================

def build_news_message(group):
    main_article = max(
        group,
        key=lambda item: len(item.get("summary", ""))
    )

    title = translate_to_persian(main_article["title"]).strip()
    summary = translate_to_persian(main_article.get("summary", "")).strip()

    # Remove a repeated headline at the beginning of the body.
    normalized_title = normalize_title(title)
    summary_lines = [line.strip() for line in summary.splitlines() if line.strip()]
    while summary_lines and (
        normalize_title(summary_lines[0]) == normalized_title
        or fuzz.ratio(normalize_title(summary_lines[0]), normalized_title) >= 94
    ):
        summary_lines.pop(0)

    summary = "\n".join(summary_lines).strip()
    summary = re.sub(r"(?<!\n)\s+(?=(?:[۱-۹۰-۹]+[.)、]|[-•]))", "\n", summary)
    summary = re.sub(r"(?m)^([۱-۹۰-۹]+)[.)、]\s*", r"\1. ", summary)
    summary = re.sub(r"\n{3,}", "\n\n", summary)

    parts = [f"📰 <b>{html.escape(title)}</b>"]
    if summary:
        parts.extend(["", html.escape(summary)])
    parts.extend(["", f"<i>زمان انتشار: {format_time()}</i>"])

    message = "\n".join(parts)
    if len(message) > MAX_MESSAGE_LENGTH:
        message = message[:MAX_MESSAGE_LENGTH - 30]
        message += "\n\n<i>ادامه متن کوتاه شده است.</i>"
    return message


# PUBLISH NEWS
# =========================================================

def publish_news(articles, state):
    # Newest items first; publish only a small batch per 10-minute run.
    articles.sort(key=lambda item: item.get("timestamp", ""), reverse=True)
    groups = group_articles(articles)

    published_count = 0

    for group in groups:
        if published_count >= MAX_NEWS_PER_RUN:
            log.info("Per-run publication limit reached (%s).", MAX_NEWS_PER_RUN)
            break

        # Avoid publishing the same news more than once.
        if any(
            already_published(
                article,
                state["published"]
            )
            for article in group
        ):
            continue

        try:
            message = build_news_message(group)

            result = send_message(message)

            message_id = result["message_id"]

            main_article = max(
                group,
                key=lambda item: len(item.get("summary", ""))
            )

            history_item = {
                "title": main_article["title"],
                "summary": main_article.get("summary", ""),
                "url": main_article["url"],
                "published_at": current_time().isoformat(),
                "message_id": message_id,
                "sources": [
                    article["source"]
                    for article in group
                ]
            }

            state["published"].append(history_item)

            state["published"] = state["published"][
                -MAX_HISTORY:
            ]

            save_state(state)

            published_count += 1

            log.info(
                "Published: %s",
                main_article["title"]
            )

            time.sleep(2)

        except Exception as error:
            log.error(
                "Publishing error: %s",
                error
            )

    return published_count


# =========================================================
# DAILY REPORT
# =========================================================

def build_daily_report(state):
    now = current_time()

    yesterday = now - timedelta(hours=24)

    recent_news = []

    for item in state["published"]:

        published_at = item.get("published_at")

        if not published_at:
            continue

        try:
            date = datetime.fromisoformat(
                published_at
            )

            if date.tzinfo is None:
                date = date.replace(
                    tzinfo=TEHRAN
                )

            if date >= yesterday:
                recent_news.append(item)

        except Exception:
            continue

    jalali_date, gregorian_date = format_dates()

    lines = [
        "📊 <b>گزارش روزانه اخبار</b>",
        "",
        f"📅 تاریخ شمسی: {jalali_date}",
        f"📅 تاریخ میلادی: {gregorian_date}",
        "",
        f"📰 تعداد خبرهای منتشرشده: {len(recent_news)}",
        "",
        "<b>مهم‌ترین خبرها:</b>",
        ""
    ]

    for index, item in enumerate(
        recent_news[-15:],
        start=1
    ):

        title = translate_to_persian(
            item.get("title", "")
        )

        title = html.escape(title)

        link = html.escape(
            item.get("url", ""),
            quote=True
        )

        lines.append(
            f'{index}. <a href="{link}">{title}</a>'
        )

    if not recent_news:
        lines.append(
            "در ۲۴ ساعت گذشته خبری ثبت نشده است."
        )

    lines.extend([
        "",
        "━━━━━━━━━━━━━━━━",
        "<i>گزارش خودکار رصد اخبار</i>"
    ])

    report = "\n".join(lines)

    if len(report) > MAX_MESSAGE_LENGTH:
        report = report[:MAX_MESSAGE_LENGTH - 30]
        report += "\n\n<i>بخش پایانی گزارش کوتاه شده است.</i>"

    return report


def publish_daily_report(state):
    now = current_time()

    # Only send the report after 22:00 Tehran time.
    if now.hour < 22:
        return

    today = now.strftime("%Y-%m-%d")

    if state.get("daily_report_date") == today:
        return

    try:
        report = build_daily_report(state)

        result = send_message(report)

        new_message_id = result["message_id"]

        pin_message(new_message_id)

        old_message_id = state.get(
            "daily_report_message_id"
        )

        if old_message_id:
            unpin_message(old_message_id)

        state["daily_report_date"] = today
        state["daily_report_message_id"] = new_message_id

        save_state(state)

        log.info("Daily report published and pinned.")

    except Exception as error:
        log.error(
            "Daily report error: %s",
            error
        )


# =========================================================
# MAIN: ONE EXECUTION FOR GITHUB ACTIONS
# =========================================================

def main():
    log.info("Iran News Monitor started.")

    state = load_state()

    # Read news sources.
    rss_articles = read_rss_sources()
    telegram_articles = read_telegram_channels()

    all_articles = rss_articles + telegram_articles

    log.info(
        "Collected %s articles.",
        len(all_articles)
    )

    # Publish new articles.
    count = publish_news(
        all_articles,
        state
    )

    log.info(
        "Published %s new articles.",
        count
    )

    # Check whether it is time for the daily report.
    publish_daily_report(state)

    save_state(state)

    log.info("Execution completed.")


if __name__ == "__main__":
    main()
