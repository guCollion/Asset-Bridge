"""Write FBX sources only. Unreal creates its own packages."""
import os
import re
from pathlib import Path
import tempfile
import time
import uuid
from . import protocol as wire
from .. import engine_send
from .transfer import publish_images, commit


def is_project(folder):
    return (folder/'Content').is_dir() and any(folder.glob('*.uproject'))


def projects():
    roots=[]
    # The portable installation includes an empty demo project.
    demo=Path(__file__).resolve().parents[1]/"Demo"/"BridgeDemo"
    if is_project(demo):
        roots.append(demo)
    base=Path(os.environ.get('LOCALAPPDATA',''))/'UnrealEngine'
    paths=[Path.home()/'Documents'/'Unreal Projects',Path('D:/UE/Unreal Projects')]
    for config in base.glob('5.*/Saved/Config/WindowsEditor/EditorSettings.ini'):
        try:
            for row in config.read_text('utf-8-sig',errors='ignore').splitlines():
                if row.startswith('CreatedProjectPaths='):
                    paths.append(Path(row.split('=',1)[1].strip('"')))
                elif row.startswith('RecentlyOpenedProjectFiles='):
                    match=re.search(r'([A-Za-z]:[^"\r\n]*?\.uproject)',row)
                    if match:
                        paths.append(Path(match.group(1)).parent)
        except OSError:
            continue
    for path in paths:
        if not path.is_absolute() or str(path).startswith('\\\\'):
            continue
        try:
            for folder in [path]+list(path.glob('*')):
                if folder.is_dir() and is_project(folder) and folder not in roots:
                    roots.append(folder)
        except OSError:
            pass
    return roots


def destination(directory):
    if not directory or not Path(directory).is_absolute():
        raise ValueError("请选择 UE 项目或 Content 内的目录")
    folder=Path(directory).resolve(strict=True)
    if folder.is_file() and folder.suffix.lower()=='.uproject':
        folder=folder.parent
    if is_project(folder):
        folder=folder/'Content'
    if folder.is_dir():
        for part in (folder,*folder.parents):
            if part.name.lower()=='content' and is_project(part.parent):
                wire.local(folder)
                return part.parent,folder
    raise ValueError("请选择包含 .uproject 的项目或其 Content 子目录")


def send(directory,filename,export_func,bindings=(),confirm=None):
    root,folder=destination(directory)
    name=re.sub(r'(?i)\.fbx$', '',filename.strip())
    if not name or any(ch in name for ch in '/\\:') or name in ('.','..'):
        raise ValueError("请填写不含路径的模型名")
    name=re.sub(r'[^\w]+','_',name)
    if re.fullmatch(r'CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]',name,re.I):
        raise ValueError("请换一个文件名")
    package='/Game/'+'/'.join((*folder.relative_to(root/'Content').parts,name))
    uid=uuid.uuid4().hex
    source,target,request,report=wire.paths(root,package,uid)
    engine_send.check_scene(root, source, bindings)
    proposal = None
    if target.with_suffix('.umap').exists():
        raise ValueError("同名 UE 地图已存在，已停止发送")
    if target.exists() or source.parent.exists():
        receipt = wire.local(source.parent/'bridge.json')
        if not receipt.is_file() or not source.is_file():
            raise ValueError("同名 UE 资产没有可核对的 Asset Bridge 来源，请换名")
        old = wire.read(receipt)
        if old['package'] != package or wire.validate(root,old)[0] != source:
            raise ValueError("UE 绑定不匹配，请换名")
        proposal = engine_send.confirm_existing(source, 'UE', [target, receipt], confirm)
    record=dict(id=uid,path=str(source),package=package,project=str(root))
    return _publish(record,export_func,True,proposal)


def sync(record,export_func):
    return _publish(dict(record),export_func,False)


def _publish(record,export_func,first,proposal=None):
    root=Path(record['project']).resolve(strict=True)
    uid,package=record['id'],record['package']
    source,target,request,report=wire.paths(root,package,uid)
    if Path(record['path'])!=source or not target.parent.is_dir() or not is_project(root):
        raise ValueError("绑定路径已改变，请核对 UE 项目")
    with engine_send.files.writer_lock(root, source, root/'Saved'/'AssetBridgeUE'/'Locks'), tempfile.TemporaryDirectory(prefix='.ab-ue-',dir=str(root)) as staging:
        staged=Path(staging)/source.name
        export_func(staged)
        with staged.open('rb') as f:
            if not f.read(23).startswith(b'Kaydara FBX Binary') or staged.stat().st_size < 256:
                raise ValueError("FBX 导出不完整")
        fingerprint=wire.digest(staged)
        if proposal:
            if target.with_suffix('.umap').exists():
                raise ValueError("同名 UE 地图已存在")
            proposal.backup(staged)
            old = dict(hash=proposal.checksum, images=proposal.textures)
        elif first:
            if target.exists() or target.with_suffix('.umap').exists():
                raise ValueError("UE 资产已存在")
            source.parent.mkdir(parents=True,exist_ok=False)
            old={}
        else:
            old=wire.read(wire.local(source.parent/'bridge.json'))
            if old['id']!=uid or old['package']!=package:
                raise ValueError("来源与当前绑定不符，请换名发送")
            wire.validate(root,old)
        images=publish_images(staged,source,old.get('images',{}))
        if old and wire.digest(source)!=old['hash']:
            raise ValueError("FBX 已被其他程序改动")
        commit(staged,source,old.get('hash'))
        job=dict(id=uid,package=package,hash=fingerprint,images=images,rev=uuid.uuid4().hex)
        wire.write(source.parent/'bridge.json',job)
        wire.write(request,job)
    return record


def status(record):
    try:
        root=Path(record['project'])
        source,target,request,report=wire.paths(root,record['package'],record['id'])
        job=wire.read(request)
        if report.is_file():
            answer=wire.read(report)
            if answer.get('rev')==job['rev']:
                return answer['message']
        if not (root/'Plugins'/'AssetBridgeUE'/'AssetBridgeUE.uplugin').is_file():
            return "FBX 已就绪 · 请安装项目接收插件并重启 UE"
        pulse=request.parent.parent/'online.json'
        if not pulse.exists() or abs(time.time()-pulse.stat().st_mtime)>15:
            return "等待 UE · 请用编辑器打开此项目并启用接收插件"
        return "等待 UE 导入 · 若正在播放，请先停止"
    except (OSError,ValueError,KeyError,TypeError):
        return "未找到导入记录，请检查项目或重新同步"
