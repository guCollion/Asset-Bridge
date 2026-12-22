"""Asset Bridge · 3ds Max 2024. Run on the 3ds Max UI thread only."""
from contextlib import contextmanager
from pathlib import Path
from shutil import copyfile

import qtmax
from PySide2 import QtCore as C, QtWidgets as W
from pymxs import runtime as rt

from .transport import Bridge, LABELS


window = None
_IMAGES = {".bmp", ".dds", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".psd",
           ".tga", ".tif", ".tiff"}


@contextmanager
def _fbx_settings(importing):
    """Use a private FBX preset for one operation, including error paths."""
    rt.pluginManager.loadClass(rt.FBXIMP if importing else rt.FBXEXP)
    setter = rt.FBXImporterSetParam if importing else rt.FBXExporterSetParam

    def set_param(key, *args):
        if str(setter(key, *args)).lower() not in ("true", "ok"):
            raise RuntimeError("FBX 插件无法设置 " + key)

    set_param("PushSettings")
    try:
        set_param("ResetImport" if importing else "ResetExport")
        if importing:
            # Add only. Never update an existing scene node of the same name.
            set_param("Mode", rt.Name("create"))
        else:
            set_param("ASCII", False)
            set_param("UpAxis", "Y")
            set_param("EmbedTextures", False)
            set_param("SmoothingGroups", True)
        for param in ("Animation", "Cameras", "Lights", "GenerateLog"):
            set_param(param, False)
        yield
    finally:
        set_param("PopSettings")


def _geometry(node):
    return rt.superClassOf(node) == rt.GeometryClass


def _selection():
    nodes = list(rt.selection)
    if not any(_geometry(n) for n in nodes):
        raise ValueError("请先选择静态几何体")
    for n in nodes:
        if not _geometry(n) and not rt.isGroupHead(n):
            raise ValueError("请排除灯光、摄影机和辅助对象")
        if n.isHidden or n.isFrozen:
            raise ValueError("请先取消隐藏或解冻 " + n.name)
        if any(str(rt.classOf(m)).lower() in ("skin", "physique") for m in n.modifiers):
            raise ValueError("当前仅支持静态模型，请排除蒙皮物体")
    return nodes


def _bitmaps(nodes):
    files = {}
    for n in nodes:
        if not n.material:
            continue
        for bitmap in rt.getClassInstances(rt.Bitmaptexture, target=n.material):
            if not bitmap.filename:
                continue
            src = Path(bitmap.filename)
            if not src.is_absolute() or not src.is_file():
                resolved = rt.mapPaths.getFullFilePath(str(src))
                if not resolved or not Path(resolved).is_file():
                    raise ValueError("找不到位图 " + src.name)
                src = Path(resolved)
            if src.suffix.lower() not in _IMAGES or src.name.startswith("."):
                raise ValueError("不支持的位图文件 " + src.name)
            key = src.name.casefold()
            if key in files and files[key] != src:
                raise ValueError("不同贴图重名，请先改名 " + src.name)
            files[key] = src
    return files.values()


def export_selected(path):
    """Export exactly the current selection. The transport owns the staging path."""
    path = Path(path)
    if path.suffix.lower() != ".fbx" or path.exists():
        raise ValueError("需要新的 FBX 目标文件")
    images = _bitmaps(_selection())
    with _fbx_settings(False):
        if not rt.exportFile(str(path), rt.Name("noPrompt"), selectedOnly=True, using=rt.FBXEXP):
            raise RuntimeError("3ds Max 导出 FBX 失败")
    if images:
        folder = path.with_suffix(".fbm")
        folder.mkdir(exist_ok=True)
        for image in images:
            copyfile(image, folder / image.name)


def import_fbx(path):
    """Add as new objects, with unique names and the original world positions."""
    path = Path(path)
    if path.suffix.lower() != ".fbx" or not path.is_file():
        raise ValueError("未找到可用的 FBX 文件")
    before = {n.handle: n.name for n in rt.objects}
    with _fbx_settings(True):
        if not rt.importFile(str(path), rt.Name("noPrompt"), using=rt.FBXIMP):
            raise RuntimeError("3ds Max 导入 FBX 失败")
    added = [n for n in rt.objects if n.handle not in before]
    meshes = [n for n in added if _geometry(n)]
    if not meshes:
        raise ValueError("FBX 中未发现新增几何体，请检查场景")
    used = {name.casefold() for name in before.values()}
    for n in added:
        if n.name.casefold() in used:
            n.name = rt.uniqueName(n.name + "_")
        used.add(n.name.casefold())
    rt.select([n for n in added if _geometry(n) or rt.isGroupHead(n)])
    if not before:
        rt.execute("max zoomext sel all")
    rt.redrawViews()
    message = f"已添加 {len(meshes)} 个模型 · {meshes[0].name}"
    return message + ("。保留原位置，可能与原物体重叠。" if before else "")


def _idle():
    app = W.QApplication
    if app.activeModalWidget() or app.activePopupWidget() or app.mouseButtons():
        return False
    playing = getattr(rt, "isAnimPlaying", None)
    return not (callable(playing) and playing())


class Panel(W.QDialog):
    def __init__(self):
        super().__init__(qtmax.GetQMaxMainWindow(), C.Qt.Tool)
        self.setWindowTitle("Asset Bridge  ·  FBX 互传")
        self.setObjectName("AssetBridgeExchangeMax")
        self.setMinimumWidth(334)
        self.resize(356, 337)
        self.setStyleSheet("""
            QDialog {background:#25292e}
            QLabel,QCheckBox {color:#e4e9ec;font:13px "Microsoft YaHei UI"}
            QLabel#title {font:bold 17px "Segoe UI";color:#8be2cc}
            QLabel#muted {color:#b0beca;font-size:12px}
            QPushButton {min-height:34px;border:0;border-radius:4px;
              font:bold 13px "Microsoft YaHei UI";background:#81dcc2;color:#112e26}
            QPushButton:hover {background:#a1f2db}
            QPushButton:disabled {background:#394547;color:#a5b5bb}
        """)
        self.busy = False
        self.closed = False
        self.buttons = {}
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(9)

        def label(text, style=""):
            widget = W.QLabel(text)
            widget.setObjectName(style)
            widget.setTextFormat(C.Qt.PlainText)
            widget.setWordWrap(True)
            layout.addWidget(widget)
            return widget

        label("3ds Max    /    FBX", "title")
        self.selected = label("请选择静态模型", "muted")
        for key in ("blender", "maya"):
            button = W.QPushButton("发送到 " + LABELS[key])
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, target=key: self.send_to(target))
            self.buttons[key] = button
            layout.addWidget(button)
        self.auto = W.QCheckBox("自动接收 · 每次添加为新物体")
        self.auto.setChecked(True)
        layout.addWidget(self.auto)
        self.status = label("请同时打开目标软件的 FBX 互传面板。")
        layout.addStretch()
        label("多选会合为一个 FBX。关闭此窗口即可断开。", "muted")
        self.bridge = Bridge("max")
        self.callback_id = rt.Name("AssetBridgeExchangeSceneHooks")
        self.changing = False
        rt.callbacks.removeScripts(id=self.callback_id)
        for name in ("filePreOpenProcess", "systemPreReset", "systemPreNew"):
            rt.callbacks.addScript(rt.Name(name), self.scene_change, id=self.callback_id, persistent=False)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)
        self.auto.toggled.connect(self._toggle)
        self.finished.connect(self.shutdown)
        W.QApplication.instance().aboutToQuit.connect(self.shutdown)
        try:
            self.refresh()
        except Exception as exc:
            self.note(exc, True)

    def note(self, text, error=False):
        self.status.setText(str(text))
        self.status.setStyleSheet("color:" + ("#ffab95" if error else "#88e0c7"))

    def scene_change(self):
        self.changing = True

    def _toggle(self, on):
        self.note("自动接收已开启" if on else "已暂停接收，仍可发送")

    def refresh(self):
        nodes = list(rt.selection)
        self.selected.setText(f"已选 {len(nodes)} 个物体 · {nodes[0].name}" if nodes else "请选择静态模型")
        peers = self.bridge.peers()
        for key, button in self.buttons.items():
            count = peers.get(key, 0)
            suffix = "" if count == 1 else (" · 未连接" if not count else " · 多个窗口")
            button.setText("发送到 " + LABELS[key] + suffix)
            button.setEnabled(count == 1 and bool(nodes))

    def send_to(self, target):
        if self.busy or self.closed:
            return
        self.busy = True
        try:
            nodes = _selection()
            label = next(n.name for n in nodes if _geometry(n))
            result = self.bridge.send(target, label, export_selected)
            self.note(f"已发往 {LABELS[target]} · {label}")
            return result
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False

    def poll(self):
        if self.busy or self.closed:
            return
        self.busy = True
        try:
            idle = _idle()
            if idle and self.changing:
                self.changing = False
                self.auto.setChecked(False)
                self.note("场景已切换，请按需开启自动接收")
            message = self.bridge.tick(import_fbx if idle and self.auto.isChecked() else None)
            if message:
                self.note(message)
            if idle:
                self.refresh()
            return message
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False

    def shutdown(self, *args):
        if not self.closed:
            self.closed = True
            self.timer.stop()
            self.bridge.close()
            rt.callbacks.removeScripts(id=self.callback_id)

    def closeEvent(self, event):
        self.shutdown()
        event.accept()


def show():
    global window
    if window is None or window.closed:
        if window is not None:
            window.deleteLater()
        window = Panel()
        screen = W.QApplication.primaryScreen().availableGeometry()
        window.move(screen.right() - window.width() - 65, screen.top() + 130)
    window.show()
    window.raise_()
    return window
