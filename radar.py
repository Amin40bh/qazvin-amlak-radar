
import os
import json
import time
import base64
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

# ==========================================
# تنظیمات اصلی - ساختار نسخه قبلی
# ==========================================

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


# ==========================================
# درخواست اینترنتی - حفظ روش قبلی
# ==========================================

def request_json(url, data=None, headers=None, method=None):
    if method is None:
        method = "POST" if data is not None else "GET"

    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method=method
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    except urllib.error.HTTPError as error:
        detail = error.read().decode(
            "utf-8",
            errors="replace"
        )
        print(f"HTTP {error.code}: {detail}")
        raise


# ==========================================
# ارتباط با MCP دیوار - حفظ روش قبلی
# ==========================================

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
            "User-Agent": "qazvin-amlak-radar/1.0"
        }
    )

    with urllib.request.urlopen(req, timeout=90) as response:
        raw = response.read().decode("utf-8")

    if notification or not raw:
        return {}

    if "data:" in raw:
        data_lines = [
            line[5:].strip()
            for line in raw.splitlines()
            if line.startswith("data:")
        ]

        if data_lines:
            raw = data_lines[-1]

    return json.loads(raw)


def mcp_tool(name, arguments):
    result = rpc(
        "tools/call",
        {
            "name": name,
            "arguments": arguments
        }
    )

    if "error" in result:
        raise RuntimeError(str(result["error"]))

    data = result.get("result", {})

    if data.get("isError"):
        raise RuntimeError(str(data.get("content")))

    for item in data.get("content", []):
        if item.get("type") == "text":
            return json.loads(item["text"])

    raise RuntimeError("پاسخ ابزار دیوار قابل خواندن نیست")


# ==========================================
# ذخیره‌سازی GitHub - حفظ API قبلی
# ==========================================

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

        saved = json.loads(content)

        # سازگاری با فایل قدیمی که آرایه بوده
        if isinstance(saved, list):
            seen = set(str(x) for x in saved)
            initialized = len(seen) > 0

        elif isinstance(saved, dict):
            seen = set(
                str(x) for x in saved.get("seen", [])
            )
            initialized = saved.get("initialized", False)

        else:
            raise RuntimeError("ساختار seen_ads.json نامعتبر است")

        return seen, data["sha"], initialized

    except urllib.error.HTTPError as error:
        if error.code == 404:
            print("فایل قبلی وجود ندارد.")
            return set(), None, False

        raise


def save_seen(seen, old_sha, initialized=True):
    content_data = {
        "initialized": initialized,
        "seen": sorted(seen)
    }

    content = json.dumps(
        content_data,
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

    result = request_json(
        github_url(),
        json.dumps(body).encode("utf-8"),
        {
            **github_headers(),
            "Content-Type": "application/json"
        },
        method="PUT"
    )

    print("فهرست آگهی‌ها ذخیره شد.")

    return result.get("content", {}).get("sha")


# ==========================================
# تلگرام - حفظ روش قبلی
# ==========================================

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
        {
            "Content-Type": "application/json"
        }
    )

    if not result.get("ok"):
        raise RuntimeError(f"خطای تلگرام: {result}")

    return True


# ==========================================
# استخراج مشخصات آگهی
# ==========================================

def normalize(value):
    return (
        str(value or "")
        .strip()
        .replace("ي", "ی")
        .replace("ك", "ک")
    )


def find_value(data, aliases):
    if isinstance(data, dict):
        for key in aliases:
            value = data.get(key)

            if value not in (None, ""):
                return value

        for value in data.values():
            found = find_value(value, aliases)

            if found not in (None, ""):
                return found

    elif isinstance(data, list):
        for item in data:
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
            or value.get("name")
        )

    if value is None or value == "":
        return default

    return str(value)


def money(value):
    if value is None or value == "":
        return "اعلام نشده"

    if isinstance(value, (int, float)):
        return f"{value:,.0f} تومان"

    return display(value, "اعلام نشده")


def seller_type(ad):
    if "business_token" not in ad:
        return "نامشخص"

    if ad.get("business_token") is None:
        return "شخصی"

    return "مشاور / کسب‌وکار"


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
        ad, ["price_toman", "total_price", "price"]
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

    url = display(find_value(
        ad, ["url", "web_url", "share_url", "link"]
    ), "لینک در اطلاعات دریافتی موجود نیست")

    detected = (
        datetime.now(timezone(timedelta(hours=3, minutes=30)))
        .strftime("%Y/%m/%d - %H:%M")
    )

    return (
        "🆕 آگهی جدید املاک قزوین\n"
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
        f"👤 نوع فروشنده: {seller_type(ad)}\n"
        f"📞 شماره تماس: {phone}\n\n"
        f"🕒 زمان شناسایی: {detected}\n\n"
        f"🔗 لینک آگهی:\n{url}"
    )


# ==========================================
# دریافت جزئیات آگهی‌های جدید
# ==========================================

def get_ad_details(tokens):
    details = mcp_tool(
        "get_ads_batch",
        {"tokens": tokens}
    )

    ads = details.get("ads", [])

    return {
        str(ad.get("token")): ad
        for ad in ads
        if ad.get("token")
    }


# ==========================================
# اجرای اصلی رادار
# ==========================================

def main():
    print("شروع رادار املاک")

    # اتصال MCP
    rpc(
        "initialize",
        {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {
                "name": "qazvin-radar",
                "version": "2.0"
            }
        }
    )

    rpc(
        "notifications/initialized",
        {},
        notification=True
    )

    # خواندن شناسه‌های قبلی
    seen, old_sha, initialized = load_seen()

    print("تعداد آگهی‌های قبلی:", len(seen))
    print("وضعیت اولیه:", initialized)

    discovered = set()
    errors = 0

    # جست‌وجوی تمام دسته‌ها بدون محدودیت محله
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

            print(
                category,
                "- آگهی پیدا شده:",
                len(tokens)
            )

        except Exception as error:
            errors += 1
            print("خطا در دسته", category, ":", error)

    # اگر همه دسته‌ها خطا داشتند، ادامه نده
    if errors == len(CATEGORIES):
        raise RuntimeError(
            "تمام جست‌وجوها ناموفق بودند؛ وضعیت تغییر نکرد."
        )

    # ======================================
    # اجرای اولیه: فقط ثبت آگهی‌های موجود
    # ======================================

    if not initialized:
        if errors:
            raise RuntimeError(
                "اجرای اولیه ناقص بود؛ برای جلوگیری از "
                "ارسال اشتباه آگهی‌های قدیمی، وضعیت ذخیره نشد."
            )

        if not discovered:
            raise RuntimeError(
                "هیچ آگهی‌ای دریافت نشد؛ اجرای اولیه تکمیل نشد."
            )

        save_seen(
            discovered,
            old_sha,
            initialized=True
        )

        print(
            "اجرای اولیه موفق بود. تعداد آگهی‌های ثبت‌شده:",
            len(discovered)
        )

        send_telegram(
            "✅ رادار املاک فعال شد.\n\n"
            f"تعداد آگهی‌های موجود ثبت‌شده: {len(discovered)}\n"
            "از اجرای بعدی فقط آگهی‌های جدید ارسال می‌شوند."
        )

        return

    # ======================================
    # اجرای عادی: فقط آگهی‌های جدید
    # ======================================

    new_tokens = discovered - seen

    print("تعداد آگهی‌های جدید:", len(new_tokens))

    if not new_tokens:
        print("آگهی جدیدی پیدا نشد.")

    sent = 0
    failed = 0
    new_seen = set(seen)
    current_sha = old_sha

    tokens = sorted(new_tokens)

    for start in range(0, len(tokens), 10):
        batch = tokens[start:start + 10]

        try:
            ads = get_ad_details(batch)

        except Exception as error:
            failed += len(batch)
            print("خطا در دریافت جزئیات:", error)
            continue

        for token in batch:
            ad = ads.get(token)

            if not ad:
                failed += 1
                print("جزئیات آگهی موجود نیست:", token)
                continue

            try:
                send_telegram(format_ad(ad))

                # ذخیره پس از ارسال موفق هر آگهی
                new_seen.add(token)

                current_sha = save_seen(
                    new_seen,
                    current_sha,
                    initialized=True
                )

                sent += 1

                print("آگهی ارسال و ثبت شد:", token)

                time.sleep(0.3)

            except Exception as error:
                failed += 1
                print("خطا در ارسال یا ذخیره:", token, error)

    # ======================================
    # گزارش نهایی
    # ======================================

    report = (
        "📊 گزارش رادار املاک قزوین\n\n"
        f"آگهی‌های بررسی‌شده: {len(discovered)}\n"
        f"آگهی‌های جدید: {len(new_tokens)}\n"
        f"آگهی‌های ارسال‌شده: {sent}\n"
        f"آگهی‌های ناموفق: {failed}\n"
        f"دسته‌های دارای خطا: {errors}\n"
        f"مجموع آگهی‌های ثبت‌شده: {len(new_seen)}"
    )

    print(report)

    send_telegram(report)


if __name__ == "__main__":
    main()
