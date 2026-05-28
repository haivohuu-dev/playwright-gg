"""
init-login.py — Đăng nhập TikTok bằng Username + Password, có:
  - Đọc credentials từ biến môi trường (file .env)
  - Lưu / nạp lại session (storage_state) để không phải đăng nhập lại
  - Tự động phát hiện session hết hạn và đăng nhập lại
  - Bypass bot-detection bằng playwright_stealth + hành vi giống người

Cách dùng:
  1. Sao chép .env.example thành .env và điền TIKTOK_USERNAME / TIKTOK_PASSWORD
  2. Chạy:  python init-login.py

File này độc lập, KHÔNG phụ thuộc vào init-auth.py / init-search-gg.py / main.py.
"""

import os
import sys
import time
import random
from pathlib import Path

# pyrefly: ignore [missing-import]
from dotenv import load_dotenv
# pyrefly: ignore [missing-import]
from playwright.sync_api import sync_playwright, Page, BrowserContext, TimeoutError as PWTimeoutError
# pyrefly: ignore [missing-import]
from playwright_stealth import Stealth


# ----- Cấu hình mã hóa UTF-8 cho console (giữ tiếng Việt có dấu) -----
if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")


# ----- Hằng số -----
STORAGE_STATE_PATH = "tiktok_auth_state.json"
HOME_URL = "https://www.tiktok.com/foryou"
LOGIN_URL = "https://www.tiktok.com/login/phone-or-email/email"

# Một số viewport phổ biến trên màn hình thật (chống fingerprint cố định)
COMMON_VIEWPORTS = [
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
    {"width": 1600, "height": 900},
    {"width": 1920, "height": 1080},
]

REAL_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ----- Tiện ích hành vi giống người -----
def human_pause(min_s: float = 0.6, max_s: float = 1.6) -> None:
    """Dừng ngẫu nhiên trong khoảng [min_s, max_s] giây để giả lập độ trễ con người."""
    time.sleep(random.uniform(min_s, max_s))


def human_type(locator, text: str) -> None:
    """Gõ từng phím với delay ngẫu nhiên 80-180ms (giống tốc độ gõ thật)."""
    locator.click()
    human_pause(0.3, 0.8)
    # press_sequentially nhận một delay cố định, nên ta gõ theo từng ký tự
    # với delay biến thiên để giống người dùng thật hơn
    for ch in text:
        locator.type(ch, delay=random.randint(70, 170))
    human_pause(0.4, 0.9)


def human_mouse_jiggle(page: Page) -> None:
    """Di chuyển chuột tới một điểm ngẫu nhiên trên màn hình."""
    try:
        viewport = page.viewport_size or {"width": 1280, "height": 720}
        x = random.randint(100, max(101, viewport["width"] - 100))
        y = random.randint(100, max(101, viewport["height"] - 100))
        page.mouse.move(x, y, steps=random.randint(8, 20))
    except Exception:
        pass


# ----- Kiểm tra session -----
def is_session_valid(page: Page) -> bool:
    """
    Truy cập trang For You và xác định session còn hợp lệ hay không.
    TikTok sẽ redirect về /login nếu session hết hạn hoặc chưa đăng nhập.
    """
    print("Đang kiểm tra tính hợp lệ của phiên đăng nhập...")
    try:
        page.goto(HOME_URL, wait_until="domcontentloaded", timeout=30000)
        human_pause(2.5, 4.0)
    except PWTimeoutError:
        print("[CẢNH BÁO] Không tải được trang để kiểm tra session, coi như hết hạn.")
        return False

    current_url = page.url.lower()
    # Nếu URL chứa "login" hoặc "signup" tức là TikTok đã đẩy về trang đăng nhập
    if "/login" in current_url or "/signup" in current_url:
        print(f">>> Session hết hạn. URL hiện tại: {current_url}")
        return False

    # Kiểm tra bổ sung: tìm nút "Log in" trên header (chỉ xuất hiện khi chưa login)
    try:
        login_button = page.locator(
            "button:has-text('Log in'), a:has-text('Log in')"
        ).first
        if login_button.is_visible(timeout=2500):
            print(">>> Phát hiện nút 'Log in' trên trang — session chưa hợp lệ.")
            return False
    except Exception:
        pass

    print(">>> Session hợp lệ, bỏ qua bước đăng nhập.")
    return True


# ----- Luồng đăng nhập -----
def _handle_captcha_if_present(page: Page) -> None:
    """
    Phát hiện slider captcha của TikTok. Nếu có, dừng để người dùng xử lý thủ công.
    """
    captcha_selectors = [
        ".captcha_verify_container",
        "div[id*='captcha']",
        "iframe[src*='captcha']",
    ]
    for sel in captcha_selectors:
        try:
            if page.locator(sel).first.is_visible(timeout=1500):
                print("\n" + "!" * 60)
                print("[CHÚ Ý] TikTok đang hiện CAPTCHA xác minh.")
                print(">>> Vui lòng giải thủ công trên trình duyệt.")
                print(">>> Sẽ chờ 90 giây trước khi tiếp tục...")
                print("!" * 60 + "\n")
                time.sleep(90)
                return
        except Exception:
            continue


def login_tiktok(page: Page, username: str, password: str) -> None:
    """
    Thực hiện luồng đăng nhập TikTok bằng Username + Password.
    """
    print("Đang điều hướng tới trang đăng nhập TikTok...")
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
    human_pause(2.0, 3.5)

    # Mặc định trang /login/phone-or-email/email là tab Email. Cần click sang Username.
    print("Đang chuyển sang tab 'Username / Email'...")
    # Link nằm dưới form: "Log in with email or username"
    # Tuy nhiên trang này thường đã ở form username/email — tìm input đầu tiên có name 'username'
    # Nếu không thấy input username thì click link chuyển tab
    username_input = page.locator("input[name='username']")
    try:
        username_input.wait_for(state="visible", timeout=5000)
    except PWTimeoutError:
        # Thử click link chuyển sang "Log in with email/username"
        switch_link = page.locator(
            "a:has-text('Log in with email or username'), "
            "a:has-text('Use phone / email / username')"
        ).first
        try:
            switch_link.click(timeout=5000)
            human_pause(1.0, 2.0)
        except Exception:
            pass
        username_input = page.locator("input[name='username']")
        username_input.wait_for(state="visible", timeout=15000)

    human_mouse_jiggle(page)

    print(f"Đang điền username: {username}")
    human_type(username_input, username)

    print("Đang điền password...")
    password_input = page.locator("input[type='password']")
    password_input.wait_for(state="visible", timeout=10000)
    human_type(password_input, password)

    human_mouse_jiggle(page)
    human_pause(0.8, 1.5)

    print("Đang click nút Log in...")
    # Nút submit có thể là button[type=submit] hoặc button có text "Log in"
    login_btn = page.locator(
        "button[type='submit'], button:has-text('Log in')"
    ).first
    login_btn.wait_for(state="visible", timeout=10000)
    login_btn.click()

    print("Đang chờ phản hồi từ TikTok (có thể mất 5-15 giây)...")
    human_pause(4.0, 6.0)

    # Kiểm tra captcha xuất hiện sau khi bấm Login
    _handle_captcha_if_present(page)

    # Chờ điều hướng khỏi trang /login
    try:
        page.wait_for_url(
            lambda url: "/login" not in url.lower(),
            timeout=60000,
        )
    except PWTimeoutError:
        # Có thể vẫn còn ở /login nếu có captcha khó hoặc sai mật khẩu
        current = page.url
        raise RuntimeError(
            f"Không thoát được trang đăng nhập sau 60 giây. URL: {current}. "
            "Có thể sai mật khẩu hoặc bị chặn bằng captcha."
        )

    print(f"Đã thoát khỏi trang login. URL hiện tại: {page.url}")
    human_pause(2.0, 3.0)
    print("Đăng nhập TikTok thành công!")


# ----- Orchestrator -----
def main() -> None:
    print("=" * 60)
    print("  TIKTOK AUTO-LOGIN (init-login.py)")
    print("=" * 60)

    # 1) Nạp biến môi trường từ .env
    load_dotenv()
    username = os.environ.get("TIKTOK_USERNAME", "").strip()
    password = os.environ.get("TIKTOK_PASSWORD", "").strip()
    if not username or not password:
        print(
            "[LỖI] Thiếu TIKTOK_USERNAME hoặc TIKTOK_PASSWORD trong biến môi trường.\n"
            "      Hãy sao chép .env.example thành .env và điền thông tin đăng nhập."
        )
        sys.exit(1)

    storage_exists = Path(STORAGE_STATE_PATH).is_file()
    viewport = random.choice(COMMON_VIEWPORTS)

    # 2) Khởi động Playwright qua context manager Stealth
    # Stealth().use_sync(p) tự động hook browser.new_context / browser.new_page
    # để áp toàn bộ evasion scripts (navigator.webdriver, plugins, WebGL, ...).
    with Stealth().use_sync(sync_playwright()) as p:
        print("Đang khởi chạy Google Chrome (channel='chrome') với cấu hình ẩn danh...")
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

        # Thử nạp session cũ nếu file tồn tại
        context: BrowserContext
        used_existing_session = False
        if storage_exists:
            try:
                print(f"Phát hiện file session '{STORAGE_STATE_PATH}'. Đang nạp...")
                context = browser.new_context(
                    storage_state=STORAGE_STATE_PATH, **context_args
                )
                used_existing_session = True
            except Exception as e:
                print(f"[CẢNH BÁO] File session lỗi ({e}). Tạo context trống mới.")
                context = browser.new_context(**context_args)
        else:
            print(f"Chưa có '{STORAGE_STATE_PATH}'. Sẽ đăng nhập mới.")
            context = browser.new_context(**context_args)

        # Lớp anti-bot bổ sung (cộng với những gì Stealth() đã áp)
        context.add_init_script(
            """
            // Đảm bảo webdriver luôn undefined kể cả khi Stealth bỏ sót
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            // Giả lập số nhân CPU thực
            Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
            // Giả lập deviceMemory phổ biến trên máy thật
            Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
            """
        )

        page = context.new_page()

        try:
            session_ok = False
            if used_existing_session:
                session_ok = is_session_valid(page)

            if not session_ok:
                print("\n>>> Tiến hành đăng nhập mới...")
                login_tiktok(page, username, password)

                # Sau khi login thành công → điều hướng về For You để chốt trang chủ
                print(f"Đang chuyển tới trang chủ: {HOME_URL}")
                page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45000)
                human_pause(2.0, 3.5)

                # Lưu session để lần sau không phải đăng nhập lại
                context.storage_state(path=STORAGE_STATE_PATH)
                print(f">>> Đã lưu session mới vào '{STORAGE_STATE_PATH}'.")
            else:
                # Session hợp lệ → vẫn đảm bảo đang ở trang chủ
                if page.url.rstrip("/") != HOME_URL.rstrip("/"):
                    page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45000)
                    human_pause(1.5, 2.5)

                # Cập nhật lại storage_state để gia hạn cookies mới nhất
                context.storage_state(path=STORAGE_STATE_PATH)
                print(f">>> Đã cập nhật session mới nhất vào '{STORAGE_STATE_PATH}'.")

            print("\n" + "=" * 60)
            print("HOÀN TẤT! Trình duyệt đang ở trang chủ TikTok.")
            print("Nhấn Enter trong cửa sổ terminal này để đóng trình duyệt...")
            print("=" * 60)
            input("> ")

        except Exception as e:
            error_screenshot = "playwright_tiktok_error.png"
            try:
                page.screenshot(path=error_screenshot, full_page=True)
                print(f"[LỖI] Đã chụp ảnh màn hình lỗi: '{error_screenshot}'")
            except Exception:
                pass
            print(f"[LỖI] Quá trình đăng nhập gặp sự cố: {e}")
            raise

        finally:
            browser.close()
            print("Đã đóng trình duyệt.")


if __name__ == "__main__":
    main()
