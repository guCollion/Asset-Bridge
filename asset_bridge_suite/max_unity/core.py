"""FBX bindings for 3ds Max and Unity. Runs on the 3ds Max GUI thread."""
import json
from pathlib import Path
from shutil import copyfile
import uuid
import pymxs
from pymxs import runtime as rt
from . import transfer
from ..unity_edit import Replacement, check_scene_name

# Stored on the scene root, not the selected nodes. Clones get new handles.
APP_ID = 149831512
HEADER = "AssetBridgeMax1:"
CALLBACK_ID = rt.Name("AssetBridgeMax2024Hooks")
enabled = set()
report = None
running = False


def read():
    text = rt.getAppData(rt.rootNode, APP_ID)
    if not text:
        return []
    if not text.startswith(HEADER):
        raise ValueError("场景数据标记冲突，已停止写入")
    return json.loads(text[len(HEADER):])


def store(links):
    raw = HEADER + json.dumps(links, separators=(",", ":"), ensure_ascii=True)
    if not rt.setAppData(rt.rootNode, APP_ID, raw):
        raise RuntimeError("无法保存当前场景的绑定")
    rt.setSaveRequired(True)


def token(link):
    return link['id'], link['path']


def selected_link(nodes, links):
    handles = {n.handle for n in nodes}
    matches = [link for link in links if any(m[0] in handles for m in link['nodes'])]
    if len(matches) > 1 or (matches and handles.difference(m[0] for m in matches[0]['nodes'])):
        raise ValueError("请只选同一个 FBX 中的物体")
    return matches[0] if matches else None


def describe(n):
    return [n.handle, n.name, n.parent.handle if n.parent else None]


def validate(nodes, allow_dummy=False):
    if not nodes or not any(rt.superClassOf(n) == rt.GeometryClass for n in nodes):
        raise ValueError("请选择至少一个静态模型")
    if len({n.name.casefold() for n in nodes}) != len(nodes):
        raise ValueError("选中的物体有重名，请先改为不同名称")
    for n in nodes:
        dummy = allow_dummy and str(rt.classOf(n)).casefold() == "dummy"
        if rt.superClassOf(n) != rt.GeometryClass and not rt.isGroupHead(n) and not dummy:
            raise ValueError("只支持静态几何体，请排除灯光、摄影机和辅助对象")
        if n.isHidden or n.isFrozen:
            raise ValueError("请取消隐藏或解冻 · " + n.name)
        if any(str(rt.classOf(m)).lower() in ('skin','physique') for m in n.modifiers):
            raise ValueError("当前版本仅支持静态模型")


def bitmaps(nodes):
    files = {}
    for n in nodes:
        if not n.material:
            continue
        for bitmap in rt.getClassInstances(rt.Bitmaptexture, target=n.material):
            if not bitmap.filename:
                continue
            src = Path(bitmap.filename)
            if not src.is_absolute() or not src.is_file():
                mapped = rt.mapPaths.getFullFilePath(str(src))
                if not mapped or not Path(mapped).is_file():
                    raise ValueError("找不到位图：" + src.name)
                src = Path(mapped)
            transfer.check_texture_name(src.name)
            key = src.name.casefold()
            if key in files and files[key] != src:
                raise ValueError("不同贴图文件同名：" + src.name)
            files[key] = src
    return list(files.values())


def export(staged, nodes):
    files = bitmaps(nodes)
    previous = list(rt.selection)
    rt.pluginManager.loadClass(rt.FBXEXP)
    if str(rt.FBXExporterSetParam("PushSettings")).lower() not in ("true", "ok"):
        raise RuntimeError("无法备份 FBX 设置")
    try:
        rt.FBXExporterSetParam("ResetExport")
        for name, value in (("Animation", False), ("Cameras", False), ("Lights", False),
                            ("ASCII", False), ("SmoothingGroups", True), ("UpAxis", "Y"),
                            ("EmbedTextures", False), ("GenerateLog", False)):
            if str(rt.FBXExporterSetParam(name, value)).lower() not in ("true", "ok"):
                raise RuntimeError("FBX 导出器不支持设置 " + name)
        with pymxs.undo(False):
            rt.select(nodes)
            if {n.handle for n in rt.selection} != {n.handle for n in nodes}:
                raise ValueError("无法精确选中绑定物体，请检查组、冻结或隐藏状态")
            if not rt.exportFile(str(staged), rt.Name("noPrompt"), selectedOnly=True, using=rt.FBXEXP):
                raise RuntimeError("FBX 导出失败")
    finally:
        rt.FBXExporterSetParam("PopSettings")
        with pymxs.undo(False):
            if previous:
                rt.select(previous)
            else:
                rt.clearSelection()
    if files:
        dest = staged.with_suffix(".fbm")
        dest.mkdir(exist_ok=True)
        for src in files:
            copyfile(src, dest / src.name)


def live_links(links):
    # A deleted group may still have a saved entry on the scene root.
    # Keep partial groups protected until the artist explicitly unlinks them.
    return [link for link in links if any(
        rt.maxOps.getNodeByHandle(entry[0]) is not None for entry in link["nodes"])]


def add_binding(original, link):
    # Replace only a dead binding for the same path. Keep all other scene data.
    path = Path(link["path"])
    records = [item for item in original if Path(item["path"]) != path]
    store(records + [link])
    for item in original:
        if Path(item["path"]) == path:
            enabled.discard(token(item))


def send(directory, filename="", confirm=None):
    nodes = list(rt.selection)
    validate(nodes)
    original = read()
    links = live_links(original)
    if selected_link(nodes, links):
        raise ValueError("选区有已绑定物体，请同步或先解除绑定")
    root, folder = transfer.destination(directory)
    path = folder / transfer.asset_name(filename.strip() or nodes[0].name)
    check_scene_name(path, root, ((l["path"],l.get("guid")) for l in links))
    link = dict(id=uuid.uuid4().hex, nodes=[describe(n) for n in nodes], path=str(path))
    if path.exists() and confirm:
        proposal = Replacement(path)
        if not confirm(path):
            return None
        if read() != original or [describe(n) for n in rt.selection] != link["nodes"]:
            raise ValueError("场景或选区已改变，请重新发送")
        result = proposal.write(transfer, path, lambda p: export(p, nodes))
    else:
        result = transfer.publish(path, "", lambda p: export(p, nodes), {})
    link['hash'], link['images'] = result
    add_binding(original, link)
    return link


def receive_unity(request):
    """Check out a local copy. Only a later explicit sync can update Assets."""
    from ..ab_exchange import max_host

    if running:
        raise RuntimeError("正在保存 Max 场景，请稍后重试")
    request.validate()
    original = read()
    links = live_links(original)
    check_scene_name(request.path, request.root,
                     ((l["path"],l.get("guid")) for l in links), request.guid)
    before = {node.handle: node.name for node in rt.objects}
    used = {name.casefold() for name in before.values()}
    for name in request.models:
        if name.casefold() in used:
            raise ValueError("模型重名，请在空场景接收或先调整重名物体：" + name)
        used.add(name.casefold())

    copy = request.checkout()
    try:
        max_host.import_fbx(copy)
        nodes = [n for n in rt.objects if n.handle not in before]
        validate(nodes, allow_dummy=True)
        if sorted(n.name for n in nodes) != sorted(request.models):
            raise ValueError("导入后的物体名称或数量与原 FBX 不一致")
        handles = {n.handle for n in nodes}
        if any(entry[0] in handles for link in links for entry in link["nodes"]):
            raise ValueError("新增物体与已有的场景绑定冲突")
        selected = {n.handle for n in rt.selection}
        if not selected or not selected.issubset(handles):
            raise ValueError("请解除选择锁定后重试")
        if any(n.parent and n.parent.handle not in handles for n in nodes):
            raise ValueError("导入的模型关联到了场景内其他物体")
        if any((n.parent.name if n.parent else "") != (request.parents[n.name] or "")
               for n in nodes):
            raise ValueError("导入后的父级关系与原 FBX 不一致")
        request.validate()
        if original != read():
            raise RuntimeError("接收期间场景绑定发生变化")
        link = dict(id=uuid.uuid4().hex, path=str(request.path), guid=request.guid,
                    hash=request.checksum, images=dict(request.textures),
                    nodes=[describe(n) for n in nodes])
        add_binding(original, link)
    except Exception as exc:
        # A failed Max import can still have created nodes. Never clean up by
        # name or delete unrelated artist work when a late check fails.
        if any(n.handle not in before for n in rt.objects):
            raise RuntimeError("已添加物体但未绑定，请检查场景。原因：" + str(exc)) from exc
        raise
    return link


def sync(uid):
    links = read()
    link = next((item for item in links if item['id'] == uid), None)
    if not link:
        raise ValueError("当前场景中找不到这个绑定")
    nodes = []
    for entry in link['nodes']:
        node = rt.maxOps.getNodeByHandle(entry[0])
        if not node or describe(node) != entry:
            raise ValueError("物体已移除、更名或改变父级，请恢复原结构：" + entry[1])
        nodes.append(node)
    guid = link.get('guid', '')
    validate(nodes, allow_dummy=bool(guid))
    path = Path(link['path'])
    link['hash'], link['images'] = transfer.publish(
        path, link['hash'], lambda p: export(p, nodes), link['images'], guid=guid)
    store(links)
    return link


def unlink(uid):
    links = read()
    for link in links:
        if link["id"] == uid:
            enabled.discard(token(link))
            links.remove(link)
            store(links)
            break


def pre_save():
    global running
    if running or not enabled:
        return
    running = True
    try:
        info = rt.callbacks.notificationParam()
        # Normal saves only. Skip autobackup and hold.
        if not info or info[0] != 1:
            return
        count, errors = 0, []
        for link in read():
            if token(link) in enabled:
                try:
                    sync(link['id'])
                    count += 1
                except Exception as exc:
                    errors.append(str(exc))
        if report:
            report(errors[0] if errors else f"保存时同步了 {count} 项", bool(errors))
    except Exception as exc:
        if report:
            report(str(exc), True)
    finally:
        running = False


def clear_session():
    enabled.clear()


def install_hooks(notify):
    global report
    remove_hooks()
    report = notify
    for event, fn in (("filePreSaveProcess",pre_save), ("filePreOpenProcess",clear_session),
                      ("systemPreReset",clear_session), ("systemPreNew",clear_session)):
        rt.callbacks.addScript(rt.Name(event), fn, id=CALLBACK_ID, persistent=False)


def remove_hooks():
    global report
    rt.callbacks.removeScripts(id=CALLBACK_ID)
    report = None
    clear_session()


def demo_material():
    nodes = list(rt.selection)
    if len(nodes) == 1 and nodes[0].name == "MaxLamp":
        mat = nodes[0].material
        if mat and rt.isProperty(mat, rt.Name("materialList")):
            return next((m for m in mat.materialList if m and m.name == "Spruce"
                         and rt.isProperty(m, rt.Name("diffuse"))), None)


def recolor_demo():
    mat = demo_material()
    if not mat:
        raise ValueError("请先选中示例露营灯")
    with pymxs.undo(True, "Asset Bridge - Lamp color"):
        mat.diffuse = rt.color(225,62,48) if mat.diffuse.r < 140 else rt.color(22,113,106)
    rt.redrawViews()
