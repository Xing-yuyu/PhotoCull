"""Headless integration test: generate media, exercise core + GUI. Run with venv python."""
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
    print("scanned:", [f.name for f in files])
    assert len(files) == 6, files

    img, info = imageload.load_image(TMP / "IMG_0001.jpg")
    assert img is not None and not img.isNull(), info
    print("jpg ok:", img.width(), "x", img.height(), "->", info["color"])

    img2, _ = imageload.load_image(TMP / "IMG_0002.png")
    assert img2 is not None and not img2.isNull()
    print("png ok:", img2.width(), "x", img2.height())

    for name in ["CLIP_0003.mp4", "CLIP_0004.mov", "CLIP_0005.mts", "CLIP_0006.avi"]:
        meta = video.probe_video(str(TMP / name))
        arr = video.decode_single_frame(str(TMP / name), meta, 0.2)
        assert arr is not None, name
        assert arr.shape[0] > 0 and arr.shape[1] > 0
        print(f"video ok: {name} {meta['width']}x{meta['height']} "
              f"{meta['pix_fmt']} fps={meta['fps']:.2f} frame={arr.shape}")

    # verify playback frame iterator (SDR) yields copies
    meta = video.probe_video(str(TMP / "CLIP_0003.mp4"))
    frames = list(video.iter_frames(str(TMP / "CLIP_0003.mp4"), meta, 0.0))
    assert len(frames) >= 2, len(frames)
    print("iter_frames count:", len(frames), "first pts:", round(frames[0][0], 3))

    # classifier
    cl = classify.Classifier()
    dst, err = cl.move_to(TMP / "IMG_0001.jpg", "waste")
    assert dst and not err, err
    assert Path(dst).parent.name == "废片"
    print("classify ->", Path(dst).name, "in", Path(dst).parent.name)
    restored, err2 = cl.undo_last()
    assert restored and not err2, err2
    assert Path(restored).parent == TMP
    print("undo ->", Path(restored).name)


def test_gui():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from photocull.model import FileItem
    from photocull.ui.mainwindow import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    items = [FileItem(str(p)) for p in sorted(TMP.iterdir()) if p.is_file()]
    win._load_items(items)
    win.show()

    frames = [0]
    results = {}

    def begin_play():
        win.go_to(0)  # CLIP_0003.mp4 (2s)
        win.player.frameReady.connect(lambda _img: frames.__setitem__(0, frames[0] + 1))
        win.player.play()
        QTimer.singleShot(900, check_play)

    def check_play():
        results["pos_after_play"] = win.player.position()
        results["frames"] = frames[0]
        print("after 0.9s play: pos=", round(results["pos_after_play"], 2),
              "frames=", results["frames"])
        assert results["pos_after_play"] > 0.2
        assert results["frames"] > 0
        win.player.pause()
        QTimer.singleShot(80, do_seek)

    def do_seek():
        win.player.seek(1.0, keep_playing=False)
        results["pos_after_seek"] = win.player.position()
        QTimer.singleShot(250, do_step)

    def do_step():
        win.player.step(1)
        results["pos_after_step"] = win.player.position()
        QTimer.singleShot(200, finish)

    def finish():
        # 速度调节
        win.player.set_speed(2.0)
        results["speed"] = win.player.speed()
        # 分类 + 撤销
        win.classify(2)
        results["after_classify"] = len(win.items)
        win.undo()
        results["after_undo"] = len(win.items)
        # 导航到第一张图片，验证异步解码后能显示（覆盖 wanted 门控逻辑）
        idx = next(i for i, it in enumerate(win.items) if not it.is_video)
        win.go_to(idx)
        QTimer.singleShot(600, check_image)

    def check_image():
        img = win.viewer.image()
        results["image_shown"] = img is not None and not img.isNull()
        print("GUI+playback OK, items:", len(win.items),
              "image_shown:", results["image_shown"])
        win.shutdown()
        app.quit()

    QTimer.singleShot(400, begin_play)
    app.exec()

    assert results["pos_after_seek"] == 1.0
    assert results["pos_after_step"] > 1.0
    assert results["speed"] == 2.0
    assert results["after_classify"] == 5
    assert results["after_undo"] == 6
    assert results["image_shown"] is True


if __name__ == "__main__":
    make_media()
    test_core()
    test_gui()
    print("ALL TESTS PASSED")
