# 照片视频筛选器 PhotoCull

一款用于**快速筛选拍摄素材**的桌面工具，面向摄影师/摄像师整理大量照片与视频。核心目标是：

1. **色彩正确**（首要保证）——照片走 ICC 色彩管理、RAW 走 libraw 相机白平衡，
   视频按流的矩阵/传递函数/范围做正确转换，HDR 自动色调映射。
2. **切换快**——后台预加载相邻照片（解码进内存）与相邻视频首帧，减少等待。
3. **快速分类**——按一下按键把当前素材移入 `废片 / 非正式 / 可用` 三个同目录子文件夹。

## 支持的格式

| 类型 | 格式 |
|------|------|
| 普通图片 | JPG/JPEG、PNG、TIFF、BMP、WebP、GIF 等（Pillow 支持）；HEIC/AVIF 需另装 `pillow-heif` / `pillow-avif-plugin` |
| RAW | RAW、DNG、CR2、**CR3**、NEF、ARW、RAF、ORF、RW2、PEF 等（libraw/rawpy 支持） |
| 视频 | AVI、MOV、MP4、**MTS/M2TS**、MKV、WMV、MPG、WebM 等（FFmpeg/PyAV 支持） |

## 环境要求

- Windows 10/11（64 位）
- 系统已安装 [FFmpeg](https://www.gyan.dev/ffmpeg/builds/)（`ffmpeg`、`ffprobe` 在 PATH 中，
  或通过环境变量 `PHOTOCULL_FFMPEG` / `PHOTOCULL_FFPROBE` 指定路径）
- 首次运行会自动创建虚拟环境并安装 Python 依赖

> 注意：请使用 python.org 官方 Python 3.11+ 创建环境（`run.bat` 优先用 `py -3`）。
> 不建议用 Anaconda 打包的 Python，其自带的旧版 MSVC 运行库会与 Qt 6.12 冲突。

## 安装与运行

```bat
cd /d F:\photoviewer
run.bat
```

首次运行会自动 `python -m venv venv` 并安装 `requirements.txt`。之后直接双击 `run.bat`。

也可以手动安装：

```bat
py -3 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe -m photocull.app
```

## 使用说明

1. 点击「打开文件夹」（或 `Ctrl+O`）选择素材目录（**递归**扫描子目录）。
2. 用 `←` / `→` 切换上一个/下一个素材。
3. 按 `1` / `2` / `3` 把当前素材移入 `废片` / `非正式` / `可用`（在素材所在目录下创建），
   移动后自动跳到下一个。`Z` 撤销，`I` 查看照片信息。
4. 底部胶片条显示缩略图，点击可跳转；**胶片条上沿可上下拖动调整高度**。
5. 全部筛选完成后会显示「筛完啦~休息一下吧~」提示屏。

### 键盘快捷键

| 按键 | 功能 |
|------|------|
| `←` / `→` | 上一个 / 下一个文件 |
| `Space` | 视频：播放/暂停；图片：下一个 |
| `1` / `2` / `3` | 移到 废片 / 非正式 / 可用 |
| `Z` | 撤销上次分类 |
| `I` | 查看照片信息（EXIF / 视频参数） |
| `J` / `L` | 视频：后退 / 前进 5 秒 |
| `Shift+←/→` | 视频：精细后退 / 前进 0.5 秒 |
| `,` / `.` | 视频：逐帧后退 / 前进 |
| `[` / `]` | 视频：减速 / 加速（0.25x–8x） |
| `+` / `-` | 放大 / 缩小 |
| `0` | 适应窗口 |
| `Ctrl+1` | 100%（实际像素） |
| 双击 / 拖拽 | 切换适应·100% / 平移 |
| `R` / `Shift+R` | 图片：顺时针 / 逆时针旋转 90° |
| `F11` / `Esc` | 全屏 / 退出全屏 |
| `Ctrl+O` | 打开文件夹 |
| `H` | 显示帮助 |

## 色彩正确性说明

- **普通图片**：读取嵌入 ICC（如 AdobeRGB/ProPhoto）通过 LittleCMS2 转换到 sRGB；
  无 ICC 视为 sRGB；JPEG 的 EXIF 方向自动应用。
- **RAW**：libraw 解码，使用**相机白平衡**输出 sRGB（接近机内直出观感）。
- **视频（SDR）**：读取流的 `color_space / color_transfer / color_primaries / color_range`，
  用 libswscale 选对 BT.709/BT.601 矩阵与有限/全范围进行 YUV→RGB。
- **视频（HDR，PQ/HLG）**：`zscale→linear + tonemap(hable) + zscale→bt709` 做色调映射后显示。
- 视频帧显示时应用旋转元数据（iPhone 竖拍等）。

## 内存预加载

- 照片：后台线程把当前项前后各 **100 张**（可配置）照片解码进内存缓存；默认**内存无上限**，
  需要限制时通过 `--max-memory` 传参（超出后按 LRU 淘汰最久未用的一张）。
- 视频：后台预解码前后视频的首帧（poster）与胶片条缩略图，切到视频时立即显示首帧。
- 视频播放帧在 1920px 宽度上限下解码以保证流畅，暂停精确定位时按原始分辨率显示。

## 命令行参数

```bat
venv\Scripts\python.exe -m photocull.app [选项] [素材文件夹]
```

| 参数 | 默认 | 说明 |
|------|------|------|
| `--preload N` / `-p N` | 100 | 向前/向后各预加载 N 个文件（共约 2N 个） |
| `--max-memory SIZE` / `-m SIZE` | 无限制 | 内存缓存上限，如 `2G`、`512M`、`2000000000`；`0`/`none`/`unlimited` 表示无限制 |
| `folder` | — | 启动时直接打开该素材文件夹（省去手动选择） |

示例：

```bat
:: 默认：预加载 100 张、内存无限制，启动即打开 D:\素材
run.bat "D:\素材"

:: 预加载 200 张，内存上限 8GB
run.bat --preload 200 --max-memory 8G "D:\素材"

:: 预加载 50 张，内存上限 512MB
venv\Scripts\python.exe -m photocull.app -p 50 -m 512M
```

可用环境变量微调：

| 变量 | 默认 | 说明 |
|------|------|------|
| `PHOTOCULL_PLAYBACK_MAX` | 1920 | 播放解码宽度上限 |
| `PHOTOCULL_POSTER_MAX` | 1280 | 视频首帧宽度 |
| `PHOTOCULL_FFMPEG` / `PHOTOCULL_FFPROBE` | `ffmpeg`/`ffprobe` | 指定 FFmpeg 路径 |

## 已知限制

- 视频预览**不含音频**（本工具聚焦画面筛选）。
- HDR 视频的色调映射为最佳努力（hable），极端场景下观感可能略偏。
- 逐帧步进在 SDR 视频上是精确的；HDR 视频的跳转按关键帧近似。
