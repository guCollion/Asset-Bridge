"""Maya FBX exchange. All Maya commands run on the UI thread, at idle."""
from pathlib import Path

from maya import cmds, utils
from maya.api import OpenMaya as om
try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtWidgets

from .maya_asset_bridge import core, panel
from .transport import Bridge, LABELS

WINDOW = "AssetBridgeExchangeMaya"
window = None


def export_selected(path):
    """Export only the selected static meshes and their children."""
    path = Path(path)
    if path.suffix.lower() != ".fbx" or path.exists():
        raise ValueError("请选择新的 FBX 文件")
    roots = core.selected()
    _, meshes = core.inspect(roots)
    core.export_fbx(path, roots, meshes)


def import_fbx(path):
    """Add one FBX in a fresh namespace. Select only newly imported mesh roots."""
    previous = cmds.ls(selection=True, long=True) or []
    old_meshes = set(cmds.ls(type="mesh", long=True) or [])
    old_transforms = set(cmds.ls(type="transform", long=True) or [])
    try:
        # Uses FBXImportMode add with script-node execution disabled.
        panel.import_fbx(path)
        shapes = [m for m in cmds.ls(type="mesh", long=True) or []
                  if m not in old_meshes and not cmds.getAttr(m + ".intermediateObject")]
        roots = []
        for mesh in shapes:
            root = mesh.rpartition("|")[0]
            if not root or root in old_transforms:
                continue
            while True:
                parent = root.rpartition("|")[0]
                if not parent or parent in old_transforms:
                    break
                root = parent
            if root not in roots:
                roots.append(root)
        if not roots:
            raise ValueError("FBX 中未找到新增网格，请检查当前场景")
        cmds.select(roots, replace=True, noExpand=True)
        return "已添加 %d 个网格" % len(shapes)
    except Exception:
        if previous:
            cmds.select(previous, replace=True, noExpand=True)
        else:
            cmds.select(clear=True)
        raise


def _idle():
    app = QtWidgets.QApplication
    if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
        return False
    mouse = getattr(QtCore.Qt, "MouseButton", QtCore.Qt)
    if app.mouseButtons() != mouse.NoButton or cmds.play(query=True, state=True):
        return False
    # Older Maya versions only expose some of these checks.
    file_io = getattr(om, "MFileIO", None)
    return not any(getattr(file_io, check, lambda: False)()
                   for check in ("isReadingFile", "isWritingFile", "isNewingFile"))


class Panel:
    def __init__(self):
        self.bridge = Bridge("maya")
        self.buttons = {}
        self.callbacks = []
        self.busy = self.closed = self.pending = self.scene_changed = False
        self.receipt = None
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.schedule)
        self.signature = None

    def create(self):
        cmds.window(WINDOW, title="Asset Bridge  ·  FBX 互传", widthHeight=(370, 310),
                    sizeable=True, retain=False, closeCommand=self.shutdown)
        cmds.columnLayout(adjustableColumn=True, rowSpacing=9, columnAttach=("both", 14))
        cmds.separator(height=4, style="none")
        cmds.text(label="Maya    /    FBX", align="left", font="boldLabelFont")
        self.selected = cmds.text(label="请选择静态模型", align="left")
        for key in ("blender", "max"):
            self.buttons[key] = cmds.button(
                label="发送到 " + LABELS[key], height=35, enable=False,
                backgroundColor=(0.13, 0.49, 0.43),
                command=lambda *_, target=key: self.send_to(target))
        self.auto = cmds.checkBox(label="自动接收 · 每次添加为新物体", value=True,
                                  changeCommand=self.toggle)
        self.status = cmds.text(label="请同时打开目标软件的 FBX 互传面板。",
                                align="left", wordWrap=True, height=54)
        cmds.text(label="多选会合为一个 FBX。关闭此窗口即可断开。", align="left")
        cmds.scriptJob(uiDeleted=[WINDOW, self.shutdown], runOnce=True)
        scene = om.MSceneMessage
        for event, callback in ((scene.kBeforeNew, self.pause),
                                (scene.kBeforeOpen, self.pause),
                                (scene.kMayaExiting, self.shutdown)):
            self.callbacks.append(scene.addCallback(event, callback))
        cmds.showWindow(WINDOW)
        self.refresh()
        self.timer.start(1000)

    def shutdown(self, *_):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.timer.deleteLater()
        self.bridge.close()
        while self.callbacks:
            om.MMessage.removeCallback(self.callbacks.pop())

    def pause(self, *_):
        # Do not apply a queued transfer to a different scene without opting back in.
        self.scene_changed = True

    def toggle(self, enabled, *_):
        self.scene_changed = False
        self.note("自动接收已开启" if enabled else "已暂停接收，仍可发送")

    def note(self, message, error=False):
        if not self.closed:
            cmds.text(self.status, edit=True, label=str(message), annotation=str(message))
            if error:
                cmds.warning("Asset Bridge · " + str(message))

    def refresh(self):
        peers = self.bridge.peers()
        try:
            roots = core.selected()
            text = ("已选 %d 个根物体 · %s" % (len(roots), roots[0].split("|")[-1])
                    if roots else "请选择静态模型或组")
        except ValueError as exc:
            roots, text = [], str(exc)
        signature = (text, peers)
        if signature == self.signature:
            return
        self.signature = signature
        cmds.text(self.selected, edit=True, label=text)
        for key, button in self.buttons.items():
            count = peers.get(key, 0)
            suffix = "" if count == 1 else (" · 未连接" if not count else " · 多个窗口")
            cmds.button(button, edit=True, label="发送到 " + LABELS[key] + suffix,
                        enable=bool(roots) and count == 1)

    def send_to(self, target):
        if self.busy or self.closed:
            return
        self.busy = True
        try:
            roots = core.selected()
            if not roots:
                raise ValueError("请先选择静态模型")
            label = roots[0].split("|")[-1].split(":")[-1]
            result = self.bridge.send(target, label, export_selected)
            self.note("已发往 %s · %s" % (LABELS[target], result.name))
            return result
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False

    def schedule(self):
        if not self.closed and not self.busy and not self.pending:
            self.pending = True
            utils.executeDeferred(self.poll)

    def poll(self):
        self.pending = False
        if self.busy or self.closed:
            return
        self.busy = True
        try:
            if not _idle():
                self.receipt = self.bridge.tick(None) or self.receipt
                return
            if self.receipt:
                self.note(self.receipt)
                self.receipt = None
            if self.scene_changed:
                self.scene_changed = False
                cmds.checkBox(self.auto, edit=True, value=False)
                self.note("场景已切换，请重新勾选自动接收")
            receive = (cmds.checkBox(self.auto, query=True, value=True)
                       and cmds.selectMode(query=True, object=True))
            message = self.bridge.tick(import_fbx if receive else None)
            if message:
                self.note(message)
            self.refresh()
            return message
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False


def show():
    global window
    if window and not window.closed:
        if cmds.window(WINDOW, exists=True):
            cmds.showWindow(WINDOW)
            return window
        window.shutdown()
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    window = Panel()
    try:
        window.create()
    except Exception:
        window.shutdown()
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW, window=True)
        raise
    return window
