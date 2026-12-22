"""A per-user, file-based FBX handoff. No ports, server or executable messages."""
import atexit
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

LABELS = {"blender": "Blender", "max": "3ds Max", "maya": "Maya"}
LIVE_FOR = 15
ID = re.compile(r"[0-9a-f]{32}")
FORMATS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".tga",
           ".psd", ".hdr", ".exr", ".dds"}


def cache_root():
    if os.getenv("ASSET_BRIDGE_EXCHANGE_ROOT"):
        return Path(os.environ["ASSET_BRIDGE_EXCHANGE_ROOT"])
    parent = os.getenv("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(parent) / "AssetBridge" / "ExchangeV1"


def _write(path, record):
    pending = path.with_suffix(".part")
    with pending.open("w", encoding="utf-8") as stream:
        json.dump(record,stream,ensure_ascii=False)
    os.replace(str(pending),str(path))


def _read(path):
    if path.is_symlink() or path.stat().st_size > 1024*1024:
        raise ValueError("传输记录异常")
    return json.loads(path.read_text(encoding="utf-8"))


def _hash(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _inspect(folder, path):
    if (path.parent != folder or path.suffix.lower() != ".fbx" or not path.is_file()
            or path.resolve() != path or path.is_symlink() or path.stat().st_size < 256):
        raise ValueError("未生成有效的 FBX 文件")
    with path.open("rb") as stream:
        if not stream.read(23).startswith(b"Kaydara FBX Binary"):
            raise ValueError("仅接受由互传插件生成的二进制 FBX")
    files = {path.name: _hash(path)}
    images = path.with_suffix(".fbm")
    if images.exists() or images.is_symlink():
        if images.resolve() != images or not images.is_dir():
            raise ValueError("贴图目录无效")
        for img in images.iterdir():
            if (img.resolve()!=img or not img.is_file() or img.is_symlink()
                    or img.suffix.lower() not in FORMATS):
                raise ValueError("不支持的贴图：" + img.name)
            files[img.relative_to(folder).as_posix()] = _hash(img)
    return files


def _filename(label):
    # Avoid Max/Maya namespace delimiters, hidden names and Windows devices.
    stem = re.sub(r'[^\w -]', '_', str(label)).strip(" ._")[:52] or "Mesh"
    if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]",stem,re.I):
        stem = "AB_" + stem
    return stem + ".fbx"


class Bridge:
    def __init__(self, host, root=None):
        if host not in LABELS:
            raise ValueError("未知软件")
        self.host = host
        self.uid = uuid.uuid4().hex
        self.root = Path(root or cache_root()).resolve()
        self.sessions = self.root / "Sessions"
        self.sessions.mkdir(parents=True, exist_ok=True)
        self.box = self.root / "Transfers" / self.uid
        self.box.mkdir(parents=True, exist_ok=False)
        self.session = self.sessions / (self.uid + ".json")
        self.closed = False
        self._busy = False
        self._last = None
        self._seen = set()
        self._sent = {}
        self._unity = None
        self._ping()
        atexit.register(self.close)

    def enable_unity(self, receiver):
        self._unity = receiver
        self._last = None
        self._ping()

    def _ping(self):
        if self.closed:
            raise RuntimeError("传输面板已关闭")
        now = time.time()
        if self._last is None:
            _write(self.session,dict(host=self.host, pid=os.getpid(), online=True, unity_edit=int(self._unity is not None)))
        elif abs(now-self._last) < 2:
            return
        else:
            self.session.touch(exist_ok=True)
        self._last = now

    def close(self):
        if not self.closed:
            self.closed = True
            atexit.unregister(self.close)
            try:
                _write(self.session,dict(host=self.host,pid=os.getpid(),online=False))
            except OSError:
                pass

    def _destinations(self):
        targets = {k:[] for k in LABELS}
        now = time.time()
        for path in self.sessions.glob("*.json"):
            try:
                if not ID.fullmatch(path.stem) or abs(now-path.stat().st_mtime)>LIVE_FOR:
                    continue
                peer = _read(path)
                kind = peer["host"]
                if kind != self.host and peer["online"] is True:
                    targets[kind].append(path.stem)
            except (OSError, KeyError, ValueError, TypeError):
                continue
        return targets

    def peers(self):
        return {k:len(v) for k,v in self._destinations().items()}

    def send(self, target, label, export_func):
        if self.closed or self._busy:
            raise RuntimeError("正在处理另一项传输，请稍后重试")
        if target == self.host or target not in LABELS:
            raise ValueError("请选择其他软件")
        self._ping()
        peers = self._destinations()[target]
        if not peers:
            raise ValueError("请先打开 " + LABELS[target] + " 的 FBX 互传面板")
        if len(peers) != 1:
            raise ValueError("检测到多个 " + LABELS[target] + " 窗口，请仅保留一个接收面板")
        dest = self.root / "Transfers" / peers[0]
        if dest.resolve()!=dest or not dest.is_dir():
            raise ValueError("目标会话无效")
        self._busy = True
        try:
            folder = dest / uuid.uuid4().hex
            folder.mkdir()
            path = folder / _filename(label)
            export_func(path)
            files = _inspect(folder,path)
            # The receiver sees the job only after every artifact is closed and checked.
            ticket = dict(sender=self.host, session=self.uid, to=peers[0], name=path.name,
                          files=files, created=time.time())
            _write(folder / "ready.json", ticket)
            self._sent[folder] = target
            return path
        finally:
            self._busy = False

    def _receive(self, receive_func):
        for ready in sorted(self.box.glob("*/ready.json"), key=lambda p:p.stat().st_mtime_ns):
            folder = ready.parent
            if folder in self._seen:
                continue
            self._seen.add(folder)
            if (not ID.fullmatch(folder.name) or folder.resolve()!=folder or
                    (folder / "claimed.json").exists()):
                continue
            try:
                item = _read(ready)
                source = item["sender"]
                origin = item["session"]
                if (source not in LABELS or source==self.host or item["to"]!=self.uid
                        or not ID.fullmatch(origin) or
                        _read(self.sessions/(origin+".json"))["host"]!=source):
                    raise ValueError("传输来源无效")
                name = item["name"]
                if not re.fullmatch(r'[\w -]{1,52}\.fbx',name):
                    raise ValueError("只允许 FBX 文件")
                path = folder/name
                if _inspect(folder,path) != item["files"]:
                    raise ValueError("传输中的文件已改变，已阻止导入")
                # Claim before the host import so a re-entrant timer cannot duplicate the mesh.
                with (folder / "claimed.json").open("x",encoding="utf-8") as stream:
                    json.dump({"receiver":self.host},stream)
                detail = receive_func(path)
            except Exception:
                _write(folder/"result.json", {"ok":False})
                raise
            _write(folder/"result.json", {"ok":True})
            return "已从 " + LABELS[source] + " 接收 " + name + (" · "+detail if isinstance(detail,str) and detail else "")
        return None

    def tick(self, receive_func=None):
        if self.closed or self._busy:
            return None
        self._ping()
        self._busy = True
        try:
            if receive_func is not None:
                if self._unity is not None:
                    from ..unity_edit import consume
                    message = consume(self.root / "UnityEdit" / self.uid, self.uid, self._unity)
                    if message:
                        return message
                message = self._receive(receive_func)
                if message:
                    return message
            for folder,target in list(self._sent.items()):
                ack = folder / "result.json"
                if ack.is_file():
                    del self._sent[folder]
                    if _read(ack)["ok"]:
                        return LABELS[target]+" 已接收 "+_read(folder/"ready.json")["name"]
                    raise RuntimeError(LABELS[target]+" 导入失败，请查看接收面板")
                try:
                    if not _read(self.sessions/(folder.parent.name+".json"))["online"]:
                        del self._sent[folder]
                        raise RuntimeError("对方已关闭面板，请重新发送")
                except FileNotFoundError:
                    del self._sent[folder]
            return None
        finally:
            self._busy = False
