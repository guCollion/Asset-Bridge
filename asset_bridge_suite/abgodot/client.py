"""Godot 4.3+ uses the native FBX importer. Never write editor import metadata."""
import os
import time
import uuid
import re
from pathlib import Path
from ..abue import transfer, protocol

def destination(directory):
    path = Path(directory)
    if not path.is_absolute() or str(path).startswith(('\\\\', '//')):
        raise ValueError("请选择本机的 Godot 项目文件夹")
    path = path.resolve(strict=True)
    if path.name == 'project.godot' and path.is_file():
        path = path.parent
    if path.is_dir():
        for root in (path, *path.parents):
            if (root / '.gdignore').exists():
                raise ValueError("Godot 会忽略这个目录，请选择其他文件夹")
            if (root / 'project.godot').is_file():
                return root, path
            if root.name.startswith('.'):
                break
    raise ValueError("请选择含 project.godot 的目录或项目内的普通文件夹")

def projects():
    result=[]
    cfg=Path(os.getenv("APPDATA",str(Path.home())))/'Godot'/'projects.cfg'
    try:
        for line in cfg.read_text('utf-8-sig').splitlines():
            if line.startswith('[') and line.endswith(']'):
                try:
                    root,_=destination(line[1:-1].strip('"'))
                    if root not in result:
                        result.append(root)
                except (ValueError,OSError):
                    pass
    except (ValueError,OSError):
        pass
    return result

def _receipt(root, uid):
    if not re.fullmatch('[a-f0-9]{32}', uid):
        raise ValueError("绑定编号无效")
    return protocol.local(root/'.asset_bridge'/(uid+'.json'))

def send(directory, filename, export_func):
    root,folder=destination(directory)
    path=folder/transfer.asset_name(filename)
    if os.path.lexists(str(path)+'.import'):
        raise ValueError("已存在同名 Godot 导入设置，请换名")
    record=dict(id=uuid.uuid4().hex,project=str(root),path=str(path),
                package='res://'+path.relative_to(root).as_posix())
    return _publish(record, export_func, {})

def sync(record,export_func):
    path=Path(record['path'])
    root,folder=destination(path.parent)
    if (root!=Path(record['project']) or folder!=path.parent or
            'res://'+path.relative_to(root).as_posix()!=record['package']):
        raise ValueError("绑定的 Godot 项目或目录已改变")
    old=protocol.read(_receipt(root,record['id']))
    if old['package']!=record['package'] or not old['hash']:
        raise ValueError("绑定记录已变更，停止同步")
    return _publish(record, export_func, old)

def _publish(record,export_func,old):
    path=Path(record['path'])
    receipt=_receipt(Path(record['project']),record['id'])
    receipt.parent.mkdir(exist_ok=True)
    fingerprint,images=transfer.publish(path,old.get('hash',''),export_func,old.get('images',{}),mode='exchange')
    protocol.write(receipt,dict(package=record['package'],hash=fingerprint,images=images))
    return dict(record)

def status(record):
    try:
        path=Path(record['path'])
        if not path.is_file():
            return "未找到已绑定的 FBX"
        meta=Path(str(path)+'.import')
        if not meta.is_file():
            return "FBX 已写入，切回 Godot 等待扫描"
        if 'valid=false' in meta.read_text('utf-8-sig'):
            return "Godot 导入失败，请查看编辑器输出"
        return "FBX 已写入，切回 Godot 查看更新"
    except (KeyError, OSError, ValueError):
        return "请检查 Godot 项目路径"
