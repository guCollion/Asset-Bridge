"""Portable bindings in Maya fileInfo. No startup script or server."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

from maya import cmds, mel
from . import transfer

KEY = "AssetBridgeMayaV1"


def links():
    raw = cmds.fileInfo(KEY, query=True) or []
    if not raw:
        return []
    try:
        items = json.loads(base64.urlsafe_b64decode(raw[0]).decode("utf-8"))
        if not isinstance(items, list):
            raise ValueError()
        for item in items:
            uuid.UUID(item["id"])
            if not re.fullmatch("[0-9a-f]{64}", item["hash"]):
                raise ValueError()
            if item["mode"] not in ("unity", "exchange") or not item["roots"]:
                raise ValueError()
            if "guid" in item and (item["mode"] != "unity" or
                                   not re.fullmatch("[0-9a-f]{32}", item["guid"])):
                raise ValueError()
        return items
    except Exception as exc:
        raise ValueError("场景中的绑定数据无法读取，已暂停导出") from exc


def store(items):
    raw = json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cmds.fileInfo(KEY, base64.urlsafe_b64encode(raw).decode("ascii"))


def selected():
    result = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        if cmds.nodeType(node) == "mesh":
            node = cmds.listRelatives(node, parent=True, fullPath=True)[0]
        if cmds.nodeType(node) != "transform":
            raise ValueError("请选中模型或包含静态网格的组")
        if node not in result:
            result.append(node)
    return [n for n in result if not any(n.startswith(p+"|") for p in result)]


def node_id(node):
    values = cmds.ls(node, uuid=True) or []
    if len(values) != 1:
        raise ValueError("物体无法唯一识别：" + node)
    return values[0]


def match(roots, items):
    ids = {node_id(n) for n in roots}
    found = [item for item in items if ids.intersection(item["members"])]
    if len(found) > 1:
        raise ValueError("请只选同一个 FBX 中的物体")
    return found[0] if found else None


def inspect(roots):
    if not roots:
        raise ValueError("请先选中模型")
    members, meshes = {}, []
    for root in roots:
        nodes = [root] + (cmds.listRelatives(root, allDescendents=True, fullPath=True) or [])
        count = 0
        for node in nodes:
            kind = cmds.nodeType(node)
            if kind == "mesh":
                if cmds.getAttr(node + ".intermediateObject"):
                    continue
                if any(cmds.nodeType(h) == "skinCluster"
                       for h in cmds.listHistory(node, pruneDagObjects=True) or []):
                    raise ValueError("当前版本仅支持静态网格，请排除蒙皮：" + node)
                meshes.append(node)
                count += 1
            elif kind == "transform":
                key = node_id(node)
                if key in members or len(cmds.ls(key, long=True) or []) != 1:
                    raise ValueError("请将实例转为独立模型后发送")
                members[key] = node
            else:
                raise ValueError("请排除骨骼、灯光、相机和非网格节点：" + node)
        if not count:
            raise ValueError("组内没有可导出的静态网格：" + root)
    return members, meshes


def textures(meshes):
    if not cmds.ls(type="file"):
        return []
    files = {}
    for mesh in meshes:
        for group in cmds.listConnections(mesh, type="shadingEngine") or []:
            for plug in cmds.listHistory(group, pruneDagObjects=True) or []:
                if cmds.nodeType(plug) != "file":
                    continue
                raw = cmds.getAttr(plug + ".fileTextureName")
                if not raw:
                    continue
                path = Path(cmds.workspace(expandName=os.path.expandvars(raw)))
                if not path.is_file() or not path.is_absolute():
                    raise ValueError("找不到单张贴图，请核对项目路径：" + path.name)
                transfer.check_texture_name(path.name)
                key = path.name.casefold()
                if key in files and files[key] != path:
                    raise ValueError("不同贴图文件重名：" + path.name)
                files[key] = path
    return list(files.values())


def export_fbx(staged, roots, meshes):
    images = textures(meshes)
    if not cmds.pluginInfo("fbxmaya", query=True, loaded=True):
        cmds.loadPlugin("fbxmaya", quiet=True)
    previous = cmds.ls(selection=True, long=True) or []
    path = staged.as_posix()
    if any(c in path for c in '"\n\r\x60'):
        raise ValueError("路径含有 FBX 导出器不支持的符号")
    mel.eval("FBXPushSettings;")
    try:
        mel.eval("FBXResetExport;")
        for command in ("FBXExportInAscii -v false", "FBXExportUpAxis y",
                        "FBXExportCameras -v false", "FBXExportLights -v false",
                        "FBXExportIncludeChildren -v true", "FBXExportInputConnections -v false",
                        "FBXExportSmoothingGroups -v true", "FBXExportSkins -v false",
                        "FBXExportShapes -v false", "FBXExportEmbeddedTextures -v false",
                        "FBXExportGenerateLog -v false"):
            mel.eval(command + ";")
        if previous != roots:
            cmds.select(roots, replace=True, noExpand=True)
        if set(cmds.ls(selection=True, long=True, objectsOnly=True) or []) != set(roots):
            raise ValueError("Maya 未能选中所有绑定物体，已停止")
        mel.eval('FBXExport -f "' + path + '" -s;')
    finally:
        try:
            mel.eval("FBXPopSettings;")
        finally:
            if previous != (cmds.ls(selection=True, long=True) or []):
                if previous:
                    cmds.select(previous, replace=True, noExpand=True)
                else:
                    cmds.select(clear=True)
    if images:
        side = staged.with_suffix(".fbm")
        side.mkdir(exist_ok=True)
        for src in images:
            shutil.copyfile(str(src), str(side / src.name))


def confirm_replace(path):
    yes, cancel = "备份并覆盖", "取消"
    return cmds.confirmDialog(title="覆盖已有模型？",
        message=str(path) + "\n将替换整个 FBX 和同名贴图，引用该文件的场景也会更新。",
        button=[yes, cancel], defaultButton=cancel, cancelButton=cancel,
        dismissString=cancel) == yes


def live_unity(items):
    return [(item["path"], item.get("guid")) for item in items
            if item["mode"] == "unity" and any(cmds.ls(k,long=True) for k in item["members"])]


def send(directory, filename="", mode="unity"):
    root, folder = transfer.output_folder(directory, mode)
    roots = selected()
    members, meshes = inspect(roots)
    items = links()
    if any(set(members).intersection(item["members"]) for item in items):
        raise ValueError("已有绑定，请使用同步或先解除绑定")
    name = filename.strip() or roots[0].split("|")[-1].split(":")[-1]
    path = folder / transfer.asset_name(name)
    record = dict(id=uuid.uuid4().hex, mode=mode, path=str(path), members=members,
                  roots=[node_id(n) for n in roots])
    def export(p):
        export_fbx(p, roots, meshes)
    proposal = None
    if mode == "unity":
        from ...unity_edit import Replacement, check_scene_name
        check_scene_name(path, root, live_unity(items))
        if path.exists():
            proposal = Replacement(path)
            if not confirm_replace(path):
                raise ValueError("已取消覆盖，原文件未修改")
    if proposal:
        result = proposal.write(transfer, path, export)
    else:
        result = transfer.publish(path, "", export, {}, mode)
    record["hash"], record["images"] = result
    items = [item for item in items if Path(item["path"]) != path]
    store(items + [record])
    return record


def check_unity_request(request):
    """Never attach a second binding to an existing path in this scene."""
    request.validate()
    if not re.fullmatch("[0-9a-f]{32}", request.guid):
        raise ValueError("Unity 资产 GUID 无效")
    from ...unity_edit import check_scene_name
    check_scene_name(request.path, request.root, live_unity(links()), request.guid)


def bind_unity(request, roots):
    """Record the verified source, never the working copy used by the importer."""
    members, meshes = inspect(roots)
    names = [path.rsplit("|", 1)[-1] for path in members.values()]
    if sorted(names) != sorted(request.models):
        raise ValueError("Maya 导入后的模型名称与 Unity 不符，未建立绑定")
    if not meshes:
        raise ValueError("没有可编辑的静态网格")
    check_unity_request(request)
    items = links()
    if any(set(members).intersection(item["members"]) for item in items):
        raise ValueError("导入的物体已绑定其他模型，未建立新绑定")
    record = dict(id=uuid.uuid4().hex, mode="unity", path=str(request.path),
                  guid=request.guid, hash=request.checksum, images=dict(request.textures),
                  members=members, roots=[node_id(n) for n in roots])
    store([item for item in items if Path(item["path"]) != request.path] + [record])
    return record


def _receipt(item):
    # After-save export cannot change fileInfo in the file just saved.
    identity = [item["id"], item["path"], item["hash"]]
    if "guid" in item:
        # A copy of an older Maya file must not inherit writes from the working file.
        scene = cmds.file(query=True, sceneName=True) or ""
        identity.extend((item["guid"], os.path.normcase(os.path.normpath(scene))))
    key = json.dumps(identity).encode("utf-8")
    root = Path(cmds.internalVar(userAppDir=True)) / "AssetBridge" / "receipts"
    return root / (hashlib.sha256(key).hexdigest() + ".json")


def _save_receipt(path, fingerprint, images):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=str(path.parent),
                                     suffix=".tmp", delete=False) as f:
        json.dump(dict(hash=fingerprint, images=images), f)
    os.replace(f.name, str(path))


def sync(uid, after_save=False):
    items = links()
    item = next((it for it in items if it["id"] == uid), None)
    if not item:
        raise ValueError("找不到这个绑定")
    roots = []
    for ident in item["roots"]:
        uuid.UUID(ident)
        paths = cmds.ls(ident, long=True) or []
        if len(paths) != 1:
            raise ValueError("绑定物体缺失或不唯一，请检查场景")
        roots.append(paths[0])
    members, meshes = inspect(roots)
    if members != item["members"]:
        raise ValueError("绑定组的名称、成员或层级已改变，请恢复或换名发送")
    path = Path(item["path"])
    receipt = _receipt(item)
    previous, known = item["hash"], item["images"]
    if receipt.is_file():
        latest = json.loads(receipt.read_text(encoding="utf-8"))
        if not re.fullmatch("[0-9a-f]{64}", latest["hash"]):
            raise ValueError("本机同步记录异常，已停止")
        previous, known = latest["hash"], latest["images"]
    if after_save:
        receipt.parent.mkdir(parents=True, exist_ok=True)
    identity = {"guid": item["guid"]} if "guid" in item else {}
    fingerprint, images = transfer.publish(
        path, previous, lambda p: export_fbx(p, roots, meshes), known, item["mode"], **identity)
    if after_save:
        _save_receipt(receipt, fingerprint, images)
    else:
        item["hash"], item["images"] = fingerprint, images
        store(items)
    return item


def unlink(uid):
    store([item for item in links() if item["id"] != uid])
