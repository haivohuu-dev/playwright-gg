"""
init-hunt-deal.py — Săn deal trên TikTok Live.

Luồng:
  1. Load session từ tiktok_auth_state.json (do init-login.py tạo).
     Nếu hết hạn → tự gọi lại hàm login_tiktok() trong init-login.py.
  2. Truy cập tiktok.com/live, poll cho tới khi tìm thấy 1 phòng live có gắn
     icon shop (tức là có bán sản phẩm).
  3. Vào phòng live đó, mở panel sản phẩm.
  4. Tìm sản phẩm 'pinned' (đang được host giới thiệu) → đọc giá.
  5. So với TIKTOK_MAX_PRICE:
        - vượt ngưỡng → HỦY (không bấm mua)
        - dưới ngưỡng → bấm 'Buy Now' để mở trang checkout
  6. Tại trang checkout, double-check tổng tiền vẫn ≤ cap:
        - TIKTOK_AUTO_CHECKOUT=false → DỪNG, để bạn tự bấm Place Order
        - TIKTOK_AUTO_CHECKOUT=true  → bấm Place Order (TRỪ TIỀN THẬT)

Các lớp an toàn:
  - Cap giá cứng từ TIKTOK_MAX_PRICE
  - Mặc định dry-run (TIKTOK_AUTO_CHECKOUT=false)
  - Đếm ngược 10s trước khi auto-checkout để bạn kịp Ctrl+C
  - Mọi action ghi audit log vào hunt-deal.log
  - Số lượng luôn = 1
"""

import os
import re
import sys
import time
import random
import importlib
import datetime as dt
from pathlib import Path

# pyrefly: ignore [missing-import]
from dotenv import load_dotenv
# pyrefly: ignore [missing-import]
from playwright.sync_api import (
    sync_playwright,
    Page,
    BrowserContext,
    Locator,
    TimeoutError as PWTimeoutError,
)
# pyrefly: ignore [missing-import]
from playwright_stealth import Stealth


# ----- UTF-8 console (giữ tiếng Việt có dấu) -----
if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")


# ----- Hằng số -----
STORAGE_STATE_PATH = "tiktok_auth_state.json"
LOG_PATH = "hunt-deal.log"

HOME_URL = "https://www.tiktok.com/foryou"
LIVE_DISCOVER_URL = "https://www.tiktok.com/live"

COMMON_VIEWPORTS = [
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
    {"width": 1920, "height": 1080},
]

REAL_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ----- Audit log -----
def audit(message: str) -> None:
    """In ra console + ghi nối vào hunt-deal.log với timestamp."""
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ----- Helpers giống người -----
def human_pause(min_s: float = 0.6, max_s: float = 1.6) -> None:
    time.sleep(random.uniform(min_s, max_s))


def human_mouse_jiggle(page: Page) -> None:
    try:
        vp = page.viewport_size or {"width": 1280, "height": 720}
        x = random.randint(100, max(101, vp["width"] - 100))
        y = random.randint(100, max(101, vp["height"] - 100))
        page.mouse.move(x, y, steps=random.randint(8, 20))
    except Exception:
        pass


# ----- Đọc giá VND từ text -----
PRICE_RE = re.compile(r"[\d][\d.,]*")

def parse_vnd(text: str) -> int | None:
    """
    Trích xuất số tiền VND từ chuỗi như '₫20.000', '20,000đ', 'đ 1.500'.
    Trả về int (VND) hoặc None nếu không parse được.
    """
    if not text:
        return None
    # Lấy chuỗi số dài nhất sau khi bỏ ký tự không phải số/dấu chấm/phẩy
    match = PRICE_RE.search(text.replace(" ", ""))
    if not match:
        return None
    raw = match.group(0).replace(".", "").replace(",", "")
    try:
        return int(raw)
    except ValueError:
        return None


# ----- Session management -----
def _is_session_valid(page: Page) -> bool:
    """Vào /foryou xem có bị TikTok đẩy về /login không."""
    audit("Kiểm tra tính hợp lệ của phiên đăng nhập...")
    try:
        page.goto(HOME_URL, wait_until="domcontentloaded", timeout=30000)
        human_pause(2.0, 3.0)
    except PWTimeoutError:
        audit("[WARN] Tải /foryou timeout — coi như session hết hạn.")
        return False
    url = page.url.lower()
    if "/login" in url or "/signup" in url:
        audit(f"Session hết hạn (URL: {url}).")
        return False
    try:
        login_btn = page.locator(
            "button:has-text('Log in'), a:has-text('Log in')"
        ).first
        if login_btn.is_visible(timeout=2000):
            audit("Phát hiện nút 'Log in' — session chưa hợp lệ.")
            return False
    except Exception:
        pass
    audit("Session hợp lệ.")
    return True


def ensure_logged_in(context: BrowserContext, page: Page) -> None:
    """
    Đảm bảo đã đăng nhập. Nếu session hết hạn → gọi login_tiktok() trong init-login.py.
    Sau khi login thành công, ghi đè storage_state để lần sau khỏi đăng nhập.
    """
    if _is_session_valid(page):
        # Vẫn cập nhật state mới nhất để gia hạn cookies
        context.storage_state(path=STORAGE_STATE_PATH)
        return

    audit(">>> Phải đăng nhập lại. Đang nạp module init-login...")
    # Tên file có dấu gạch ngang nên dùng importlib
    init_login = importlib.import_module("init-login")

    username = os.environ.get("TIKTOK_USERNAME", "").strip()
    password = os.environ.get("TIKTOK_PASSWORD", "").strip()
    if not username or not password:
        raise RuntimeError(
            "Thiếu TIKTOK_USERNAME / TIKTOK_PASSWORD trong .env để có thể đăng nhập lại."
        )

    init_login.login_tiktok(page, username, password)
    context.storage_state(path=STORAGE_STATE_PATH)
    audit(f"Đã đăng nhập lại và lưu session vào '{STORAGE_STATE_PATH}'.")


# ----- Tìm live có shop -----
SHOP_ICON_SELECTORS = [
    # Badge / icon shopping bag trên thumbnail live
    "[data-e2e*='shop' i]",
    "[aria-label*='shop' i]",
    "[class*='Shop'][class*='Tag']",
    "div:has(svg[class*='shop' i])",
]


def find_live_with_shop(page: Page, poll_interval: int, max_rounds: int) -> str:
    """
    Poll trang /live cho tới khi tìm thấy phòng live có gắn icon shop.
    Trả về URL của phòng live (str). Raise RuntimeError nếu hết vòng poll.
    """
    audit(f"Bắt đầu tìm livestream có shop trên {LIVE_DISCOVER_URL} "
          f"(tối đa {max_rounds} vòng, mỗi vòng {poll_interval}s)...")

    for round_idx in range(1, max_rounds + 1):
        audit(f"--- Vòng poll #{round_idx}/{max_rounds} ---")
        try:
            page.goto(LIVE_DISCOVER_URL, wait_until="domcontentloaded", timeout=30000)
        except PWTimeoutError:
            audit("[WARN] Tải /live timeout, thử lại vòng sau.")
            time.sleep(poll_interval)
            continue

        human_pause(3.0, 4.5)
        human_mouse_jiggle(page)
        # Cuộn nhẹ để force lazy-load thumbnail
        try:
            page.mouse.wheel(0, random.randint(300, 700))
            human_pause(1.0, 1.8)
            page.mouse.wheel(0, -random.randint(100, 300))
        except Exception:
            pass

        # Tìm các thẻ <a> trỏ tới /@user/live
        live_links = page.locator("a[href*='/live']")
        count = live_links.count()
        audit(f"Tìm thấy {count} link tới live.")

        for i in range(min(count, 30)):
            link = live_links.nth(i)
            try:
                href = link.get_attribute("href") or ""
            except Exception:
                continue
            if "/live" not in href or href.endswith("/live"):
                # bỏ qua link tới /live discover, chỉ giữ /@user/live
                continue

            # Kiểm tra có icon shop bên trong card không
            has_shop = False
            for sel in SHOP_ICON_SELECTORS:
                try:
                    if link.locator(sel).first.is_visible(timeout=400):
                        has_shop = True
                        break
                except Exception:
                    continue

            if has_shop:
                full_url = href if href.startswith("http") else f"https://www.tiktok.com{href}"
                audit(f"Tìm thấy live có shop: {full_url}")
                return full_url

        audit(f"Vòng #{round_idx}: chưa thấy live có shop. Ngủ {poll_interval}s rồi thử lại.")
        time.sleep(poll_interval)

    raise RuntimeError(
        f"Đã poll {max_rounds} vòng nhưng không tìm thấy live nào có gắn shop."
    )


# ----- Vào live & mở panel sản phẩm -----
def enter_live_and_open_shop(page: Page, live_url: str) -> Locator:
    """
    Vào phòng live, click icon shop để mở panel sản phẩm.
    Trả về Locator của panel sản phẩm.
    """
    audit(f"Vào phòng live: {live_url}")
    page.goto(live_url, wait_until="domcontentloaded", timeout=45000)
    human_pause(4.0, 6.0)
    human_mouse_jiggle(page)

    # Click icon shop trên overlay video. Thử nhiều selector vì TikTok hay đổi DOM.
    shop_button_selectors = [
        "[data-e2e='live-shop-entry']",
        "[data-e2e*='shop-entry' i]",
        "[aria-label*='shop' i]",
        "button:has(svg[class*='shop' i])",
        "div[class*='ShopEntry']",
        "div[class*='ProductCard']",
    ]

    shop_btn = None
    for sel in shop_button_selectors:
        try:
            candidate = page.locator(sel).first
            if candidate.is_visible(timeout=2500):
                shop_btn = candidate
                audit(f"Tìm thấy nút shop bằng selector: {sel}")
                break
        except Exception:
            continue

    if shop_btn is None:
        raise RuntimeError(
            "Không tìm thấy nút mở panel sản phẩm trên live. "
            "TikTok có thể đã đổi DOM — xem hunt-deal.log và screenshot để cập nhật selector."
        )

    shop_btn.click()
    human_pause(2.0, 3.5)

    panel_selectors = [
        "[data-e2e*='product-list' i]",
        "[class*='ProductList']",
        "[class*='ShoppingList']",
        "[role='dialog']:has([class*='Product' i])",
    ]
    for sel in panel_selectors:
        try:
            panel = page.locator(sel).first
            if panel.is_visible(timeout=4000):
                audit(f"Panel sản phẩm đã mở (selector: {sel}).")
                return panel
        except Exception:
            continue

    raise RuntimeError("Đã click shop nhưng không thấy panel sản phẩm xuất hiện.")


# ----- Tìm sản phẩm pinned & đọc giá -----
PIN_BADGE_SELECTORS = [
    "[data-e2e*='pin' i]",
    "[class*='Pin']",
    "[class*='Pinned']",
    "[class*='Highlight']",
    ":has-text('Pinned')",
    ":has-text('Đang giới thiệu')",
]

PRICE_TEXT_SELECTORS = [
    "[class*='Price' i]",
    "[data-e2e*='price' i]",
    "span:has-text('₫')",
    "span:has-text('đ')",
]


def find_pinned_product(panel: Locator) -> tuple[Locator, int]:
    """
    Trong panel sản phẩm, tìm item có dấu hiệu pinned/đang giới thiệu.
    Trả về (locator_của_item, giá_VND).
    """
    audit("Đang quét panel để tìm sản phẩm pinned...")

    # Mỗi item thường là 1 thẻ con của panel
    item_candidates = panel.locator("[class*='ProductItem'], [class*='ProductCard'], li, [role='listitem']")
    count = item_candidates.count()
    if count == 0:
        # Fallback: lấy tất cả con trực tiếp
        item_candidates = panel.locator("> *")
        count = item_candidates.count()

    audit(f"Panel có khoảng {count} item ứng viên.")

    pinned_idx = -1
    for i in range(count):
        item = item_candidates.nth(i)
        for sel in PIN_BADGE_SELECTORS:
            try:
                badge = item.locator(sel).first
                if badge.is_visible(timeout=300):
                    pinned_idx = i
                    audit(f"Item #{i} có badge pin (selector: {sel}).")
                    break
            except Exception:
                continue
        if pinned_idx >= 0:
            break

    if pinned_idx < 0:
        # Không tìm được badge pinned → từ chối, KHÔNG fallback sang item bất kỳ
        # (an toàn hơn là mua nhầm)
        raise RuntimeError(
            "Không tìm thấy sản phẩm pinned trong panel. "
            "Có thể host chưa pin gì hoặc TikTok đã đổi cách đánh dấu."
        )

    pinned_item = item_candidates.nth(pinned_idx)

    # Đọc giá từ pinned_item
    price = None
    for sel in PRICE_TEXT_SELECTORS:
        try:
            price_loc = pinned_item.locator(sel).first
            if price_loc.is_visible(timeout=500):
                price_text = price_loc.inner_text(timeout=2000)
                price = parse_vnd(price_text)
                if price is not None:
                    audit(f"Giá đọc được: '{price_text}' = {price:,}₫")
                    break
        except Exception:
            continue

    if price is None:
        raise RuntimeError("Tìm được sản phẩm pinned nhưng không đọc được giá.")

    return pinned_item, price


# ----- Mua hàng -----
BUY_BUTTON_SELECTORS = [
    "button:has-text('Buy Now')",
    "button:has-text('Mua ngay')",
    "[data-e2e*='buy-now' i]",
    "a:has-text('Buy Now')",
    "a:has-text('Mua ngay')",
]

PLACE_ORDER_SELECTORS = [
    "button:has-text('Place Order')",
    "button:has-text('Đặt hàng')",
    "button:has-text('Thanh toán')",
    "[data-e2e*='place-order' i]",
]

CHECKOUT_TOTAL_SELECTORS = [
    "[data-e2e*='total' i] :has-text('₫')",
    "[class*='Total' i] :has-text('₫')",
    "[class*='Total' i] :has-text('đ')",
]


def hunt_and_buy(page: Page, panel: Locator, max_price: int, auto_checkout: bool) -> None:
    """
    Tìm pinned, kiểm tra giá, click Buy Now, xử lý checkout với double-check.
    """
    pinned_item, price = find_pinned_product(panel)

    audit(f"=== KIỂM TRA GIÁ ===  Giá pinned: {price:,}₫   Cap: {max_price:,}₫")
    if price > max_price:
        audit(f"[HỦY] Giá vượt ngưỡng. KHÔNG mua. (price={price}, cap={max_price})")
        return

    audit("Giá dưới cap. Đang click sản phẩm pinned...")
    pinned_item.click()
    human_pause(2.0, 3.5)

    audit("Tìm nút 'Buy Now' / 'Mua ngay'...")
    buy_btn = None
    for sel in BUY_BUTTON_SELECTORS:
        try:
            candidate = page.locator(sel).first
            if candidate.is_visible(timeout=2500):
                buy_btn = candidate
                audit(f"Tìm thấy nút Buy bằng: {sel}")
                break
        except Exception:
            continue

    if buy_btn is None:
        raise RuntimeError("Không tìm thấy nút Buy Now sau khi mở chi tiết sản phẩm.")

    buy_btn.click()
    human_pause(3.0, 5.0)

    # Tới đây thường sẽ là trang/dialog checkout
    audit(f"Đang ở trang/dialog checkout. URL: {page.url}")

    # Double-check tổng tiền tại trang checkout
    total_text = None
    for sel in CHECKOUT_TOTAL_SELECTORS:
        try:
            tloc = page.locator(sel).first
            if tloc.is_visible(timeout=2500):
                total_text = tloc.inner_text(timeout=2000)
                break
        except Exception:
            continue

    if total_text:
        total_value = parse_vnd(total_text)
        audit(f"Tổng tiền checkout đọc được: '{total_text}' = "
              f"{total_value if total_value is not None else '???'}₫")
        if total_value is not None and total_value > max_price:
            audit(f"[HỦY] Tổng tiền checkout {total_value:,}₫ vượt cap {max_price:,}₫. "
                  "KHÔNG bấm Place Order.")
            return
    else:
        audit("[WARN] Không đọc được tổng tiền checkout — không thể double-check.")
        if auto_checkout:
            audit("[HỦY] Vì không double-check được nên không tự động bấm Place Order.")
            return

    if not auto_checkout:
        audit("=" * 60)
        audit("CHẾ ĐỘ DRY-RUN: Đã mở trang checkout nhưng KHÔNG bấm thanh toán.")
        audit("Bạn hãy tự kiểm tra & bấm Place Order trên trình duyệt nếu muốn mua.")
        audit("=" * 60)
        return

    # auto_checkout == True
    audit("!!! AUTO-CHECKOUT BẬT — sẽ bấm Place Order sau 10 giây (Ctrl+C để hủy) !!!")
    for sec in range(10, 0, -1):
        audit(f"  ...còn {sec}s...")
        time.sleep(1)

    place_btn = None
    for sel in PLACE_ORDER_SELECTORS:
        try:
            candidate = page.locator(sel).first
            if candidate.is_visible(timeout=2500):
                place_btn = candidate
                audit(f"Tìm thấy nút Place Order bằng: {sel}")
                break
        except Exception:
            continue

    if place_btn is None:
        audit("[HỦY] Không tìm thấy nút Place Order. KHÔNG bấm.")
        return

    place_btn.click()
    audit(">>> ĐÃ BẤM PLACE ORDER. Theo dõi trang để xem TikTok có yêu cầu xác minh thêm không.")
    human_pause(5.0, 7.0)
    audit(f"URL sau khi bấm: {page.url}")


# ----- Đọc cấu hình từ env -----
def _load_config() -> dict:
    load_dotenv()
    try:
        max_price = int(os.environ.get("TIKTOK_MAX_PRICE", "0").strip() or "0")
    except ValueError:
        max_price = 0
    if max_price <= 0:
        raise RuntimeError(
            "TIKTOK_MAX_PRICE chưa được set hợp lệ trong .env. "
            "Cần đặt giá trị > 0 để giới hạn tiền."
        )

    auto_checkout = os.environ.get("TIKTOK_AUTO_CHECKOUT", "false").strip().lower() == "true"

    try:
        poll_interval = int(os.environ.get("TIKTOK_POLL_INTERVAL", "15"))
    except ValueError:
        poll_interval = 15

    try:
        max_rounds = int(os.environ.get("TIKTOK_MAX_POLL_ROUNDS", "40"))
    except ValueError:
        max_rounds = 40

    return {
        "max_price": max_price,
        "auto_checkout": auto_checkout,
        "poll_interval": max(5, poll_interval),
        "max_rounds": max(1, max_rounds),
    }


# ----- Orchestrator -----
def main() -> None:
    cfg = _load_config()

    audit("=" * 60)
    audit("  TIKTOK DEAL HUNTER (init-hunt-deal.py)")
    audit(f"  Max price:      {cfg['max_price']:,}₫")
    audit(f"  Auto checkout:  {cfg['auto_checkout']}")
    audit(f"  Poll interval:  {cfg['poll_interval']}s")
    audit(f"  Max rounds:     {cfg['max_rounds']}")
    audit("=" * 60)

    if cfg["auto_checkout"]:
        audit("!!! AUTO_CHECKOUT=true — script sẽ thực sự trừ tiền nếu mọi điều kiện thỏa.")
        audit("Bạn có 10 giây để Ctrl+C nếu muốn hủy.")
        for sec in range(10, 0, -1):
            audit(f"  ...{sec}s...")
            time.sleep(1)

    if not Path(STORAGE_STATE_PATH).is_file():
        audit(f"Không tìm thấy '{STORAGE_STATE_PATH}'. "
              "Sẽ tạo context trống và đăng nhập mới.")

    viewport = random.choice(COMMON_VIEWPORTS)

    with Stealth().use_sync(sync_playwright()) as p:
        audit("Khởi động Chrome với Stealth...")
        browser = p.chromium.launch(
            headless=False,
            channel="chrome",
            slow_mo=120,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--no-sandbox",
                "--disable-infobars",
                "--disable-dev-shm-usage",
            ],
        )

        context_args = {
            "viewport": viewport,
            "user_agent": REAL_USER_AGENT,
            "locale": "en-US",
            "timezone_id": "Asia/Ho_Chi_Minh",
            "device_scale_factor": 1,
            "is_mobile": False,
            "has_touch": False,
        }

        if Path(STORAGE_STATE_PATH).is_file():
            try:
                context = browser.new_context(storage_state=STORAGE_STATE_PATH, **context_args)
            except Exception as e:
                audit(f"[WARN] File session lỗi ({e}). Tạo context trống.")
                context = browser.new_context(**context_args)
        else:
            context = browser.new_context(**context_args)

        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
            Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
        """)

        page = context.new_page()

        try:
            ensure_logged_in(context, page)

            live_url = find_live_with_shop(
                page,
                poll_interval=cfg["poll_interval"],
                max_rounds=cfg["max_rounds"],
            )

            panel = enter_live_and_open_shop(page, live_url)
            hunt_and_buy(
                page,
                panel,
                max_price=cfg["max_price"],
                auto_checkout=cfg["auto_checkout"],
            )

            audit("\n" + "=" * 60)
            audit("HOÀN TẤT LUỒNG HUNT-DEAL.")
            audit("Nhấn Enter trong terminal để đóng trình duyệt...")
            audit("=" * 60)
            input("> ")

        except Exception as e:
            err_shot = "playwright_huntdeal_error.png"
            try:
                page.screenshot(path=err_shot, full_page=True)
                audit(f"[ERROR] Đã chụp ảnh: {err_shot}")
            except Exception:
                pass
            audit(f"[ERROR] {e}")
            raise

        finally:
            browser.close()
            audit("Đã đóng trình duyệt.")


if __name__ == "__main__":
    main()
