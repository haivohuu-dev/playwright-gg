import os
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

def search_google_and_navigate(page):
    """
    Thực hiện luồng tìm kiếm trên Google, click kết quả đầu tiên và điều hướng vào trang tài liệu (Docs)
    """
    # Chuyển sang trang Google.com để tìm kiếm
    print("\nĐang truy cập Google.com để thực hiện tìm kiếm...")
    page.goto("https://www.google.com")
    page.wait_for_load_state("domcontentloaded")
    time.sleep(random.uniform(1.0, 2.0))
    
    # Xử lý các nút đồng ý Cookie nếu có
    consent_buttons = [
        "button:has-text('Chấp nhận tất cả')",
        "button:has-text('Accept all')",
        "button:has-text('I agree')",
        "button:has-text('Tôi đồng ý')"
    ]
    for btn in consent_buttons:
        try:
            locator = page.locator(btn)
            if locator.is_visible(timeout=1000):
                print(f"Phát hiện bảng yêu cầu đồng ý Cookie. Đang click '{btn}'...")
                locator.click()
                time.sleep(random.uniform(1.0, 1.5))
                break
        except Exception:
            pass

    # Tìm ô tìm kiếm
    print("Đang tìm ô nhập tìm kiếm...")
    search_box = page.locator("[name='q']")
    search_box.wait_for(state="visible", timeout=10000)
    search_box.click()
    time.sleep(random.uniform(0.5, 1.0))
    
    # Nhập từ khóa
    search_query = "playwright python"
    print(f"Đang nhập từ khóa tìm kiếm: '{search_query}'...")
    search_box.press_sequentially(search_query, delay=150)
    time.sleep(random.uniform(0.8, 1.5))
    
    # Nhấn Enter để bắt đầu tìm kiếm
    print("Đang nhấn Enter để bắt đầu tìm kiếm...")
    search_box.press("Enter")
    
    # Chờ trang kết quả hiển thị
    print("Đang tải kết quả tìm kiếm...")
    
    # Kiểm tra xem có gặp màn hình xác thực CAPTCHA (sorry/index) không
    if "sorry/index" in page.url:
        raise Exception("Bị Google chặn bởi mã CAPTCHA (Robot check). Vui lòng thử lại hoặc cấu hình thêm proxy.")
        
    page.wait_for_selector("h3", timeout=15000)
    time.sleep(2)
    
    # Lấy danh sách kết quả tìm kiếm tự nhiên
    search_results = page.locator("//a[.//h3]")
    count = search_results.count()
    
    print(f"\nTìm thấy {count} liên kết kết quả. Dưới đây là các kết quả đầu tiên:")
    print("="*60)
    
    displayed_count = 0
    for i in range(count):
        if displayed_count >= 5:
            break
            
        result_link = search_results.nth(i)
        title_locator = result_link.locator("h3")
        
        if title_locator.count() > 0:
            title = title_locator.first.inner_text()
            link = result_link.get_attribute("href")
            
            if title and link and link.startswith("http") and "google.com" not in link:
                displayed_count += 1
                print(f"{displayed_count}. Tiêu đề: {title}")
                print(f"   Đường dẫn: {link}")
                print("-" * 60)
    
    # Click vào kết quả đầu tiên để truy cập và vào trang Docs
    if count > 0:
        target_index = 0
        for idx in range(count):
            r_link = search_results.nth(idx)
            href = r_link.get_attribute("href") or ""
            if href.startswith("http") and "google.com" not in href:
                target_index = idx
                break

        first_result = search_results.nth(target_index)
        title = first_result.locator("h3").first.inner_text()
        print(f"\nĐang thực hiện click vào kết quả tìm kiếm đầu tiên: '{title}'...")
        first_result.click()
        page.wait_for_load_state("domcontentloaded")
        print(f"Đã mở trang web thành công. URL hiện tại: {page.url}")
        
        # Tìm và click vào Docs nếu chưa ở trang docs
        if "docs" not in page.url.lower():
            print("Đang tìm kiếm nút 'Docs' trên thanh điều hướng...")
            docs_link = page.locator("a:has-text('Docs'), a[href*='/docs']").first
            docs_link.wait_for(state="visible", timeout=10000)
            print("Đang click vào trang Docs...")
            docs_link.click()
            page.wait_for_load_state("domcontentloaded")
            print(f"Đã điều hướng thành công vào trang tài liệu (Docs). URL hiện tại: {page.url}")
        else:
            print("Trang hiện tại đã thuộc trang tài liệu (Docs).")
        
        # Click vào liên kết GitHub trên thanh điều hướng
        print("Đang tìm kiếm liên kết đi tới GitHub...")
        # Bộ chọn này tìm thẻ a có class docusaurus header-github-link hoặc có href chứa github.com
        github_link = page.locator("a.header-github-link, a[href*='github.com']").first
        github_link.wait_for(state="visible", timeout=10000)
        
        # Kiểm tra xem link có mở trong tab mới hay không (target="_blank")
        target_attr = github_link.get_attribute("target")
        if target_attr == "_blank":
            print("Phát hiện liên kết mở ở tab mới. Đang click...")
            with page.context.expect_page() as new_page_info:
                github_link.click()
            new_page = new_page_info.value
            new_page.wait_for_load_state("domcontentloaded")
            print(f"Đã chuyển hướng thành công tới GitHub (Tab mới). URL hiện tại: {new_page.url}")
        else:
            print("Đang click để đi tới trang GitHub...")
            github_link.click()
            page.wait_for_load_state("domcontentloaded")
            print(f"Đã chuyển hướng thành công tới GitHub. URL hiện tại: {page.url}")
    else:
        print("\nKhông tìm thấy kết quả tìm kiếm nào để có thể click.")

def main():
    # Kiểm tra xem có file auth_state.json không để chạy độc lập
    storage_state_path = "auth_state.json"
    
    with sync_playwright() as p:
        print("--- CHẠY ĐỘC LẬP: KỊCH BẢN TÌM KIẾM GOOGLE ---")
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
        
        # Tạo cấu hình context mới
        context_args = {
            "viewport": {"width": 1280, "height": 720},
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "locale": "vi-VN",
            "timezone_id": "Asia/Ho_Chi_Minh"
        }
        
        # Nạp trạng thái phiên đăng nhập cũ nếu có
        if os.path.exists(storage_state_path):
            print(f"Phát hiện file trạng thái đăng nhập '{storage_state_path}'. Tải phiên làm việc...")
            context_args["storage_state"] = storage_state_path
        else:
            print(f"[CẢNH BÁO] Không tìm thấy file '{storage_state_path}'. Chạy tìm kiếm ở chế độ khách...")
            
        context = browser.new_context(**context_args)
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()
        
        try:
            search_google_and_navigate(page)
            
            # Giữ trình duyệt mở để quan sát
            print("\n" + "="*60)
            print("Vui lòng nhấn Enter tại cửa sổ terminal này để đóng trình duyệt...")
            input("Nhấn Enter tại đây để thoát: ")
        except Exception as e:
            page.screenshot(path="playwright_search_error.png")
            print(f"[LỖI] Đã xảy ra lỗi trong quá trình tìm kiếm: {e}")
            raise e
        finally:
            browser.close()
            print("Đã đóng trình duyệt thành công!")

if __name__ == "__main__":
    main()
