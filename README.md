# 隐读 · 透明桌面读书器

Windows 透明悬浮读书器，支持 TXT、MD、EPUB、DOCX 和文字版 PDF 导入，滚轮/←→ 翻页、本机听书、阅读进度保存，以及在顶部工具栏用「🖊」直接吸取屏幕颜色作为背景色。

## 开发

```powershell
python -m unittest discover -s tests -q
```

打包需要 PyInstaller 和 PySide6；发布安装器时保留 `yin-reader-installer.exe` 和 `yin-reader-windows-x64.zip` 两个资产。
