"""PhotoCull 安装器：把内置应用复制到安装目录，并创建桌面/开始菜单快捷方式。"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

APP = "PhotoCull"
EXE = "PhotoCull.exe"


def _app_source() -> Path:
    base = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    return Path(base) / "app"


def _default_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / APP


def _create_shortcut(link: Path, target: Path):
    try:
        ps = ("$ws = New-Object -ComObject WScript.Shell; "
              f"$s = $ws.CreateShortcut('{link}'); "
              f"$s.TargetPath = '{target}'; "
              f"$s.WorkingDirectory = '{target.parent}'; "
              "$s.IconLocation = '" + str(target) + ",0'; $s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden",
                        "-Command", ps], capture_output=True, timeout=30)
    except Exception:
        pass


def _copy_tree(src: Path, dst: Path):
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        tgt = dst / rel
        if item.is_dir():
            tgt.mkdir(parents=True, exist_ok=True)
        else:
            tgt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, tgt)


def main():
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except Exception:
        return

    root = tk.Tk()
    root.withdraw()

    dest = _default_dir()
    if not messagebox.askyesno(
            APP, f"将 {APP} 安装到：\n\n{dest}\n\n点\"是\"继续；点\"否\"自定义安装目录。"):
        d = filedialog.askdirectory(title="选择安装目录", initialdir=str(Path.home()))
        if not d:
            return
        dest = Path(d) / APP

    src = _app_source()
    if not (src / EXE).exists():
        messagebox.showerror(APP, "安装包内未找到应用文件。")
        return

    try:
        dest.mkdir(parents=True, exist_ok=True)
        _copy_tree(src, dest)

        desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
        _create_shortcut(desktop / f"{APP}.lnk", dest / EXE)

        start_menu = (Path(os.environ.get("APPDATA", str(Path.home())))
                      / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        _create_shortcut(start_menu / f"{APP}.lnk", dest / EXE)
    except Exception as e:
        messagebox.showerror(APP, f"安装失败：{e}")
        return

    messagebox.showinfo(APP, f"安装完成！\n\n安装目录：{dest}\n已创建桌面和开始菜单快捷方式。")
    if messagebox.askyesno(APP, "是否立即运行 PhotoCull？"):
        subprocess.Popen([str(dest / EXE)])


if __name__ == "__main__":
    main()
