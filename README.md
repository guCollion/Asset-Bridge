# Asset Bridge

制作：孤克恩guCollion

**在建模软件之间互传静态 FBX，也能把改好的模型一键同步回游戏引擎。** 运行于 Windows，通过本机插件传输，无需 AI 服务。

比如，同事把一盏露营灯放进了 Unity，你想把灯罩做宽一点。右键场景里的灯，把它发到 Blender 或 3ds Max，改完点「同步更新」。Unity 会重新导入原来的 FBX，场景里的灯不用重新摆放。

## 支持哪些软件？

| 软件 | 发送与接收 |
| --- | --- |
| Blender、3ds Max | 两者可互传，也能接收 Unity 发来的模型并同步回去 |
| Maya | 预览功能，支持 FBX 互传和 Unity 回写，仅做过模拟测试 |
| Unity | 接收模型和更新，也能从项目或场景发回源 FBX |
| Unreal Engine、Godot | 接收建模软件发来的模型和更新，暂不支持反向发送 |

## 第一次使用

**[下载 Windows 完整包](https://github.com/guCollion/Asset-Bridge/releases/latest/download/Asset-Bridge-Windows.zip)**，解压后先阅读《使用前请先阅读》。已有安装的用户也可以用它更新插件。

1. 保存工作，关闭相关软件。打开 Windows 完整包中的 **AssetBridge-Setup.exe**。如果下载的是源码，请先按下方步骤构建安装器。
2. 勾选建模软件和对应的引擎项目，核对路径，点击「安装所选插件」。重新打开软件，按[快速开始](快速开始.txt)启用插件。也可以选择[手动安装](手动安装.txt)。

## 试一次 Unity → Blender → Unity

1. 在 Blender 的 3D 视图按 **N**，打开 **Asset Bridge → Unity**，点击「连接本机 · 接收 Unity 模型」。
2. 在 Unity 中右键项目里的 FBX 或场景里的模型，选择 **Asset Bridge → 发送到 Blender**。
3. 在 Blender 里修改网格，回到物体模式，选中绑定的模型，在 Unity 页点击「同步更新」。
4. 切回 Unity 查看结果。若关闭了自动刷新，点击 **Assets → Refresh**。保存 Blender 场景，下次可以继续编辑。

## 模型重名怎么办？

- 在同一场景中向同一个引擎项目发送模型时，已有绑定的名称不能重复使用。要修改原模型，选中它并点击「同步更新」。
- 换新场景后可以复用名称。目标目录已有同名静态 FBX 时，请核对路径，选择取消或先备份再覆盖。重新打开保存过的场景时，已有模型会保留绑定。
- 建模软件之间的「FBX 互传」会添加新物体，遇到同名物体会自动区分。两个物体可能在同一位置重叠。

## 多人接手同一模型

- **一次回写整个源 FBX**，即使只选中了一个子物体。Unity 场景里单独调整的属性不会一起传出。
- 反向编辑仅支持项目 Assets 目录里的二进制 FBX 7.x 静态网格。请保留物体名称、父级和材质槽顺序。
- 换电脑或换人前，通过版本管理同步 FBX、贴图和 .meta。插件只能检测本机已有的变化，无法发现同事还没提交的修改。
- 如果同步被拦截，先另存自己的工作，再从 Unity 接收最新模型。Unity 原文件备份位于 `%LOCALAPPDATA%\AssetBridge\Backups\Unity`。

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
