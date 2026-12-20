
import os
import json
import time
import base64
import urllib.request
import urllib.error

# ==========================================
# تنظیمات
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


# ==========================================
# درخواست اینترنتی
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
# ارتباط با دیوار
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


# ==========================================
# محله‌ها
# ==========================================

def normalize(text):
    text = str(text or "").strip()

    return (
        text.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", " ")
        .replace("‌", " ")
    )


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

    targets = {
        normalize(name)
        for name in TARGET_DISTRICTS
    }

    result = {}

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


# ==========================================
# ذخیره‌سازی در گیت‌هاب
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

        return set(json.loads(content)), data["sha"]

    except urllib.error.HTTPError as error:
        if error.code == 404:
            print("فایل قبلی وجود ندارد؛ اجرای اولیه.")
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
    return result


# ==========================================
# تلگرام
# ==========================================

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
        raise RuntimeError(f"خطای تلگرام: {result}")


# ==========================================
# ساخت پیام آگهی
# ==========================================

def format_ad(ad):
    title = ad.get("title", "بدون عنوان")
    district = ad.get("district") or "نامشخص"

    price = ad.get("price_toman")
    deposit = ad.get("deposit_toman")
    size = ad.get("size_sqm")

    if isinstance(price, (int, float)):
        price_text = f"{price:,.0f} تومان"
    else:
        price_text = "اعلام نشده"

    deposit_text = ""
    if isinstance(deposit, (int, float)):
        deposit_text = f"\nودیعه: {deposit:,.0f} تومان"

    size_text = ""
    if size:
        size_text = f"\nمتراژ: {size} متر"

    return (
        "🏠 آگهی شخصی جدید قزوین\n\n"
        f"عنوان: {title}\n"
        f"محله: {district}\n"
        f"قیمت: {price_text}"
        f"{deposit_text}"
        f"{size_text}\n\n"
        f"لینک:\n{ad.get('url', '')}"
    )


# ==========================================
# اجرای رادار
# ==========================================

def main():
    print("شروع رادار املاک قزوین")

    # اتصال به سرویس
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
    new_seen = set(seen)

    print("اجرای اولیه:", len(seen) == 0)

    # دریافت محله‌ها
    suggested = mcp_tool(
        "divar_suggest",
        {
            "query": "محله‌های شهر قزوین",
            "city": "qazvin"
        }
    )

    districts = extract_districts(suggested)

    if not districts:
        raise RuntimeError("هیچ محله‌ای شناسایی نشد.")

    district_ids = list(districts.keys())

    print("تعداد محله‌های شناسایی‌شده:", len(districts))
    print("محله‌ها:", list(districts.values()))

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

                for ad in details.get("ads", []):
                    token = ad.get("token")

                    if not token or token in new_seen:
                        continue

                    # فقط فروشنده شخصی
                    if ad.get("seller_type") != "personal":
                        continue

                    send_telegram(format_ad(ad))

                    new_seen.add(token)
                    sent += 1

                    time.sleep(0.15)

            print(category, "انجام شد")

        except Exception as error:
            errors += 1
            print("خطا در دسته", category, ":", error)

    if errors == len(CATEGORIES):
        raise RuntimeError("تمام جست‌وجوها ناموفق بودند.")

    # ذخیره وضعیت با روش صحیح PUT
    save_seen(new_seen, old_sha)

    # گزارش تلگرام
    report = (
        "📊 گزارش رادار املاک قزوین\n\n"
        f"آگهی‌های بررسی‌شده: {checked}\n"
        f"آگهی‌های شخصی ارسال‌شده: {sent}\n"
        f"دسته‌های دارای خطا: {errors}\n"
        f"آگهی‌های ثبت‌شده: {len(new_seen)}"
    )

    send_telegram(report)
    print(report)


if __name__ == "__main__":
    main()
