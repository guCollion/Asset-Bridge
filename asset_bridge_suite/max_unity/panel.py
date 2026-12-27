from pathlib import Path
from PySide2 import QtWidgets as W, QtCore as C, QtGui as G
import qtmax
from pymxs import runtime as rt
from . import core, transfer

window = None


class Panel(W.QDialog):
    def __init__(self):
        super().__init__(qtmax.GetQMaxMainWindow(), C.Qt.Tool)
        self.setWindowTitle("Asset Bridge   ·   3ds Max ⇄ Unity")
        self.setObjectName("AssetBridgeMax")
        self.setMinimumWidth(350)
        self.resize(370, 430)
        self.setStyleSheet("""
            QDialog {background:#25292e}
            QLabel,QCheckBox {color:#e4e9ec;font: 13px "Microsoft YaHei UI"}
            QLabel#title {font:bold 17px "Segoe UI";color:#8be2cc}
            QLabel#muted {color:#b0beca;font-size:12px}
            QPushButton, QLineEdit, QComboBox {min-height:30px;border:1px solid #535b65;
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
        self.busy = False
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16,16,16,16)
        layout.setSpacing(9)
        def label(text, style=""):
            widget = W.QLabel(text)
            widget.setObjectName(style)
            widget.setTextFormat(C.Qt.PlainText)
            widget.setWordWrap(True)
            layout.addWidget(widget)
            return widget
        def button(text, op, primary=False):
            widget = W.QPushButton(text)
            widget.setAutoDefault(False)
            if primary:
                widget.setObjectName("primary")
            widget.clicked.connect(lambda checked=False: self.run(op))
            layout.addWidget(widget)
            return widget
        label("3ds Max   ⇄   Unity", "title")
        self.selected = label("", "muted")
        self.projects = W.QComboBox()
        self.projects.addItem("本机 Unity 项目 · 可直接选择文件夹", "")
        for root in transfer.recent_projects():
            self.projects.addItem(root.name, str(root))
            self.projects.setItemData(self.projects.count()-1, str(root), C.Qt.ToolTipRole)
        self.projects.activated[int].connect(lambda i: self.run(lambda: self.project(i)))
        layout.addWidget(self.projects)
        self.choose = button("选择目标文件夹…", self.browse)
        self.path = label("尚未选择 Assets 目录")
        self.path.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
        self.filename = W.QLineEdit()
        qtmax.DisableMaxAcceleratorsOnFocus(self.filename, True)
        layout.addWidget(self.filename)
        self.color = button("示例灯换色   ·   绿 / 红", self.recolor)
        self.go = button("发送到 Unity", self.transfer, True)
        self.filename.textChanged.connect(lambda _: self.refresh())
        self.filename.returnPressed.connect(self.go.click)
        self.auto = W.QCheckBox("保存时同步此模型 · 仅本次打开有效")
        self.auto.clicked.connect(lambda checked:self.run(lambda:self.toggle(checked)))
        layout.addWidget(self.auto)
        self.unbind = button("解除绑定", self.unlink)
        self.manage = W.QComboBox()
        self.manage.activated[int].connect(lambda i:self.run(lambda:self.manage_link(i)))
        layout.addWidget(self.manage)
        self.status = label("选中模型发送，或在 Unity 中右键发送 FBX 到 Max。", "muted")
        layout.addStretch()
        label("发送或同步后保存 .max，切回 Unity 查看。","muted")
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(450)
        core.install_hooks(self.note)
        self.refresh()

    def note(self, message, error=False):
        self.status.setText(str(message))
        self.status.setStyleSheet("color:" + ("#ffab95" if error else "#88e0c7"))

    def run(self, task):
        if self.busy:
            return
        self.busy = True
        try:
            task()
        except Exception as exc:
            self.note(exc, True)
        finally:
            self.busy = False
            self.signature = None
            self.refresh()

    def project(self, index):
        root = self.projects.itemData(index)
        self.directory = str(transfer.destination(root)[1]) if root else ""
        self.note("可继续选择 Assets 下的子文件夹")

    def browse(self):
        path = W.QFileDialog.getExistingDirectory(self, "选择 Unity 项目或 Assets 下的目录",
                                                  self.directory or rt.maxFilePath)
        if path:
            root, folder = transfer.destination(path)
            self.directory = str(folder)
            self.projects.setCurrentIndex(max(0,self.projects.findData(str(root))))
            self.note("已选择文件夹")

    def refresh(self):
        if self.busy:
            return
        try:
            nodes = list(rt.selection)
            links = core.read()
            signature = (rt.maxFilePath, rt.maxFileName, [(n.handle,n.name) for n in nodes],
                         [(l['id'], l['path']) for l in links], tuple(core.enabled),
                         self.directory, self.filename.text())
            if self.signature == signature:
                return
            self.manage.clear()
            self.manage.addItem(f"管理场景绑定 · {len(links)} 项")
            for item in links:
                self.manage.addItem("解除 · " + Path(item['path']).name,item['id'])
            self.manage.setVisible(bool(links))
            link = core.selected_link(nodes, links)
            self.uid = link['id'] if link else None
            self.selected.setText(f"{len(nodes)} 个选中物体  ·  {nodes[0].name}" if nodes else "请在视口中选择模型")
            for control in (self.choose,self.projects,self.filename):
                control.setVisible(not link)
            self.color.setVisible(core.demo_material() is not None)
            self.auto.setVisible(bool(link))
            self.unbind.setVisible(bool(link))
            self.go.setEnabled(True)
            self.full_path = link['path'] if link else self.directory
            self.path.setToolTip(self.full_path)
            self.path.setText(self.path.fontMetrics().elidedText(
                self.full_path or "尚未选择 Assets 目录", C.Qt.ElideMiddle, max(280, self.width()-48)))
            if link:
                title = f"同步更新  ·  {len(link['nodes'])} 个绑定物体"
            elif not nodes:
                title = "发送到 Unity · 请先选中模型"
            elif not self.directory:
                title = "选择目标文件夹并发送…"
            else:
                title = "发送到 Unity"
            self.go.setText(title)
            self.go.setToolTip("更新原 Unity 资产：" + self.full_path if link else title)
            self.auto.setChecked(bool(link and core.token(link) in core.enabled))
            self.filename.setPlaceholderText((nodes[0].name+".fbx") if nodes else "文件名 · 可选")
            self.signature = signature
        except Exception as exc:
            self.note(exc, True)
            self.signature = None
            self.go.setText("暂时无法发送 · 请查看下方提示")
            self.go.setToolTip(str(exc))
            self.go.setEnabled(False)

    def link(self):
        link = core.selected_link(list(rt.selection),core.read())
        if (link['id'] if link else None) != self.uid:
            raise ValueError("选区已改变，请确认目标后重试")
        return link

    def transfer(self):
        if not list(rt.selection):
            self.note("请在视口中选中要发送的模型，文件名会保留。", True)
            return
        link = self.link()
        if link:
            result = core.sync(link['id'])
        else:
            if not self.directory:
                self.browse()
                if not self.directory:
                    self.note("已取消，未发送模型")
                    return
            result = core.send(self.directory,self.filename.text(), self.confirm_replace)
            if result is None:
                self.note("已取消覆盖，原文件未修改。可换名发送。")
                return
            self.filename.clear()
        self.note(("已同步 " if link else "已发送 ") + Path(result['path']).name)

    def confirm_replace(self, path, engine="Unity"):
        box = W.QMessageBox(W.QMessageBox.Warning, "覆盖已有 " + engine + " 模型？",
                            "目标已有同名文件，是否备份后覆盖？",
                            W.QMessageBox.Yes | W.QMessageBox.Cancel, self)
        box.setTextFormat(C.Qt.PlainText)
        box.setInformativeText(str(path) + "\n\n将替换整个 FBX 和同名贴图。"
                               "引用它的场景也会更新，模型结构变化可能影响引用。")
        box.button(W.QMessageBox.Yes).setText("备份并覆盖")
        box.button(W.QMessageBox.Cancel).setText("取消")
        box.setDefaultButton(W.QMessageBox.Cancel)
        return box.exec_() == W.QMessageBox.Yes

    def toggle(self, enabled):
        key = core.token(self.link())
        if enabled:
            core.enabled.add(key)
        else:
            core.enabled.discard(key)
        self.note("保存时同步已开启" if enabled else "已关闭保存时同步")

    def recolor(self):
        core.recolor_demo()
        self.note("灯身已换色，点击下方按钮导出")

    def unlink(self):
        self.confirm_remove(self.link())

    def manage_link(self, index):
        uid = self.manage.itemData(index)
        if uid:
            self.confirm_remove(next(l for l in core.read() if l['id']==uid))

    def confirm_remove(self, link):
        if W.QMessageBox.question(self,"解除绑定",
                "解除下列 FBX 的全部绑定？文件仍保留。\n"+link['path'],
                W.QMessageBox.Yes | W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
            core.unlink(link['id'])
            self.note("绑定已解除。Unity 文件仍保留。")

    def closeEvent(self, event):
        self.timer.stop()
        core.remove_hooks()
        event.accept()


def show():
    global window
    if window is not None:
        window.close()
        window.deleteLater()
    window = Panel()
    screen = W.QApplication.primaryScreen().availableGeometry()
    window.move(screen.right()-window.width()-70,screen.top()+135)
    window.show()
    window.raise_()
    return window
