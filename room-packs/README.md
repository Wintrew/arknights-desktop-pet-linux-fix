# 可选宿舍资源包

主程序自带 [142 套预设的清单与 JPG 预览图](../assets/rooms/)。每个主题对应一个 `v1/<主题 ID>.zip`，内含家具、房间外壳、原始摆放记录、静态网格和 WebP 贴图。每个包独立安装，同尺寸房间可共用已安装的家具。

## 离线安装

右键主控打开「基建宿舍」，点「导入 ZIP」直接选择单个主题包或 `Arknights-Rooms-2.9.1.zip` 合集，无需解压。已有的 2.9.0 合集也可继续使用。也可以将原名 ZIP 放入「资源文件夹」。该目录与「切换干员」共用，桌宠会在启动时和复制完成后自动检查，也可点「刷新资源」。安装后默认保留压缩包。[离线安装和清理说明](../README.md#离线安装干员和宿舍)

## 生成

在仓库根目录运行下列命令。构建机需有 NumPy、Pillow、桌宠运行环境和最新的原生库。输入目录为已整理的静态导出库，包含 `data/building_data.json`、`主题家具`、`通用资源`。每个主题目录需要 `主题与布局.json`、`资源对应.json` 及其引用的 GLB 和 PNG。

```powershell
$library = 'D:\ArknightsFurniture'
$packs = Join-Path $library 'room-packs\v1'
python packaging/build-room-packs.py $library --destination $packs
python packaging/build-room-packs.py $library --destination $packs --previews
$env:ARKNIGHTS_ROOM_PACKS = $packs
python -m unittest discover -s tests -p 'test_room*.py'
```

不指定 `--destination` 时输出至仓库的 `room-packs/v1`。第一步重新生成清单，第二步按清单校验所有 ZIP 并用桌宠渲染器生成预览。发布时，需将同一批 ZIP 按原名放到主分支的 `room-packs/v1/`，与清单和缩略图配套。仅发布桌宠可执行文件不会自动上传资源。

## 本地主题下载源

「下载资源」优先在环境变量 `ARKNIGHTS_ROOM_PACKS` 指定的本地目录及其 `v1` 子目录中查找。未指定时查找源码根目录或可执行文件同级的 `room-packs/v1`。没有本地包时尝试从项目 GitHub 下载。也可在编辑器内手动导入 ZIP。所有包均比对清单中的长度与 SHA-256，校验通过后才会替换已安装的文件。

Windows 下已安装的包位于 `%LOCALAPPDATA%\ArknightsDesktopPet\rooms\v1`，个人布置和已应用的快照分别保存在上级目录的 `layouts.json` 和 `selected.json`。切换主控不会切换房间。
