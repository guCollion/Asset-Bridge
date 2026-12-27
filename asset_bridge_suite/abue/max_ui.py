"""Asset Bridge for 3ds Max. Scene data, selection and UI stay on the Max thread."""
import json
from pathlib import Path

from PySide2 import QtCore as C, QtWidgets as W
import pymxs
from pymxs import runtime as rt
import qtmax

from ..ab_exchange.max_host import export_selected
from . import client


# Independent of the Unity sender. Only scene-root data travels with a .max.
APP_ID = 149831513
HEADER = "AssetBridgeUE1:"
CALLBACK_ID = rt.Name("AssetBridgeUE2024Hooks")
enabled = set()
window = None
_saving = False


def read():
    raw = rt.getAppData(rt.rootNode, APP_ID)
    if not raw:
        return []
    if not raw.startswith(HEADER):
        raise ValueError("场景数据标记冲突，已停止写入")
    records = json.loads(raw[len(HEADER):])
    if not isinstance(records, list) or any(
            not isinstance(r, dict) or not r.get("max_nodes")
            or not all(r.get(k) for k in ("id", "path", "package")) for r in records):
        raise ValueError("UE 绑定记录不完整，已停止写入")
    return records


def _store(records):
    text = HEADER + json.dumps(records, ensure_ascii=True, separators=(",", ":"))
    if not rt.setAppData(rt.rootNode, APP_ID, text):
        raise RuntimeError("场景未能记录绑定，请检查目标目录")
    rt.setSaveRequired(True)


def token(record):
    return record["id"], record["path"]


def _describe(node):
    return [node.handle, node.name, node.parent.handle if node.parent else None]


def _match(nodes, records):
    handles = {n.handle for n in nodes}
    matches = [r for r in records if any(m[0] in handles for m in r["max_nodes"])]
    if not matches:
        return None
    if len(matches) > 1 or handles.difference(m[0] for m in matches[0]["max_nodes"]):
        raise ValueError("请只选择同一绑定中的物体，或单独选择未绑定模型")
    return matches[0]


def _export(nodes, path):
    previous = list(rt.selection)
    with pymxs.undo(False):
        try:
            rt.select(nodes)
            if {n.handle for n in rt.selection} != {n.handle for n in nodes}:
                raise ValueError("无法精确选中绑定物体，请检查组、隐藏或冻结状态")
            export_selected(path)
        finally:
            if previous:
                rt.select(previous)
            else:
                rt.clearSelection()


def send(directory, filename="", confirm=None):
    nodes = list(rt.selection)
    if not nodes:
        raise ValueError("请先选择静态几何体")
    if len({n.name.casefold() for n in nodes}) != len(nodes):
        raise ValueError("所选物体有重名，请先改成不同名称")
    records = read()
    if _match(nodes, records):
        raise ValueError("选区已有绑定，请使用同步更新")
    name = filename.strip() or nodes[0].name
    if name.lower().endswith(".fbx"):
        name = name[:-4]
    members = [_describe(n) for n in nodes]
    bindings = [(r["project"], r["path"]) for r in records if any(
        rt.maxOps.getNodeByHandle(m[0]) is not None for m in r["max_nodes"])]
    def export(path):
        if members != [_describe(n) for n in rt.selection] or records != read():
            raise ValueError("场景或选区发生变化，请重新发送")
        _export(nodes, path)
    record = client.send(str(directory), name, export, bindings, confirm)
    records = [r for r in records if Path(r["path"]) != Path(record["path"])]
    record["max_nodes"] = members
    _store(records + [record])
    return record


def sync(uid):
    records = read()
    for index, record in enumerate(records):
        if record["id"] != uid:
            continue
        nodes = []
        for member in record["max_nodes"]:
            node = rt.maxOps.getNodeByHandle(member[0])
            if not node or _describe(node) != member:
                raise ValueError("物体缺失、更名或改变了父级，请恢复原结构：" + member[1])
            nodes.append(node)
        result = client.sync(record, lambda p: _export(nodes, p))
        result["max_nodes"] = record["max_nodes"]
        records[index] = result
        _store(records)
        return result
    raise ValueError("场景中找不到这个 UE 绑定")


def _demo_material():
    nodes = list(rt.selection)
    if len(nodes) == 1 and nodes[0].name == "MaxLamp":
        mat = nodes[0].material
        if mat and rt.isProperty(mat, rt.Name("materialList")):
            return next((m for m in mat.materialList if m and m.name == "Spruce"
                         and rt.isProperty(m, rt.Name("diffuse"))), None)


def recolor_demo():
    material = _demo_material()
    if not material:
        raise ValueError("请先选择 MaxLamp 示例灯")
    with pymxs.undo(True, "Asset Bridge - Lamp color"):
        material.diffuse = rt.color(225, 62, 48) if material.diffuse.r < 140 else rt.color(22, 113, 106)
    rt.redrawViews()


def _pre_save():
    global _saving
    if _saving or not enabled or window is None or window.closed:
        return
    _saving = True
    try:
        info = rt.callbacks.notificationParam()
        if not info or info[0] != 1:  # Normal saves, excluding Hold and Autobackup.
            return
        count, errors = 0, []
        for record in read():
            if token(record) in enabled:
                try:
                    sync(record["id"])
                    count += 1
                except Exception as exc:
                    errors.append(str(exc))
        window.note(errors[0] if errors else f"保存时已提交 {count} 项", bool(errors))
    except Exception as exc:
        window.note(exc, True)
    finally:
        _saving = False


class Panel(W.QDialog):
    def __init__(self):
        super().__init__(qtmax.GetQMaxMainWindow(), C.Qt.Tool)
        self.setWindowTitle("Asset Bridge · Unreal Engine")
        self.setObjectName("AssetBridgeUnrealMax")
        self.setMinimumWidth(360)
        self.resize(385, 460)
        self.setStyleSheet("""
            QDialog {background:#25292e}
            QLabel,QCheckBox {color:#e4e9ec;font:13px "Microsoft YaHei UI"}
            QLabel#title {font:bold 17px "Segoe UI";color:#8be2cc}
            QLabel#muted {color:#b0beca;font-size:12px}
            QPushButton,QLineEdit,QComboBox {min-height:30px;border:1px solid #535b65;
            border-radius:4px;padding:0 8px;font:13px "Microsoft YaHei UI";color:#edf3f4}
            QLineEdit,QComboBox {background:#181d22}
            QPushButton {background:#3a424a}
            QPushButton:hover {background:#495663}
            QPushButton#primary {background:#81dcc2;color:#112e26;font-weight:bold;
            min-height:38px;border:0}
            QPushButton#primary:hover {background:#a1f2db}
            QPushButton#primary:disabled {background:#394b4a;color:#849d9a}
        """)
        self.directory = ""
        self.uid = None
        self.signature = None
        self.closed = self.busy = self.scene_changed = False
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(9)

        def label(text, style=""):
            widget = W.QLabel(text)
            widget.setObjectName(style)
            widget.setWordWrap(True)
            widget.setTextFormat(C.Qt.PlainText)
            layout.addWidget(widget)
            return widget

        def button(text, fn):
            widget = W.QPushButton(text)
            widget.setAutoDefault(False)
            widget.clicked.connect(lambda checked=False: self.run(fn))
            layout.addWidget(widget)
            return widget

        label("3ds Max   →   Unreal Engine", "title")
        self.selected = label("", "muted")
        self.projects = W.QComboBox()
        self.projects.addItem("本机 UE 项目 · 也可直接选择文件夹", "")
        for root in client.projects():
            self.projects.addItem(root.name, str(root))
            self.projects.setItemData(self.projects.count()-1, str(root), C.Qt.ToolTipRole)
        self.projects.activated[int].connect(lambda i: self.run(lambda: self.project(i)))
        layout.addWidget(self.projects)
        self.choose = button("选择 Content 目标文件夹…", self.browse)
        self.path = label("")
        self.path.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        self.filename = W.QLineEdit()
        qtmax.DisableMaxAcceleratorsOnFocus(self.filename, True)
        layout.addWidget(self.filename)
        self.color = button("示例灯换色 · 绿 / 红", self.recolor)
        self.go = button("发送到 Unreal Engine", self.transfer)
        self.go.setObjectName("primary")
        self.filename.textChanged.connect(lambda _: self.refresh())
        self.filename.returnPressed.connect(self.go.click)
        self.auto = W.QCheckBox("保存时同步此模型 · 仅本次打开有效")
        self.auto.clicked.connect(lambda checked: self.run(lambda: self.toggle(checked)))
        layout.addWidget(self.auto)
        self.manage = W.QComboBox()
        self.manage.activated[int].connect(lambda i: self.run(lambda: self.unlink(i)))
        layout.addWidget(self.manage)
        self.status = label("多选会合为一个 FBX。", "muted")
        self.receiver = label("", "muted")
        layout.addStretch()
        label("提交后保存 .max，以保留源文件绑定。", "muted")
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(900)
        self.finished.connect(self.shutdown)
        W.QApplication.instance().aboutToQuit.connect(self.shutdown)
        rt.callbacks.removeScripts(id=CALLBACK_ID)
        rt.callbacks.addScript(rt.Name("filePreSaveProcess"), _pre_save,
                               id=CALLBACK_ID, persistent=False)
        for event in ("filePreOpenProcess", "systemPreReset", "systemPreNew"):
            rt.callbacks.addScript(rt.Name(event), self.reset, id=CALLBACK_ID, persistent=False)
        self.refresh()

    def reset(self):
        enabled.clear()
        self.scene_changed = True

    def shutdown(self, *args):
        if not self.closed:
            self.closed = True
            self.timer.stop()
            enabled.clear()
            rt.callbacks.removeScripts(id=CALLBACK_ID)

    def closeEvent(self, event):
        self.shutdown()
        event.accept()

    def note(self, message, error=False):
        self.status.setText(str(message))
        self.status.setStyleSheet("color:" + ("#ffab95" if error else "#88e0c7"))

    def run(self, fn):
        if self.closed or self.busy or _saving:
            return
        self.busy = True
        try:
            fn()
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False
            self.signature = None
            self.refresh()

    def project(self, index):
        root = self.projects.itemData(index)
        self.directory = str(client.destination(root)[1]) if root else ""
        self.note("可继续选择 Content 下的子目录")

    def browse(self):
        path = W.QFileDialog.getExistingDirectory(self, "选择 UE 项目或 Content 下的目录",
                                                  self.directory or rt.maxFilePath)
        if path:
            root, folder = client.destination(path)
            self.directory = str(folder)
            self.projects.setCurrentIndex(max(0, self.projects.findData(str(root))))
            self.note("已选择目标文件夹")

    def refresh(self):
        if self.closed or self.busy or _saving or W.QApplication.activeModalWidget():
            return
        try:
            if self.scene_changed:
                self.scene_changed = False
                self.signature = None
                self.directory = ""
                self.filename.clear()
                self.projects.setCurrentIndex(0)
                self.note("场景已切换，保存时同步已关闭")
            nodes, records = list(rt.selection), read()
            record = _match(nodes, records)
            self.receiver.setText(client.status(record) if record else "")
            sig = ([(n.handle, n.name) for n in nodes], [token(r) for r in records],
                   self.directory, self.filename.text(), frozenset(enabled))
            if sig == self.signature:
                return
            self.manage.clear()
            self.manage.addItem(f"管理 UE 绑定 · {len(records)} 项")
            for row in records:
                self.manage.addItem("解除 · " + row["package"], row["id"])
            self.manage.setVisible(bool(records))
            self.uid = record["id"] if record else None
            self.selected.setText(f"已选 {len(nodes)} 个物体 · {nodes[0].name}" if nodes else "请选择静态模型")
            for control in (self.choose, self.projects, self.filename):
                control.setVisible(not record)
            self.color.setVisible(not record and _demo_material() is not None)
            self.auto.setVisible(bool(record))
            self.auto.setChecked(bool(record and token(record) in enabled))
            display = record["package"] if record else self.directory
            self.path.setToolTip(display)
            self.path.setText(self.path.fontMetrics().elidedText(
                display or "尚未选择 Content 目录", C.Qt.ElideMiddle, max(280,self.width()-48)))
            self.path.setToolTip(record["path"] if record else self.directory)
            self.filename.setPlaceholderText((nodes[0].name if nodes else "资产名") + " · 可选")
            self.go.setText(f"同步更新 · {len(record['max_nodes'])} 个绑定物体" if record else "发送到 Unreal Engine")
            if not nodes:
                self.go.setText("发送到 Unreal Engine · 请先选中模型")
            elif not record and not self.directory:
                self.go.setText("选择目标文件夹并发送…")
            self.go.setEnabled(True)
            self.signature = sig
        except Exception as exc:
            self.note(exc, True)
            self.signature = None
            self.go.setText("暂时无法发送 · 请查看下方提示")
            self.go.setEnabled(False)

    def current(self):
        record = _match(list(rt.selection), read())
        if (record["id"] if record else None) != self.uid:
            raise ValueError("选区已改变，请确认目标后重试")
        return record

    def transfer(self):
        from ..max_unity.panel import Panel as UnityPanel
        if not list(rt.selection):
            self.note("请先在视口中选中模型，文件名会保留。", True)
            return
        if self.current():
            record = sync(self.uid)
        else:
            if not self.directory:
                self.browse()
                if not self.directory:
                    self.note("已取消，未发送模型")
                    return
            record = send(self.directory, self.filename.text(),
                          lambda item: UnityPanel.confirm_replace(self, item.path, item.engine))
            self.filename.clear()
        self.note("已提交 " + Path(record["path"]).name)

    def toggle(self, checked):
        key = token(self.current())
        if checked:
            enabled.add(key)
        else:
            enabled.discard(key)
        self.note("保存时同步已开启" if checked else "已关闭保存时同步")

    def recolor(self):
        recolor_demo()
        self.note("灯身已换色，请点击下方按钮提交")

    def unlink(self, index):
        uid = self.manage.itemData(index)
        if uid:
            records = read()
            row = next(item for item in records if item["id"] == uid)
            if W.QMessageBox.question(self, "解除绑定",
                    "仅解除绑定，保留 UE 资产和 FBX。\n" + row["package"],
                    W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No) == W.QMessageBox.Yes:
                enabled.discard(token(row))
                records.remove(row)
                _store(records)
                self.note("已解除绑定，UE 资产和 FBX 保留")


def show():
    global window
    if window is None or window.closed:
        if window is not None:
            window.deleteLater()
        window = Panel()
        screen = W.QApplication.primaryScreen().availableGeometry()
        window.move(screen.right() - window.width() - 60, screen.top() + 135)
    window.show()
    window.raise_()
    return window
