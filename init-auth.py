import sys
import time
import random
# pyrefly: ignore [missing-import]
from playwright.sync_api import sync_playwright

# Cấu hình mã hóa UTF-8 cho console để in được tiếng Việt có dấu trên Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        # Dự phòng cho các phiên bản Python cũ hơn 3.7
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

def login_google(page, email, password):
    """
    Thực hiện luồng đăng nhập vào tài khoản Google
    """
    # 1. Truy cập vào trang Đăng nhập của Google
    print("Đang điều hướng tới trang đăng nhập Google...")
    page.goto("https://accounts.google.com/signin")
    page.wait_for_load_state("domcontentloaded")
    time.sleep(random.uniform(1.5, 2.5))
    
    # 2. Điền địa chỉ Email
    print(f"Đang điền địa chỉ email: {email}")
    email_input = page.locator("input[type='email']")
    email_input.wait_for(state="visible", timeout=15000)
    email_input.click()
    time.sleep(random.uniform(0.5, 1.0))
    email_input.press_sequentially(email, delay=150)
    
    # Nhấn Next sau khi nhập email
    print("Đang click Tiếp theo (Email)...")
    next_btn = page.locator("#identifierNext")
    next_btn.click()
    
    # Chờ trang Google chuyển tiếp mượt mà sang giao diện nhập mật khẩu
    time.sleep(random.uniform(2.5, 3.5))
    
    # 3. Điền Mật khẩu
    print("Đang điền mật khẩu...")
    password_input = page.locator("input[type='password'], input[name='Passwd']")
    password_input.wait_for(state="visible", timeout=15000)
    password_input.click()
    time.sleep(random.uniform(0.5, 1.0))
    password_input.press_sequentially(password, delay=150)
    
    # Nhấn Next sau khi nhập mật khẩu
    print("Đang click Tiếp theo (Mật khẩu)...")
    pwd_next_btn = page.locator("#passwordNext")
    pwd_next_btn.click()
    
    # Chờ hệ thống xác thực tài khoản và xử lý đăng nhập
    print("Đang đợi xác thực từ hệ thống Google...")
    page.wait_for_load_state("networkidle")
    time.sleep(5)  # Chờ chuyển hướng trang
    
    # Kiểm tra xem có gặp màn hình thử thách bảo mật (ví dụ: Xác minh 2 bước, mã pin...)
    current_url = page.url
    print(f"URL hiện tại sau đăng nhập: {current_url}")
    
    if "signin/challenge" in current_url or "rejected" in current_url:
        print("\n[THÔNG BÁO] Google yêu cầu xác minh bảo mật hoặc phát hiện đăng nhập lạ.")
        print(">>> VUI LÒNG KIỂM TRA MÀN HÌNH TRÌNH DUYỆT VÀ HOÀN TẤT XÁC MINH THỦ CÔNG (NẾU CÓ). <<<")
        print("Đang chờ 30 giây để bạn xử lý thủ công...")
        time.sleep(30)
    else:
        print("Đăng nhập Google hoàn tất thành công.")

def main():
    # Thông tin đăng nhập Google do người dùng cung cấp
    email = "gemini.ai.napa@gmail.com"
    password = "Haivo@Hello12#"
    
    with sync_playwright() as p:
        print("--- CHẠY ĐỘC LẬP: KỊCH BẢN ĐĂNG NHẬP GOOGLE ---")
        browser = p.chromium.launch(
            headless=False,
            channel="chrome", 
            slow_mo=300,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-infobars"
            ]
        )
        
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="vi-VN",
            timezone_id="Asia/Ho_Chi_Minh"
        )
        
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)
        
        page = context.new_page()
        
        try:
            login_google(page, email, password)
            
            # Lưu lại trạng thái đăng nhập (cookies, local storage) vào file
            context.storage_state(path="auth_state.json")
            print("\nĐã lưu trạng thái đăng nhập (Session State) thành công vào: 'auth_state.json'")
            
        except Exception as e:
            error_screenshot = "playwright_auth_error.png"
            page.screenshot(path=error_screenshot)
            print(f"\n[LỖI] Đã xảy ra lỗi trong quá trình đăng nhập: {e}")
            raise e
            
        finally:
            browser.close()
            print("Đã đóng trình duyệt thành công!")

if __name__ == "__main__":
    main()
