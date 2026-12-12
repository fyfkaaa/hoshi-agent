import os
import site
import sys


if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
    for root in site.getsitepackages():
        for current, _, files in os.walk(root):
            if any(name.lower().endswith(".dll") for name in files):
                try:
                    os.add_dll_directory(current)
                except OSError:
                    pass
