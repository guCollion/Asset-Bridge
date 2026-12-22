# Asset Bridge

制作：孤克恩guCollion

Asset Bridge 是 Windows 上的本地 FBX 传输工具。它连接建模软件和游戏引擎，无需 AI 服务。

| 软件 | 支持的操作 |
| --- | --- |
| Blender、3ds Max、Maya | 互传静态 FBX。Maya 为预览功能，仅做过模拟测试 |
| Unity | 导入、同步更新、从项目或场景发回建模软件 |
| Unreal Engine、Godot | 接收模型和同步更新 |

## 第一次使用

先按下方步骤构建安装器，或使用 Windows 完整包内的 AssetBridge-Setup.exe。保存工作并关闭相关软件，勾选需要的插件，核对目录后安装。详见[快速开始](快速开始.txt)和[手动安装](手动安装.txt)。

在 Blender 的 Asset Bridge 面板连接本机后，在 Unity 里右键项目中的静态 FBX，选择 Asset Bridge → 发送到 Blender。修改网格，选中绑定物体，在 Blender 的 Unity 页点击「同步更新」。

回写会更新整个源 FBX。请保留物体名称、父级和材质槽顺序。多人协作时先同步项目文件。插件只能检测本机已有的变化。同步备份保存在 `%LOCALAPPDATA%\AssetBridge\Backups\Unity`。

## 从源码构建

在 Windows 上安装 Python 3，并确认系统包含 64 位 .NET Framework 4.x 的 C# 编译器。在本目录打开 PowerShell，运行

```powershell
python build.py build
```

生成的安装器、插件载荷和 Blender 独立插件位于 build 目录。建模软件适配代码在 asset_bridge_suite 中，宿主入口和引擎插件在 hosts 中。安装器由 Installer.cs、Maintenance.cs 和 Window.cs 构成。

## 开源许可

Copyright (C) 2026 孤克恩guCollion

SPDX-License-Identifier: GPL-3.0-only

Asset Bridge 的安装器、构建脚本和各插件的自有代码采用 [GNU GPL 第 3 版](LICENSE)。允许使用、修改和商用。向他人分发时请保留版权和许可声明，按协议提供对应源码，并标明所作修改。软件按现状提供，不提供担保。

授权只涵盖上述代码。Windows 完整包中的示例模型、外部软件及第三方资产不在本授权范围内。源码包不包含建模软件或游戏引擎。使用这些软件时请遵守各自的许可条款。
