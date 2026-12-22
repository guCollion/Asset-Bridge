"""Local Unity project discovery, path validation and guarded FBX writes."""
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

_INVALID = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_DEVICE = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)', re.I)


def asset_name(value):
    name = value.strip()
    if name.lower().endswith(".fbx"):
        name = name[:-4]
    if (not name or _INVALID.search(name) or name.startswith(".")
            or name.endswith((" ", ".", "~")) or _DEVICE.match(name)):
        raise ValueError("请换一个有效文件名，不要包含路径或特殊符号")
    return name + ".fbx"


def is_project(root):
    return ((root / "ProjectSettings" / "ProjectVersion.txt").is_file()
            and (root / "Assets").is_dir())


def destination(directory):
    """Accept a project root or an existing folder inside its Assets tree."""
    if not directory or not Path(directory).is_absolute():
        raise ValueError("请选择 Unity 项目或 Assets 下的文件夹")
    folder = Path(directory).resolve(strict=True)
    if not folder.is_dir():
        raise ValueError("请选择一个文件夹")
    if is_project(folder):
        folder = folder / "Assets"
    for part in (folder, *folder.parents):
        if part.name.lower() == "assets" and is_project(part.parent):
            root = part.parent
            try:
                folder.resolve().relative_to(root / "Assets")
            except ValueError:
                break
            if any(x.startswith(".") or x.endswith("~") or x.lower() == "editor"
                   for x in folder.relative_to(root).parts):
                raise ValueError("请避开隐藏文件夹、以 ~ 结尾的目录及 Editor 目录")
            return root, folder
    raise ValueError("目标必须在 Unity 项目的 Assets 目录内")


def recent_projects():
    """Read only Unity's recent project paths and Hub's default project directory."""
    candidates = []
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Unity Technologies\Unity Editor 5.x") as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, value, _ = winreg.EnumValue(key, i)
                    if name.startswith("RecentlyUsedProjectPaths-"):
                        if isinstance(value, bytes):
                            value = value.decode("utf8", "ignore").rstrip("\0")
                        if isinstance(value, str) and value:
                            candidates.append(Path(value))
        except OSError:
            pass
        try:
            config = Path(os.environ["APPDATA"]) / "UnityHub" / "projectDir.json"
            parent = Path(json.loads(config.read_text("utf-8-sig"))["directoryPath"])
            if parent.is_absolute() and not str(parent).startswith("\\\\"):
                candidates.extend(parent.iterdir())
        except (OSError, ValueError, KeyError, TypeError):
            pass
    found = []
    for path in candidates:
        try:
            if (path.is_absolute() and not str(path).startswith("\\\\")
                    and path not in found and is_project(path)):
                found.append(path)
        except (OSError, ValueError):
            continue
    return found


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def verify(path, previous):
    if not previous:
        if os.path.lexists(path) or os.path.lexists(str(path) + ".meta"):
            raise ValueError("同名 FBX 或 .meta 已存在，请换名或使用原绑定同步")
    else:
        if path.is_symlink() or not path.is_file():
            raise ValueError("原 FBX 已移动或丢失，已停止同步")
        if digest(path) != previous:
            raise ValueError("FBX 与上次记录不符，已保护原文件。请换名重新发送")


TEXTURE_TYPES = {".png", ".jpg", ".jpeg", ".bmp", ".tga", ".tif", ".tiff",
                 ".psd", ".exr", ".hdr", ".dds"}


def check_texture_name(name):
    if (Path(name).name != name or name.startswith(".") or _INVALID.search(name)
            or _DEVICE.match(name) or Path(name).suffix.lower() not in TEXTURE_TYPES):
        raise ValueError("不支持此贴图文件名或格式：" + name)


def publish_images(staged, path, known):
    source = staged.with_suffix(".fbm")
    if not source.is_dir():
        return known
    target = path.with_suffix(".fbm")
    if (target.resolve() != target or target.is_symlink()
            or (target.exists() and not target.is_dir())):
        raise ValueError("贴图目录无效，请换名后重试")
    if not known and (target.exists() or os.path.lexists(str(target) + ".meta")):
        raise ValueError("同名贴图目录已存在，请换名发送")
    pending = []
    updated = dict(known)
    for image in source.iterdir():
        check_texture_name(image.name)
        if image.is_symlink() or not image.is_file():
            raise ValueError("贴图来源无效")
        dest = target / image.name
        old = known.get(image.name, "")
        fingerprint = digest(image)
        if dest.is_symlink():
            raise ValueError("拒绝写入贴图链接")
        if old and dest.is_file() and digest(dest) == fingerprint:
            continue
        try:
            verify(dest, old)
        except ValueError as exc:
            raise ValueError("同名贴图已存在、被更改或已移走：" + image.name) from exc
        pending.append((image, dest, old))
        updated[image.name] = fingerprint
    if pending:
        target.mkdir(exist_ok=True)
        for image, dest, old in pending:
            verify(dest, old)
            commit(image, dest, old)
    return updated


def commit(source, path, previous):
    if previous:
        os.replace(source, path)
    elif os.name == "nt":
        os.rename(source, path)  # Windows refuses to replace an existing file.
    else:
        os.link(source, path)


def output_folder(directory, mode):
    if mode == "unity":
        return destination(directory)
    if mode != "exchange" or not directory or not Path(directory).is_absolute():
        raise ValueError("请选择现有的 FBX 交换文件夹")
    folder = Path(directory).resolve(strict=True)
    if not folder.is_dir():
        raise ValueError("请选择文件夹")
    if any(is_project(parent) for parent in (folder, *folder.parents)):
        raise ValueError("检测到 Unity 项目，请切换为 Unity 目标并选择 Assets 子目录")
    return folder, folder


def publish(path, previous, export, known, mode="unity", guid=""):
    if mode == "unity":
        import sys
        from ...unity_edit import publish as guarded
        return guarded(sys.modules[__name__], path, previous, export, known, guid)
    root, folder = output_folder(path.parent, mode)
    if path.suffix.lower() != ".fbx" or path.name != asset_name(path.name) or folder != path.parent:
        raise ValueError("绑定路径已失效，请重新选择目录")
    verify(path, previous)
    # Keep partial writes outside Assets, on the same volume as the destination.
    with TemporaryDirectory(prefix=".asset-bridge-", dir=root) as staging:
        staged = Path(staging) / path.name
        export(staged)
        with staged.open("rb") as f:
            if not f.read(23).startswith(b"Kaydara FBX Binary") or staged.stat().st_size < 256:
                raise ValueError("导出文件不完整，目标文件未更新")
        fingerprint = digest(staged)
        verify(path, previous)
        images = publish_images(staged, path, known)
        verify(path, previous)
        commit(staged, path, previous)
    return fingerprint, images
