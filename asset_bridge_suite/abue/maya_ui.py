"""Maya static-mesh sender. All Maya commands run on the main thread."""
import base64
import json
from pathlib import Path
import uuid

from maya import cmds, utils
from maya.api import OpenMaya as om
from ..ab_exchange.maya_asset_bridge import core
from . import client

KEY = "AssetBridgeUnrealMayaV1"
WINDOW = "AssetBridgeMayaUnrealWindow"
active = None


def links():
    data = cmds.fileInfo(KEY, query=True) or []
    if not data:
        return []
    try:
        records = json.loads(base64.urlsafe_b64decode(data[0]).decode("utf-8"))
        if not isinstance(records, list) or len({r["id"] for r in records}) != len(records):
            raise ValueError()
        for record in records:
            if (not record["id"] or not record["maya_roots"]
                    or not isinstance(record["maya_members"], dict)
                    or not str(record["package"]).startswith("/Game/")
                    or Path(record["path"]).suffix.lower() != ".fbx"):
                raise ValueError()
            for ident in record["maya_roots"]:
                uuid.UUID(ident)
                if ident not in record["maya_members"]:
                    raise ValueError()
        return records
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("UE 绑定记录异常，已暂停写入。请核对场景文件。") from exc


def _store(records):
    payload = json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cmds.fileInfo(KEY, base64.urlsafe_b64encode(payload).decode("ascii"))


def _token(item):
    return item["id"], item["path"], item["package"]


def _match(roots, records):
    ids = {core.node_id(root) for root in roots}
    found = [item for item in records if ids.intersection(item["maya_members"])]
    if not found:
        return None
    if len(found) != 1 or not ids.issubset(found[0]["maya_members"]):
        raise ValueError("请只选中同一项 UE 绑定中的成员")
    return found[0]


def send(directory, filename=""):
    _, folder = client.destination(str(directory))
    roots = core.selected()
    members, meshes = core.inspect(roots)
    records = links()
    if any(set(members).intersection(item["maya_members"]) for item in records):
        raise ValueError("选中的物体或子层级已有 UE 绑定，请先同步或解除绑定")
    name = filename.strip() or roots[0].split("|")[-1].split(":")[-1]
    if name.lower().endswith(".fbx"):
        name = name[:-4]
    ids = [core.node_id(node) for node in roots]
    bindings = [(r["project"],r["path"]) for r in records if any(
        cmds.ls(k,long=True) for k in r["maya_members"])]
    record = client.send(str(folder), name, lambda path: core.export_fbx(path, roots, meshes),
                         bindings, lambda item: core.confirm_replace(item.path))
    records = [r for r in records if Path(r["path"]) != Path(record["path"])]
    record.update(maya_roots=ids, maya_members=members)
    _store(records + [record])
    return record


def sync(uid, after_save=False):
    records = links()
    index = next((i for i, record in enumerate(records) if record["id"] == uid), None)
    if index is None:
        raise ValueError("当前场景中找不到 UE 绑定")
    item = records[index]
    roots = []
    for ident in item["maya_roots"]:
        paths = cmds.ls(ident, long=True) or []
        if len(paths) != 1:
            raise ValueError("绑定物体缺失或不唯一，已停止同步")
        roots.append(paths[0])
    members, meshes = core.inspect(roots)
    if members != item["maya_members"]:
        raise ValueError("绑定组成员、名称或层级已改变，请恢复原结构或换名发送")
    current = client.sync(item, lambda path: core.export_fbx(path, roots, meshes))
    if not after_save:
        records[index] = current
        _store(records)
    # The client retains the latest receipt without dirtying a just-saved Maya scene.
    return current


def unlink(uid):
    _store([item for item in links() if item["id"] != uid])


class Panel:
    def __init__(self):
        self.projects = client.projects()
        self.records = []
        self.binding = None
        self.enabled = set()
        self.callbacks = []
        self.epoch = 0
        self.busy = False
        self.alive = True
        self.timer = None

    def create(self):
        cmds.window(WINDOW, title="Asset Bridge · Unreal Engine", widthHeight=(430, 530),
                    sizeable=True, retain=False, closeCommand=self.dispose)
        cmds.columnLayout(adjustableColumn=True, rowSpacing=7, columnAttach=("both", 12))
        cmds.separator(style="none", height=4)
        cmds.text(label="Maya   →   Unreal Engine", align="left", font="boldLabelFont")
        self.summary = cmds.text(label="请选择静态模型或组", align="left")
        self.projects_ui = cmds.optionMenu(changeCommand=self.guarded(self.pick_project))
        cmds.menuItem(label="本机 UE 项目 · 或直接选择 Content 文件夹")
        for project in self.projects:
            cmds.menuItem(label=str(project))
        self.folder = cmds.textField(placeholderText="项目目录或 Content 下的文件夹")
        self.choose = cmds.button(label="选择目标文件夹…", height=30,
                                  command=self.guarded(self.browse))
        self.filename = cmds.textField(placeholderText="资产名称 · 留空使用选中模型名称")
        self.path = cmds.text(label="", align="left", wordWrap=True)
        self.go = cmds.button(label="发送到 Unreal Engine", height=36,
                              backgroundColor=(0.13, 0.49, 0.43), command=self.guarded(self.transfer))
        self.auto = cmds.checkBox(label="保存后同步此模型 · 仅本次打开有效",
                                  changeCommand=self.guarded(self.toggle))
        cmds.separator(style="in", height=10)
        cmds.text(label="当前场景的 UE 绑定", align="left")
        self.items = cmds.textScrollList(numberOfRows=3, allowMultiSelection=False)
        cmds.button(label="解除列表中选定的绑定", command=self.guarded(self.unbind))
        self.result = cmds.text(label="", align="left", wordWrap=True, height=40)
        cmds.button(label="刷新 UE 导入状态", command=self.update_status)
        self.status = cmds.text(label="发送或手动同步后，请保存 Maya 场景以保留绑定。",
                                align="left", wordWrap=True, height=48)
        cmds.scriptJob(uiDeleted=[WINDOW, self.dispose], runOnce=True)
        cmds.scriptJob(event=["SelectionChanged", self.refresh], parent=WINDOW)
        scene = om.MSceneMessage
        for event, handler in ((scene.kBeforeNew, self.reset), (scene.kBeforeOpen, self.reset),
                               (scene.kAfterNew, self.scene_ready), (scene.kAfterOpen, self.scene_ready),
                               (scene.kAfterSave, self.saved)):
            self.callbacks.append(scene.addCallback(event, handler))
        self.refresh()
        cmds.showWindow(WINDOW)
        try:
            from PySide6 import QtCore
        except ImportError:
            try:
                from PySide2 import QtCore
            except ImportError:
                return  # The explicit refresh button also works without Qt timers.
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_status)
        self.timer.start(2000)

    def guarded(self, func):
        def run(*args):
            if self.busy or not self.alive:
                return
            self.busy = True
            try:
                func()
            except Exception as exc:
                self.note(str(exc), True)
            finally:
                self.busy = False
                self.refresh()
        return run

    def dispose(self, *args):
        if not self.alive:
            return
        self.alive = False
        self.reset()
        if self.timer is not None:
            self.timer.stop()
            self.timer.deleteLater()
        while self.callbacks:
            om.MMessage.removeCallback(self.callbacks.pop())

    def reset(self, *args):
        self.epoch += 1
        self.enabled.clear()
        self.records = []
        self.binding = None

    def scene_ready(self, *args):
        if self.alive:
            cmds.textField(self.folder, edit=True, text="")
            cmds.textField(self.filename, edit=True, text="")
            cmds.optionMenu(self.projects_ui, edit=True, select=1)
            self.note("场景已切换，保存后同步已关闭")
            self.refresh()

    def note(self, text, error=False):
        if self.alive:
            cmds.text(self.status, edit=True, label=text, annotation=text)
            if error:
                cmds.warning("Asset Bridge · " + text)

    def saved(self, *args):
        if self.alive and not self.busy and self.enabled:
            epoch, expected = self.epoch, self.enabled.copy()
            utils.executeDeferred(lambda: self.flush(epoch, expected))

    def flush(self, epoch, expected):
        if not self.alive or self.busy or epoch != self.epoch:
            return

        def send_saved():
            done, errors = 0, []
            for item in links():
                token = _token(item)
                if token in expected and token in self.enabled and epoch == self.epoch:
                    try:
                        sync(item["id"], after_save=True)
                        done += 1
                    except Exception as exc:
                        errors.append(str(exc))
            if errors:
                self.note("同步失败 · " + errors[0], True)
            elif done:
                self.note("保存后已向 UE 提交 %d 项" % done)
        self.guarded(send_saved)()

    def pick_project(self):
        idx = cmds.optionMenu(self.projects_ui, query=True, select=True) - 2
        value = str(client.destination(str(self.projects[idx]))[1]) if idx >= 0 else ""
        cmds.textField(self.folder, edit=True, text=value)

    def browse(self):
        start = cmds.textField(self.folder, query=True, text=True)
        options = dict(startingDirectory=start) if start and Path(start).is_dir() else {}
        paths = cmds.fileDialog2(fileMode=3, caption="选择 UE 项目或 Content 子目录", **options)
        if paths:
            _, folder = client.destination(paths[0])
            cmds.textField(self.folder, edit=True, text=str(folder))
            cmds.optionMenu(self.projects_ui, edit=True, select=1)

    def update_status(self, *args):
        if not self.alive or self.busy:
            return
        try:
            text = client.status(self.binding) if self.binding else "选中已绑定的物体可查看 UE 导入结果"
        except Exception as exc:
            text = str(exc)
        cmds.text(self.result, edit=True, label=text, annotation=text)

    def refresh(self, *args):
        if self.busy or not self.alive:
            return
        try:
            self.records = links()
            cmds.textScrollList(self.items, edit=True, removeAll=True)
            for item in self.records:
                cmds.textScrollList(self.items, edit=True, append=item["package"])
            roots = core.selected()
            self.binding = item = _match(roots, self.records)
            cmds.optionMenu(self.projects_ui, edit=True, manage=not bool(item))
            cmds.textField(self.folder, edit=True, manage=not bool(item))
            cmds.textField(self.filename, edit=True, manage=not bool(item))
            cmds.button(self.choose, edit=True, manage=not bool(item))
            cmds.checkBox(self.auto, edit=True, manage=bool(item),
                          value=bool(item and _token(item) in self.enabled))
            if item:
                label = "同步更新 · 整组"
                summary = "已绑定 %d 个根物体" % len(item["maya_roots"])
                cmds.textScrollList(self.items, edit=True, selectIndexedItem=self.records.index(item)+1)
            else:
                label = "发送到 Unreal Engine"
                summary = "选中 %d 个根物体 · 包含子层级" % len(roots) if roots else "请选择静态模型或组"
            cmds.text(self.summary, edit=True, label=summary)
            cmds.text(self.path, edit=True, label=item["package"] if item else "多选将导出为一个 FBX")
            cmds.button(self.go, edit=True, label=label, enable=bool(roots))
        except Exception as exc:
            self.binding = None
            cmds.button(self.go, edit=True, enable=False)
            cmds.checkBox(self.auto, edit=True, manage=False)
            cmds.text(self.summary, edit=True, label=str(exc))
        self.update_status()

    def current(self):
        item = _match(core.selected(), links())
        if item != self.binding:
            raise ValueError("选区或目标已变化，请确认后重试")
        return item

    def transfer(self):
        item = self.current()
        if item:
            record = sync(item["id"])
        else:
            if not cmds.textField(self.folder, query=True, text=True).strip():
                self.browse()
                if not cmds.textField(self.folder, query=True, text=True).strip():
                    self.note("已取消，未发送模型")
                    return
            record = send(cmds.textField(self.folder, query=True, text=True),
                          cmds.textField(self.filename, query=True, text=True))
            cmds.textField(self.filename, edit=True, text="")
        self.note("已提交 " + record["package"] + "，请保存 Maya 场景")

    def toggle(self):
        token = _token(self.current())
        if cmds.checkBox(self.auto, query=True, value=True):
            self.enabled.add(token)
            self.note("保存后同步已开启。关闭面板或切换场景后失效。")
        else:
            self.enabled.discard(token)
            self.note("保存后同步已关闭")

    def unbind(self):
        indices = cmds.textScrollList(self.items, query=True, selectIndexedItem=True) or []
        if not indices:
            raise ValueError("请先在列表里选中一个绑定")
        item = self.records[indices[0]-1]
        if cmds.confirmDialog(title="解除 UE 绑定", message="保留源文件和 UE 资产。\n"+item["package"],
                              button=["解除", "取消"], defaultButton="取消",
                              cancelButton="取消", dismissString="取消") == "解除":
            self.enabled.discard(_token(item))
            unlink(item["id"])
            self.note("已解除绑定，文件和资产仍保留。请保存场景。")


def show():
    global active
    if active:
        active.dispose()
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    active = Panel()
    try:
        active.create()
    except Exception:
        active.dispose()
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW, window=True)
        raise
    return active
