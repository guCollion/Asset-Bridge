"""Local Unity checkouts and guarded FBX updates shared by the three host adapters."""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from .fbx_info import Structure, require, MAGIC

GUID = re.compile(r'[0-9a-f]{32}')
SHA = re.compile(r'[0-9a-f]{64}')
TYPES = {'.png','.jpg','.jpeg','.bmp','.tga','.tif','.tiff','.psd','.exr','.hdr','.dds'}

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()

def local(path):
    require(path.is_absolute() and not str(path).startswith(('\\\\','//')) and path.resolve()==path
            and not path.is_symlink(), "路径包含链接或不是本机目录，已停止")
    return path

def read_guid(path):
    meta=local(Path(str(path)+'.meta'))
    require(meta.is_file() and meta.stat().st_size<=16*1024*1024,"原 .meta 缺失或异常，请刷新 Unity")
    with meta.open(encoding='utf-8-sig') as f:
        for line in f:
            if line.startswith('guid:'):
                value=line.partition(':')[2].strip()
                if GUID.fullmatch(value):
                    return value
                break
    raise ValueError("未找到 Unity 资产 GUID")

def images(path):
    d=local(path.with_suffix('.fbm'))
    if not d.exists():
        return {}
    require(d.is_dir(),"贴图路径冲突")
    found={}
    for child in d.iterdir():
        if child.suffix.lower()=='.meta':
            continue
        require(local(child).is_file() and child.suffix.lower() in TYPES and not child.name.startswith('.'),
                "FBX 贴图目录含不支持的文件，请先检查 "+child.name)
        found[child.name]=digest(child)
    return found

def safe_copy(src,dst,expected):
    require(not dst.exists(),"目标副本已存在")
    with src.open('rb') as source, dst.open('xb') as output:
        shutil.copyfileobj(source,output,1048576)
    require(digest(dst)==expected,"复制期间源文件发生了变化，请重新发送")

def copy_model(path,folder,checksum,manifest):
    dest=folder/path.name
    safe_copy(path,dest,checksum)
    if manifest:
        side=dest.with_suffix('.fbm')
        side.mkdir()
        for name,sha in manifest.items():
            require(Path(name).name==name and not name.startswith('.') and ':' not in name
                    and Path(name).suffix.lower() in TYPES,"贴图名称异常")
            safe_copy(local(path.with_suffix('.fbm')/name),side/name,sha)
    return dest

class Request:
    def __init__(self,ticket,session,directory):
        require(isinstance(ticket,dict) and ticket.get('version')==1 and ticket.get('to')==session,
                "请使用同一套 Asset Bridge 插件")
        age=time.time()-float(ticket['created'])
        require(math.isfinite(age) and -10<=age<=300,"接收请求已过期，请从 Unity 重新发送")
        self.asset=ticket['asset']
        self.guid=ticket['guid']
        self.checksum=ticket['checksum']
        require(GUID.fullmatch(self.guid) and SHA.fullmatch(self.checksum),"Unity 标识不完整")
        self.root=local(Path(ticket['project']))
        self.directory=local(directory)
        parts=self.asset.split('/')
        require(len(parts)>1 and parts[0]=='Assets' and all(
            p and not p.startswith('.') and not p.endswith(('~',' ','.')) and p.casefold()!='editor'
            and not re.search(r'[\0-\x1f<>:"\\|?*]',p) for p in parts),
            "只能接收当前 Unity 项目 Assets 目录下的 FBX")
        self.path=self.root.joinpath(*parts)
        require(self.path.suffix.lower()=='.fbx',"请选择静态 FBX")
        self._verify()
        self.textures=images(self.path)
        info=Structure(self.path)
        self.models=info.models
        self.parents=info.parents
        self.materials=info.materials
        self.meshes=info.meshes

    def _verify(self):
        require(local(self.root/'ProjectSettings'/'ProjectVersion.txt').is_file(),"找不到原 Unity 项目")
        require(local(self.path).is_file() and read_guid(self.path)==self.guid,
                "Unity 资产已移动或被替换，请刷新项目后重试")
        require(digest(self.path)==self.checksum,"Unity 中的 FBX 已更新，请重新发送")

    def validate(self):
        self._verify()
        require(images(self.path)==self.textures,"贴图已被修改，请从 Unity 重新发送")

    def checkout(self):
        self.validate()
        folder=local(self.directory/'Source')
        folder.mkdir()
        return copy_model(self.path,folder,self.checksum,self.textures)

def consume(box,session,callback):
    # Poll only while the host is idle and explicitly accepting new objects.
    if not box.is_dir():
        return
    local(box)
    for job in box.iterdir():
        if not GUID.fullmatch(job.name) or job.resolve()!=job or not job.is_dir():
            continue
        ready=job/'ready.json'
        claim=job/'claimed'
        if not ready.is_file() or claim.exists() or (job/'result.json').exists():
            continue
        try:
            with claim.open('xb'):
                pass
        except FileExistsError:
            continue
        try:
            require(local(ready).stat().st_size<65536,"请求文件过大")
            ticket=json.loads(ready.read_text('utf-8-sig'))
            req=Request(ticket,session,job)
            message=callback(req) or ("已绑定 "+req.asset)
            result={'ok':True,'message':str(message)}
        except Exception as exc:
            result={'ok':False,'message':str(exc)[:600] or "导入失败，请检查建模软件"}
        tmp=job/('receipt-'+uuid.uuid4().hex)
        with tmp.open('x',encoding='utf8') as f:
            json.dump(result,f,ensure_ascii=False)
        os.replace(str(tmp),str(job/'result.json'))
        if not result['ok']:
            raise ValueError(result['message'])
        return "Unity · "+result['message']

@contextmanager
def writer_lock(root,path,lock_dir=None):
    # An OS byte-range lock is released even if the exporting host crashes.
    key=hashlib.sha256(os.path.normcase(str(path.relative_to(root))).encode('utf8')).hexdigest()
    folder=local(lock_dir or root/'Library'/'AssetBridge'/'Locks')
    folder.mkdir(parents=True,exist_ok=True)
    with local(folder/(key+'.lck')).open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("另一位使用者正在写入同一 FBX，请稍后重新检查版本") from exc
        yield

def backups(engine='Unity'):
    override=os.environ.get('ASSET_BRIDGE_BACKUP_ROOT')
    return local(Path(override) if override else Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'AssetBridge'/'Backups'/engine)

def backup(path,checksum,manifest,guid,engine='Unity'):
    folder=backups(engine)/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    copy_model(path,folder,checksum,manifest)
    meta=local(Path(str(path)+'.meta'))
    if meta.is_file():
        safe_copy(meta,folder/meta.name,digest(meta))
    data=dict(source=str(path),guid=guid,checksum=checksum,textures=manifest)
    (folder/'original.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    return folder

def check_scene_name(path, root, bindings, guid=''):
    """Only live members in this scene can reserve an asset name in this project."""
    for other, other_guid in bindings:
        other = Path(other)
        if root / 'Assets' not in other.parents:
            continue
        if other.name.casefold() == path.name.casefold() or (guid and guid == other_guid):
            raise ValueError("当前场景已有同名绑定，请选中原模型同步，或换个名称：" + str(other))


class Replacement:
    """Pin the file the artist saw at confirmation, not the one found later."""
    def __init__(self, path):
        self.path = local(path)
        require(path.is_file(), "目标不是普通 FBX 文件")
        self.checksum = digest(path)
        self.textures = images(path)
        self.meta = local(Path(str(path) + '.meta'))
        self.meta_hash = digest(self.meta) if self.meta.is_file() else None
        self.guid = read_guid(path) if self.meta_hash else ''
        Structure(path)

    def verify(self, path):
        require(path == self.path, "目标已切换，请重新发送")
        local(self.meta)
        current = digest(self.meta) if self.meta.is_file() else None
        require(current == self.meta_hash and images(path) == self.textures,
                "确认后 Unity 导入设置或贴图发生变化，请重新发送")

    def write(self, transfer, path, export):
        self.verify(path)
        return publish(transfer, path, self.checksum, export, self.textures, replacement=self)


def publish(transfer,path,previous,export,known,guid='',replacement=None):
    root,folder=transfer.destination(path.parent)
    require(folder==path.parent and path.suffix.lower()=='.fbx'
            and path.name.casefold()==transfer.asset_name(path.name).casefold(), "原绑定路径无效")
    if guid:
        require(previous and GUID.fullmatch(guid),"绑定缺少原始 Unity 标识")
    def check():
        local(path)
        if guid:
            require(read_guid(path)==guid,"Unity GUID 已改变，原资产已被替换，停止同步")
        transfer.verify(path,previous)
        if replacement:
            replacement.verify(path)
        if guid:
            require(images(path)==known,"Unity 贴图已变更，已停止同步，请重新接收最新版")
    check()
    with tempfile.TemporaryDirectory(prefix=".asset-bridge-",dir=str(root)) as staging:
        staged=Path(staging)/path.name
        export(staged)
        with local(staged).open("rb") as f:
            require(f.read(23)==MAGIC and staged.stat().st_size>=256,"导出文件不完整，目标未更新")
        fingerprint=digest(staged)
        with writer_lock(root,path):
            check()
            if guid:
                Structure(path).compare(Structure(staged))
            if replacement:
                Structure(staged)
            if previous:
                backup(path,previous,images(path),replacement.guid if replacement else guid)
                check()
            updated=transfer.publish_images(staged,path,known)
            if guid:
                require(read_guid(path)==guid,"Unity GUID 已改变，已停止回写")
            transfer.verify(path,previous)
            transfer.commit(staged,path,previous)
    return fingerprint,updated
