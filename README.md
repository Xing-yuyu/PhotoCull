# 照片视频筛选器 PhotoCull

一款用于**快速筛选拍摄素材**的桌面工具，面向摄影师/摄像师整理大量照片与视频。

核心能力：
1. **色彩正确**（首要保证）——照片走 ICC 色彩管理、RAW 走 libraw 相机白平衡，
   视频按流的矩阵/传递函数/范围做正确转换，HDR 自动色调映射。
2. **切换快**——磁盘缩略图缓存 + 内存预加载（向前优先）+ RAW 内嵌预览 + 渐进扫描。
3. **精细筛选**——分类文件夹 + 星级 + 色标 + 对比模式 + 时间轴 + 连拍分组。

## 支持的格式

| 类型 | 格式 |
|------|------|
| 普通图片 | JPG/JPEG、PNG、TIFF、BMP、WebP、GIF 等；HEIC/AVIF 需另装 `pillow-heif`/`pillow-avif-plugin` |
| RAW | RAW、DNG、CR2、**CR3**、NEF、ARW、RAF、ORF、RW2、PEF 等（libraw/rawpy） |
| 视频 | AVI、MOV、MP4、**MTS/M2TS**、MKV、WMV、MPG、WebM 等（FFmpeg/PyAV） |

## 功能一览

- **照片查看**：缩放/平移/旋转/适应·100%、直方图、过曝欠曝警告、局部放大镜、网格线（三分/中心）
- **视频查看**：播放/暂停、0.25x–8x 倍速（音频同步倍速）、±5s 快进快退、±0.5s 精细、逐帧、**音频播放**、进度条（分:秒:帧）、播放结束自动回开头、GPU 硬解自动回退
- **色彩正确**：ICC→sRGB、libraw 相机白平衡（可切 自动/日光，Pocket4K DNG 友好）、BT.709/601 矩阵与范围、HDR 色调映射
- **快速切换**：磁盘缩略图缓存、内存预加载（向前优先、默认无上限）、RAW 内嵌预览、渐进扫描
- **筛选**：自定义分类文件夹（1–9 键）、星级评分、色标、对比模式、过滤视图、排序、多次撤销、删除到回收站、复制/移动、导出 CSV
- **管理**：照片 EXIF 信息、时间轴视图、批量重命名、连拍分组、临时调色预览、会话记忆、崩溃日志、自动更新检查
- **界面**：可拖动胶片条、中英文切换、自定义快捷键、全屏

## 环境要求

- Windows 10/11（64 位）
- **免 FFmpeg 版**：视频预览需要系统已安装 [FFmpeg](https://www.gyan.dev/ffmpeg/builds/)（`ffmpeg`/`ffprobe` 在 PATH，或环境变量 `PHOTOCULL_FFMPEG`/`PHOTOCULL_FFPROBE`）
- **含 FFmpeg 版**：无需安装，开箱即用

## 运行（源码）

```bat
run.bat                          :: 首次自动建 venv 装依赖
venv\Scripts\python.exe -m photocull.app [选项] [文件夹]
```

命令行参数：

| 参数 | 默认 | 说明 |
|------|------|------|
| `--preload N` / `-p N` | 100 | 向前预加载数量（向后约为其 1/3） |
| `--max-memory SIZE` / `-m SIZE` | 无限制 | 内存缓存上限，如 `2G`/`512M`；`0`/`none`=无限制 |
| `folder` | — | 启动时直接打开 |

## 打包 exe（构建者）

```bat
pip install pyinstaller
:: 免 FFmpeg 单文件
python -m PyInstaller PhotoCull.spec --noconfirm --clean
:: 含 FFmpeg 单文件（需 C:\bin\ffmpeg.exe、ffprobe.exe）
set PHOTOCULL_BUNDLE_FFMPEG=1
python -m PyInstaller PhotoCull.spec --noconfirm --clean
:: 含 FFmpeg onedir 文件夹版
set PHOTOCULL_ONEDIR=1
python -m PyInstaller PhotoCull.spec --noconfirm --clean
```

产物：`dist/PhotoCull.exe`（免 FFmpeg）、`dist/PhotoCull_full.exe`（含 FFmpeg）、`dist/PhotoCull/`（onedir）。

## 快捷键

| 按键 | 功能 |
|------|------|
| `←` / `→` | 上一个 / 下一个文件 |
| `Space` | 视频：播放/暂停；图片：下一个 |
| `1` – `9` | 移到分类文件夹（可自定义） |
| `Alt+1..5` / `Alt+0` | 星级评分 / 清除 |
| `Alt+C` | 循环切换色标 |
| `Z` | 撤销分类 |
| `Del` | 移入回收站 |
| `C` | 对比模式 |
| `G` | 网格线 |
| `H` | 直方图窗口 |
| `B` | 过曝/欠曝警告 |
| `M` | 局部放大镜 |
| `T` | 时间轴视图 |
| `K` | 连拍分组（组内 ←/→ 切换） |
| `E` | 临时调色 |
| `I` | 照片信息（EXIF / 视频参数） |
| `J` / `L` | 视频：后退 / 前进 5 秒 |
| `Shift+←/→` | 视频：精细 0.5 秒 |
| `,` / `.` | 视频：逐帧 |
| `[` / `]` | 视频：倍速 |
| `+` / `-` / `0` | 缩放 / 适应窗口 |
| `Ctrl+1` | 100% 实际像素 |
| `R` | 旋转 90° |
| `W` | RAW 白平衡切换（相机→自动→日光，Pocket4K DNG 可用） |
| `F11` / `Esc` | 全屏 / 退出 |
| `Ctrl+O` | 打开文件夹 |
| `Ctrl+E` | 导出清单 CSV |
| `F2` | 批量重命名 |
| `F1` | 帮助 |

## 色彩正确性说明

- **图片**：嵌入 ICC（AdobeRGB/ProPhoto 等）经 LittleCMS2 转 sRGB；无 ICC 视为 sRGB；EXIF 方向自动应用。
- **RAW**：libraw 解码，相机白平衡 → sRGB（接近机内直出）；先显示内嵌预览，后台完整解码。
- **视频 SDR**：按流的矩阵/范围（BT.709/601、有限/全范围）正确 YUV→RGB（PyAV 高效 CPU 解码，播放限 1920px 宽）。
- **视频 HDR（PQ/HLG）**：`zscale→linear + tonemap(hable) + zscale→bt709`，FFmpeg CLI `-hwaccel auto` 自动选硬件解码并回退 CPU。

## 已知限制

- HDR 视频跳转按关键帧近似（SDR 精确）。
- 视频倍速 ≠1x 时静音（1x 才播放音频）。
- 删除使用系统回收站（`send2trash`）。
