# BingWallpaper - Bing 4K 桌面壁纸 (Windows 10)

从必应每日壁纸下载最近 7 天的高清 4K 图片，自动设为桌面壁纸。

数据源思路来自 [niumoo/bing-wallpaper](https://github.com/niumoo/bing-wallpaper)：
使用 Bing `HPImageArchive` 接口并带 `uhd=1&uhdwidth=3840&uhdheight=2160` 参数，
取回 3840x2160 的 UHD 原图地址。

## 功能

- 下载最近 7 天的必应壁纸，4K UHD 版
- 图片保存在本地文件夹：`图片\BingWallpapers`（`%USERPROFILE%\Pictures\BingWallpapers`）
- 只保留最近 7 天，超出的图片在每次同步时自动删除
- 启动/同步后自动把当天图片设置为桌面壁纸
- 主界面左右分半：左半是最近 7 天的小图（2 列排列），用鼠标点哪张就把哪张设为壁纸；
  右半显示被选中图片的信息（日期、标题、内容/拍摄地、作者、版权、文件与分辨率），
  点「详情链接」会在浏览器里打开必应的详情页
- 软件内用「上一张 / 下一张」按钮或键盘左右方向键，在最近 7 天图片之间切换，
  切换后立即设为桌面壁纸
- 可勾选开机自启：登录 Windows 后在后台同步并设置当天壁纸，不弹窗口
- 单实例：已经打开时再双击，不会多开一个，而是把已打开的窗口调到最前面
- 托盘常驻：点窗口右上角关闭按钮只是最小化到系统托盘，不退出；
  双击托盘图标重新显示窗口；只有在托盘图标上右键选「退出」才是真的关闭
- 市场可选 `en-US` / `zh-CN`

## 使用

到本仓库的 Releases 页下载 `BingWallpaper.exe`，双击运行即可，无需安装。

- 左右切换：按钮或 `←` / `→`
- 立即同步：重新拉取最近 7 天并设置今日壁纸
- 开机自启：勾选后写入当前用户注册表 `HKCU\...\Run`，取消勾选即移除

## 本地编译

```bat
pip install -r requirements.txt
pyinstaller --onefile --windowed --name BingWallpaper --collect-all PIL main.py
```

产物在 `dist\BingWallpaper.exe`。GitHub Actions 会在推送 `v*` 标签或手动触发时
自动在 Windows 上编译并发布到 Release 页。

## 结构

- `main.py` - Windows 界面、设置壁纸、开机自启
- `bing_core.py` - 与平台无关的核心逻辑：拉取列表、下载 4K、只保留 7 天的清理
