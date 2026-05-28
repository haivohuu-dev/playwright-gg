import os
import sys
import time
import importlib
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

# Import các file kịch bản (do tên file có dấu gạch ngang nên sử dụng importlib)
init_auth = importlib.import_module("init-auth")
init_search_gg = importlib.import_module("init-search-gg")

def main():
    # Thông tin đăng nhập Google do người dùng cung cấp
    email = "gemini.ai.napa@gmail.com"
    password = "Haivo@Hello12#"
    
    storage_state_path = "auth_state.json"
    has_auth_file = os.path.exists(storage_state_path)
    
    with sync_playwright() as p:
        print("=== BẮT ĐẦU CHẠY LUỒNG LIÊN KẾT CHÍNH (MAIN.PY) ===")
        print("Đang khởi chạy trình duyệt Google Chrome...")
        
        # Khởi chạy Google Chrome thực tế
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
        
        # Cấu hình tham số cho context mới
        context_args = {
            "viewport": {"width": 1280, "height": 720},
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "locale": "vi-VN",
            "timezone_id": "Asia/Ho_Chi_Minh"
        }
        
        # Thử nạp file auth_state.json nếu tồn tại
        context = None
        if has_auth_file:
            try:
                print(f"Phát hiện file session '{storage_state_path}'. Thử khởi tạo với trạng thái này...")
                context_args["storage_state"] = storage_state_path
                context = browser.new_context(**context_args)
            except Exception as e:
                print(f"[CẢNH BÁO] File session '{storage_state_path}' bị lỗi hoặc không thể đọc: {e}")
                print("Sẽ khởi tạo một phiên trống mới để đăng nhập lại...")
                if "storage_state" in context_args:
                    del context_args["storage_state"]
                has_auth_file = False
                
        if not context:
            context = browser.new_context(**context_args)
            
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)
        
        page = context.new_page()
        
        try:
            needs_login = True
            
            # Nếu có file session, kiểm tra xem nó còn hoạt động tốt hay không
            if has_auth_file:
                print("Đang kiểm tra tính hợp lệ của trạng thái đăng nhập (Session)...")
                try:
                    # Truy cập trang quản lý tài khoản để kiểm tra trạng thái login
                    page.goto("https://myaccount.google.com/", timeout=15000)
                    page.wait_for_load_state("domcontentloaded")
                    time.sleep(2)
                    
                    # Nếu URL hiện tại không chứa trang đăng nhập (signin/InteractiveLogin) tức là session còn hạn
                    if "signin" not in page.url and "accounts.google.com" not in page.url:
                        print(">>> Session hợp lệ! Bỏ qua bước đăng nhập.")
                        needs_login = False
                    else:
                        print(">>> Session đã hết hạn hoặc không hợp lệ.")
                except Exception as e:
                    print(f"[CẢNH BÁO] Không thể xác thực session trực tuyến: {e}")
            
            # Bước 1: Thực hiện đăng nhập nếu cần
            if needs_login:
                print("\n>>> BƯỚC 1: Tiến hành đăng nhập Google mới...")
                init_auth.login_google(page, email, password)
                
                # Lưu đè lại trạng thái session mới ngay sau khi đăng nhập thành công
                context.storage_state(path=storage_state_path)
                print(f"Đã lưu/ghi đè trạng thái đăng nhập mới vào file '{storage_state_path}'")
            
            # Bước 2: Thực hiện tìm kiếm Google và điều hướng trang Docs
            print("\n>>> BƯỚC 2: Thực hiện tìm kiếm Google và truy cập trang Docs...")
            init_search_gg.search_google_and_navigate(page)
            
            # Lưu lại trạng thái session mới nhất trước khi giữ phiên mở
            context.storage_state(path=storage_state_path)
            print(f"\nĐã cập nhật trạng thái session mới nhất vào '{storage_state_path}'")
            
            # Giữ trình duyệt luôn mở để người dùng quan sát
            print("\n" + "="*60)
            print("ĐÃ HOÀN THÀNH LUỒNG LIÊN KẾT THÀNH CÔNG!")
            print("Trình duyệt đang được giữ lại để bạn kiểm tra.")
            print("Vui lòng nhấn Enter tại cửa sổ terminal này để đóng trình duyệt...")
            input("Nhấn Enter tại đây để thoát và đóng trình duyệt: ")
            
        except Exception as e:
            # Chụp ảnh màn hình lỗi
            error_screenshot = "playwright_main_flow_error.png"
            page.screenshot(path=error_screenshot)
            print(f"\n[LỖI] Đã xảy ra lỗi trong luồng chạy liên kết: {e}")
            print(f"[LỖI] Đã chụp ảnh màn hình lỗi tại: '{error_screenshot}'")
            raise e
            
        finally:
            # Đóng trình duyệt
            browser.close()
            print("Đã đóng trình duyệt thành công!")

if __name__ == "__main__":
    main()
