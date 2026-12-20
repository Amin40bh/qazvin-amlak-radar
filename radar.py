import os
import json
import time
import base64
import urllib.request
import urllib.error

# تنظیمات اصلی
MCP_URL = "https://divar-mcp.mmdju2.workers.dev/mcp"

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

GH_TOKEN = os.environ["GITHUB_TOKEN"]
GH_REPO = os.environ["GITHUB_REPOSITORY"]
GH_BRANCH = os.getenv("GITHUB_REF_NAME", "main")

STATE_FILE = "seen_ads.json"

MAX_PAGES = 5
LIMIT = 30

# دسته‌های آگهی ملکی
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

# محدوده‌های اصلی و محله‌های اطراف
TARGET_DISTRICTS = [
    "بلوار شمالی",
    "فلسطین",
    "فردوسی",
    "خیام",
    "خیام شمالی",
    "خیام جنوبی",
    "مدرس",
    "ایرانشهر",
    "پادگان",
    "نظام مهندسی",
    "توحید",
    "حکم آباد",
    "ولیعصر",
    "مینودر",
    "شهرک مینودر",
    "کوثر",
    "شهرک کوثر",
    "عارف",
    "شهرک عارف",
    "پونک",
    "نوروزیان",
    "الهیه",
    "کرامت",
    "غیاث آباد",
    "غیاث اباد",
    "هادی آباد",
    "رجایی",
    "شهید رجایی",
    "گلها",
    "سرتک",
    "ولایت",
    "شهرک ولایت",
    "جاده نجف آباد",
    "آبشار",
    "سعدی",
    "نواب صفوی",
    "نواب شمالی",
    "رسالت",
    "زعفرانیه",
    "بنیاد",
    "مجتمع ادارات",
    "باقرآباد",
    "دانشگاه",
    "نادری",
    "بوعلی",
    "میرعماد",
    "ملاصدرا",
    "ملاصدرا غربی",
    "شهرداری",
]


# درخواست‌های اینترنتی
def request_json(url, data=None, headers=None):
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method="POST" if data is not None else "GET"
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    except urllib.error.HTTPError as error:
        detail = error.read().decode(
            "utf-8",
            errors="replace"
        )
        print(f"HTTP {error.code} for {url}: {detail}")
        raise


# ارتباط با سرویس دیوار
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
            raw = line[5:].strip()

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

    raise RuntimeError("پاسخ ابزار قابل خواندن نیست")


# یکسان‌سازی نام محله‌ها
def normalize(text):
    text = str(text or "").strip()

    return (
        text.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", " ")
        .replace("‌", " ")
        .replace("  ", " ")
    )


# استخراج محله‌ها از پاسخ دیوار
def extract_districts(data):
    found = []

    def walk(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key == "neighbourhoods" and isinstance(value, list):
                    found.extend(value)
                else:
                    walk(value)

        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(data)

    result = {}

    targets = {
        normalize(x)
        for x in TARGET_DISTRICTS
    }

    for item in found:
        if not isinstance(item, dict):
            continue

        name = normalize(
            item.get("display")
            or item.get("name")
            or item.get("title")
        )

        district_id = (
            item.get("id")
            or item.get("slug")
            or item.get("district_id")
            or item.get("value")
        )

        if name in targets and district_id is not None:
            result[str(district_id)] = name

    return result


# ذخیره اطلاعات آگهی‌های دیده‌شده در گیت‌هاب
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


# خواندن آگهی‌های قبلی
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
            print("فایل آگهی‌های قبلی وجود ندارد؛ اجرای اولیه.")
            return set(), None

        raise


# ذخیره آگهی‌های جدید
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

    print("فهرست آگهی‌های دیده‌شده ذخیره شد.")


# ارسال پیام به تلگرام
def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    body = {
        "chat_id": CHAT_ID,
        "text": message,
        "disable_web_page_preview": True
    }

    result = request_json(
        url,
        json.dumps(body).encode("utf-8"),
        {
            "Content-Type": "application/json"
        }
    )

    if not result.get("ok"):
        raise RuntimeError("ارسال تلگرام ناموفق بود")


# آماده‌سازی متن آگهی
def format_ad(ad):
    title = ad.get("title", "بدون عنوان")
    district = ad.get("district") or "نامشخص"

    price = ad.get("price_toman")
    deposit = ad.get("deposit_toman")
    size = ad.get("size_sqm")

    price_text = (
        f"{price:,} تومان"
        if isinstance(price, (int, float))
        else "توافقی / اعلام نشده"
    )

    deposit_text = (
        f"\nودیعه: {deposit:,} تومان"
        if isinstance(deposit, (int, float))
        else ""
    )

    size_text = (
        f"\nمتراژ: {size} متر"
        if size
        else ""
    )

    return (
        "🏠 آگهی شخصی جدید قزوین\n\n"
        f"عنوان: {title}\n"
        f"محله: {district}\n"
        f"قیمت: {price_text}"
        f"{deposit_text}"
        f"{size_text}\n\n"
        f"لینک:\n{ad.get('url', '')}"
    )


# اجرای اصلی رادار
def main():
    print("شروع رادار املاک قزوین")

    # اتصال اولیه به دیوار
    rpc(
        "initialize",
        {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {
                "name": "qazvin-radar",
                "version": "1.0"
            }
        }
    )

    rpc(
        "notifications/initialized",
        {},
        notification=True
    )

    # خواندن آگهی‌های قبلی
    seen, old_sha = load_seen()

    first_run = len(seen) == 0

    print("اجرای اولیه:", first_run)

    # دریافت محله‌های قزوین
    suggested = mcp_tool(
        "divar_suggest",
        {
            "query": "محله‌های شهر قزوین",
            "city": "qazvin"
        }
    )

    districts = extract_districts(suggested)

    if not districts:
        raise RuntimeError(
            "شناسه محله‌ها دریافت نشد؛ "
            "برای جلوگیری از جست‌وجوی اشتباه متوقف شد."
        )

    print(
        "تعداد محله‌های شناسایی‌شده:",
        len(districts)
    )

    print(
        "محله‌های شناسایی‌شده:",
        list(districts.values())
    )

    district_ids = list(districts.keys())

    new_seen = set(seen)

    sent = 0
    checked = 0
    errors = 0

    # جست‌وجوی دسته‌های ملکی
    for category in CATEGORIES:

        try:
            result = mcp_tool(
                "search_ads",
                {
                    "city": "qazvin",
                    "category": category,
                    "districts": district_ids,
                    "limit": LIMIT,
                    "pages": MAX_PAGES
                }
            )

            items = result.get("items", [])

            tokens = list(dict.fromkeys(
                item["token"]
                for item in items
                if item.get("token")
            ))

            checked += len(tokens)

            # دریافت جزئیات آگهی‌ها
            for start in range(0, len(tokens), 10):

                batch = tokens[start:start + 10]

                details = mcp_tool(
                    "get_ads_batch",
                    {
                        "tokens": batch
                    }
                )

                ads = details.get("ads", [])

                for ad in ads:

                    token = ad.get("token")

                    if not token or token in new_seen:
                        continue

                    # فقط آگهی‌های فروشنده شخصی
                    if ad.get("seller_type") != "personal":
                        continue

                    send_telegram(format_ad(ad))

                    new_seen.add(token)
                    sent += 1

                    time.sleep(0.15)

            print(category, "انجام شد")

        except Exception as error:
            errors += 1

            print(
                "خطا در",
                category,
                ":",
                error
            )

    # اگر تمام جست‌وجوها شکست خوردند، ذخیره نکن
    if errors == len(CATEGORIES):
        raise RuntimeError(
            "تمام جست‌وجوها ناموفق بودند؛ وضعیت ذخیره نشد."
        )

    # ذخیره وضعیت آگهی‌ها
    save_seen(new_seen, old_sha)

    # گزارش نهایی
    report = (
        "📊 گزارش رادار املاک قزوین\n\n"
        f"تعداد آگهی‌های بررسی‌شده: {checked}\n"
        f"آگهی‌های شخصی ارسال‌شده: {sent}\n"
        f"دسته‌های دارای خطا: {errors}\n"
        f"تعداد آگهی‌های ثبت‌شده: {len(new_seen)}"
    )

    send_telegram(report)

    print(report)


if __name__ == "__main__":
    main()
