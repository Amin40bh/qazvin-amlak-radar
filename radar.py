
import os
import json
import time
import base64
import urllib.request
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

# =========================
# تنظیمات اصلی
# =========================

MCP_URL = "https://divar-mcp.mmdju2.workers.dev/mcp"

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
GH_TOKEN = os.environ["GITHUB_TOKEN"]
GH_REPO = os.environ["GITHUB_REPOSITORY"]
GH_BRANCH = os.getenv("GITHUB_REF_NAME", "main")

STATE_FILE = "seen_ads.json"

MAX_PAGES = 5
LIMIT = 30

CATEGORIES = [
    "apartment-sell",
    "house-villa-sell",
    "house-villa-rent",
    "apartment-rent",
    "residential-sell",
    "residential-rent",
    "commercial-sell",
    "commercial-rent",
    "office-sell",
    "office-rent",
    "shop-sell",
    "shop-rent",
    "plot-old",
    "industry-agriculture-business-sell",
    "industry-agriculture-business-rent",
]

# =========================
# ارتباط HTTP
# =========================

def request_json(url, data=None, headers=None):
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method="POST" if data is not None else "GET"
    )

    with urllib.request.urlopen(req, timeout=90) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else {}


# =========================
# ارتباط MCP دیوار
# =========================

rpc_id = 0


def rpc(method, params=None, notification=False):
    global rpc_id

    payload = {
        "jsonrpc": "2.0",
        "method": method,
        "params": params or {}
    }

    if not notification:
        rpc_id += 1
        payload["id"] = rpc_id

    req = urllib.request.Request(
        MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "divar-mcp-client/1.0"
        }
    )

    with urllib.request.urlopen(req, timeout=90) as response:
        raw = response.read().decode("utf-8")

    if notification or not raw:
        return {}

    for line in raw.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())

    return json.loads(raw)


def mcp_tool(name, arguments):
    result = rpc(
        "tools/call",
        {"name": name, "arguments": arguments}
    )

    if "error" in result:
        raise RuntimeError(str(result["error"]))

    data = result.get("result", {})

    if data.get("isError"):
        raise RuntimeError(str(data.get("content")))

    for item in data.get("content", []):
        if item.get("type") == "text":
            return json.loads(item["text"])

    raise RuntimeError("پاسخ MCP قابل خواندن نیست")


# =========================
# ذخیره دائمی آگهی‌ها
# =========================

def github_url():
    return (
        f"https://api.github.com/repos/{GH_REPO}"
        f"/contents/{STATE_FILE}"
    )


def github_headers():
    return {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "qazvin-amlak-radar"
    }


def load_seen():
    try:
        data = request_json(
            github_url() + "?ref=" + GH_BRANCH,
            headers=github_headers()
        )

        content = base64.b64decode(
            data["content"].replace("\n", "")
        ).decode("utf-8")

        return set(json.loads(content)), data["sha"]

    except urllib.error.HTTPError as error:
        if error.code == 404:
            return set(), None
        raise


def save_seen(seen, old_sha):
    content = json.dumps(
        sorted(seen),
        ensure_ascii=False,
        indent=2
    ).encode("utf-8")

    body = {
        "message": "Update radar seen ads",
        "content": base64.b64encode(content).decode("ascii"),
        "branch": GH_BRANCH
    }

    if old_sha:
        body["sha"] = old_sha

    request_json(
        github_url(),
        json.dumps(body).encode("utf-8"),
        {
            **github_headers(),
            "Content-Type": "application/json"
        }
    )

    print("شناسه آگهی‌ها ذخیره شدند.")


# =========================
# ارسال تلگرام
# =========================

def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    body = {
        "chat_id": CHAT_ID,
        "text": message,
        "disable_web_page_preview": False
    }

    result = request_json(
        url,
        json.dumps(body).encode("utf-8"),
        {"Content-Type": "application/json"}
    )

    if not result.get("ok"):
        raise RuntimeError("ارسال پیام تلگرام ناموفق بود")


# =========================
# استخراج مشخصات آگهی
# =========================

def normalize(value):
    return str(value or "").strip().replace("ي", "ی").replace("ك", "ک")


def find_value(obj, aliases):
    if isinstance(obj, dict):
        for key in aliases:
            if key in obj and obj[key] not in (None, ""):
                return obj[key]

        for value in obj.values():
            found = find_value(value, aliases)
            if found not in (None, ""):
                return found

    elif isinstance(obj, list):
        for item in obj:
            found = find_value(item, aliases)
            if found not in (None, ""):
                return found

    return None


def display(value, default="نامشخص"):
    if value is None or value == "":
        return default

    if isinstance(value, dict):
        value = (
            value.get("display")
            or value.get("value")
            or value.get("text")
            or value.get("label")
        )

    if value is None:
        return default

    return str(value)


def money(value):
    if isinstance(value, (int, float)):
        return f"{value:,.0f} تومان"

    return display(value, "اعلام نشده")


def format_ad(ad):
    title = display(find_value(
        ad, ["title", "subject"]
    ), "بدون عنوان")

    district = display(find_value(
        ad, ["district", "neighbourhood", "neighborhood"]
    ))

    size = display(find_value(
        ad, ["size_sqm", "area", "size", "metrage"]
    ))

    bedrooms = display(find_value(
        ad, ["bedrooms", "rooms", "room_count"]
    ))

    floor = display(find_value(
        ad, ["floor", "floor_number"]
    ))

    direction = display(find_value(
        ad, ["direction", "building_direction"]
    ))

    year = display(find_value(
        ad, ["year_built", "build_year", "construction_year"]
    ))

    price = money(find_value(
        ad, ["price_toman", "price", "total_price"]
    ))

    deposit = money(find_value(
        ad, ["deposit_toman", "deposit", "rent_deposit"]
    ))

    rent = money(find_value(
        ad, ["rent_toman", "monthly_rent", "rent"]
    ))

    description = display(find_value(
        ad, ["description", "desc", "body", "text"]
    ), "توضیحاتی ثبت نشده")

    phone = display(find_value(
        ad, ["phone", "phone_number", "mobile"]
    ))

    seller = display(find_value(
        ad, ["seller_type", "business_type", "user_type"]
    ))

    url = display(find_value(
        ad, ["url", "web_url", "share_url", "link"]
    ), "لینک در اطلاعات دریافتی موجود نیست")

    detected = datetime.now(
        ZoneInfo("Asia/Tehran")
    ).strftime("%Y/%m/%d - %H:%M")

    return (
        "🆕 آگهی جدید املاک\n"
        "━━━━━━━━━━━━━━\n\n"
        f"🏠 عنوان: {title}\n"
        f"📍 محله: {district}\n"
        f"📐 متراژ: {size}\n"
        f"🛏 تعداد خواب: {bedrooms}\n"
        f"🏢 طبقه: {floor}\n"
        f"🧭 جهت: {direction}\n"
        f"📅 سال ساخت: {year}\n\n"
        "💰 شرایط مالی\n"
        f"قیمت: {price}\n"
        f"ودیعه: {deposit}\n"
        f"اجاره ماهانه: {rent}\n\n"
        "📝 توضیحات فروشنده:\n"
        f"{description[:1200]}\n\n"
        f"👤 نوع فروشنده: {seller}\n"
        f"📞 شماره تماس: {phone}\n\n"
        f"🕒 زمان شناسایی: {detected}\n\n"
        f"🔗 لینک آگهی:\n{url}"
    )


# =========================
# اجرای اصلی رادار
# =========================

def main():
    print("شروع رادار املاک")

    rpc("initialize", {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {
            "name": "qazvin-radar",
            "version": "2.0"
        }
    })

    rpc("notifications/initialized", {}, notification=True)

    seen, old_sha = load_seen()

    first_run = len(seen) == 0

    print("اجرای اولیه:", first_run)

    # دریافت آگهی‌های تمام مناطق قزوین
    discovered = set()
    new_tokens = set()

    errors = 0

    for category in CATEGORIES:
        try:
            result = mcp_tool(
                "search_ads",
                {
                    "city": "qazvin",
                    "category": category,
                    "limit": LIMIT,
                    "pages": MAX_PAGES
                }
            )

            items = result.get("items", [])

            tokens = {
                str(item["token"])
                for item in items
                if item.get("token")
            }

            discovered.update(tokens)

            if not first_run:
                new_tokens.update(tokens - seen)

            print(category, "تعداد:", len(tokens))

        except Exception as error:
            errors += 1
            print("خطا در دسته", category, error)

    # اجرای اول فقط ثبت آگهی‌های موجود
    if first_run:
        if errors:
            raise RuntimeError(
                "اجرای اولیه ناقص بود؛ برای جلوگیری از ارسال "
                "آگهی‌های قدیمی، وضعیت ذخیره نشد."
            )

        if not discovered:
            raise RuntimeError(
                "هیچ آگهی‌ای دریافت نشد؛ وضعیت ذخیره نشد."
            )

        save_seen(discovered, old_sha)

        print(
            "اجرای اولیه تمام شد. تعداد آگهی‌های ثبت‌شده:",
            len(discovered)
        )

        return

    # اگر تمام دسته‌ها خطا داشتند، وضعیت تغییر نکند
    if errors == len(CATEGORIES):
        raise RuntimeError("تمام جست‌وجوها ناموفق بودند.")

    print("آگهی‌های جدید:", len(new_tokens))

    new_seen = set(seen)
    sent = 0
    failed = 0

    # دریافت جزئیات آگهی‌های جدید
    tokens = sorted(new_tokens)

    for start in range(0, len(tokens), 10):
        batch = tokens[start:start + 10]

        try:
            details = mcp_tool(
                "get_ads_batch",
                {"tokens": batch}
            )

            ads = details.get("ads", [])

            returned = {
                str(ad.get("token")): ad
                for ad in ads
                if ad.get("token")
            }

            for token in batch:
                ad = returned.get(token)

                if not ad:
                    print("جزئیات دریافت نشد:", token)
                    failed += 1
                    continue

                try:
                    send_telegram(format_ad(ad))

                    # فقط پس از ارسال موفق ثبت شود
                    new_seen.add(token)
                    sent += 1

                    print("ارسال موفق:", token)
                    time.sleep(0.3)

                except Exception as error:
                    failed += 1
                    print("خطای ارسال:", token, error)

        except Exception as error:
            failed += len(batch)
            print("خطای دریافت جزئیات:", error)

    # ذخیره شناسه‌ها پس از ارسال
    if new_seen != seen:
        save_seen(new_seen, old_sha)

    print("آگهی‌های ارسال‌شده:", sent)
    print("آگهی‌های ناموفق:", failed)
    print("تعداد کل شناسه‌های ثبت‌شده:", len(new_seen))


if __name__ == "__main__":
    main()
