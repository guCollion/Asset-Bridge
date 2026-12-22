"""Path and receipt checks shared by the sender and editor plugin."""
import hashlib
import json
import os
from pathlib import Path
import re
import uuid


def read(path):
    if path.is_symlink() or path.stat().st_size > 2*1024*1024:
        raise ValueError("记录文件异常")
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.parent / (uuid.uuid4().hex + '.tmp')
    with tmp.open('x',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False)
    os.replace(str(tmp),str(path))


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def local(path):
    if path.resolve()!=path or path.is_symlink():
        raise ValueError("请使用项目内的实际路径，不要使用链接")
    return path


def paths(root,package,uid):
    if not re.fullmatch(r'[0-9a-f]{32}',uid) or not re.fullmatch(r'/Game/(?:\w+/)*\w+',package):
        raise ValueError("UE 目录和模型名请只用文字、数字或下划线")
    parts=package.split('/')[2:]
    source=local(root.joinpath('SourceArt','AssetBridge',*parts,parts[-1]+'.fbx'))
    target=local(root.joinpath('Content',*parts).with_suffix('.uasset'))
    queue=local(root/'Saved'/'AssetBridgeUE')
    return source,target,queue/'Requests'/(uid+'.json'),queue/'Reports'/(uid+'.json')


def validate(root, job):
    source,target,request,report=paths(root,job["package"],job["id"])
    if not target.parent.is_dir() or not re.fullmatch(r'[0-9a-f]{32}',job["rev"]):
        raise ValueError("目标文件夹不存在或请求异常")
    current=read(local(source.parent/'bridge.json'))
    if current!=job or not source.is_file() or digest(source)!=job["hash"]:
        raise ValueError("源文件或请求已改变，请核对后重试")
    with source.open("rb") as f:
        if not f.read(23).startswith(b"Kaydara FBX Binary"):
            raise ValueError("仅支持二进制 FBX")
    for name,sha in job["images"].items():
        if Path(name).name!=name or ':' in name or name in ('.','..'):
            raise ValueError("贴图文件名无效")
        if digest(local(source.with_suffix('.fbm')/name)) != sha:
            raise ValueError("贴图已被外部修改")
    return source,target,request,report
