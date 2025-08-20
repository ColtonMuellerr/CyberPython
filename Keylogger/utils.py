import os
import sys
import ctypes

def get_log_path():
    temp_dir = os.path.expanduser("D:\\CyberPython\\Keylogger\\keylogtxts")
    return os.path.join(temp_dir, "keylog2.txt")

def hide_console():
    if sys.platform == "win32":
        ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
