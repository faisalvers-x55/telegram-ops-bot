"""Collect live information about the machine that runs the bot.

Author: Faisal Ahmed
"""

import platform

import psutil

GIB = 1024**3


def collect_sysinfo(disk_path):
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(disk_path))
    return {
        "Operating system": f"{platform.system()} {platform.release()}",
        "Architecture": platform.machine(),
        "Python": platform.python_version(),
        "Memory": f"{memory.used / GIB:.1f} / {memory.total / GIB:.1f} GB ({memory.percent:.0f}%)",
        "Disk": f"{disk.used / GIB:.1f} / {disk.total / GIB:.1f} GB ({disk.percent:.0f}%)",
    }
