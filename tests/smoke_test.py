"""Headless 集成测试：生成媒体，验证核心解码 + GUI 新功能。用 venv python 运行。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TMP = Path(tempfile.mkdtemp(prefix="photocull_test_"))


def run(cmd):
    r = subprocess.run(cmd, capture_output=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")[-600:]
    return r


def make_media():
    ff = "ffmpeg"
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x336699:s=320x240:r=1",
         "-frames:v", "1", str(TMP / "IMG_0001.jpg")])
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=1",
         "-frames:v", "1", str(TMP / "IMG_0002.png")])
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
         "-color_trc", "bt709", "-color_primaries", "bt709", "-color_range", "tv",
         str(TMP / "CLIP_0003.mp4")])
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(TMP / "CLIP_0004.mov")])
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts",
         str(TMP / "CLIP_0005.mts")])
    run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=1",
         "-c:v", "mpeg4", "-f", "avi", str(TMP / "CLIP_0006.avi")])


def test_core():
    from photocull import classify, formats, imageload, video
    files = formats.scan_folder(TMP)
    assert len(files) == 6, files
    img, info = imageload.load_image(TMP / "IMG_0001.jpg")
    assert img is not None and not img.isNull(), info
    for name in ["CLIP_0003.mp4", "CLIP_0004.mov", "CLIP_0005.mts", "CLIP_0006.avi"]:
        meta = video.probe_video(str(TMP / name))
        arr = video.decode_single_frame(str(TMP / name), meta, 0.2)
        assert arr is not None, name
    cl = classify.Classifier()
    dst, err = cl.move_to(TMP / "IMG_0001.jpg", "1")
    assert dst and not err
    cl.undo_last()
    print("core OK")


def test_gui():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from photocull.ui.mainwindow import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow(preload=4)
    win.show()
    win.open_path(str(TMP))
    results = {}

    def stage1():
        assert len(win.all_items) == 6, len(win.all_items)
        # 导航到第一张图片并验证异步显示
        idx = next(i for i, it in enumerate(win.items) if not it.is_video)
        win.go_to(idx)
        QTimer.singleShot(600, stage2)

    def stage2():
        results["image_shown"] = win.viewer.image() is not None and not win.viewer.image().isNull()
        # 评分 + 色标
        win.set_stars(3)
        win.cycle_label()
        results["stars"] = win.ratings.stars(win.items[win.index].path)
        results["label"] = win.ratings.label(win.items[win.index].path)
        # 叠加层切换（不崩溃）
        win.toggle_grid()
        win.toggle_grid()
        win.toggle_clip()
        win.toggle_loupe()
        win.toggle_compare()
        win.toggle_compare()
        win.toggle_histogram()
        win.toggle_histogram()
        # 视频播放
        vid = next(i for i, it in enumerate(win.items) if it.is_video)
        win.go_to(vid)
        win.player.play()
        QTimer.singleShot(700, stage3)

    def stage3():
        results["pos"] = win.player.position()
        win.player.pause()
        # 分类 + 撤销
        win.classify(2)
        results["after_classify"] = len(win.all_items)
        win.undo()
        results["after_undo"] = len(win.all_items)
        print("GUI OK. image_shown:", results["image_shown"],
              "stars:", results["stars"], "label:", results["label"],
              "pos:", round(results["pos"], 2))
        win.shutdown()
        app.quit()

    QTimer.singleShot(800, stage1)
    app.exec()

    assert results["image_shown"] is True
    assert results["stars"] == 3
    assert results["label"] is not None
    assert results["pos"] > 0.1
    assert results["after_classify"] == 5
    assert results["after_undo"] == 6


if __name__ == "__main__":
    make_media()
    test_core()
    test_gui()
    print("ALL TESTS PASSED")
