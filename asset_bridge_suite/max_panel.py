"""One modeless Asset Bridge window, hosted by 3ds Max 2024."""
from pathlib import Path

from PySide2 import QtCore as C, QtWidgets as W
import qtmax
import shiboken2

from .ab_exchange import max_host as dcc
from .abgodot import max_ui as gd
from .abue import max_ui as ue
from .max_unity import panel as unity_ui, core as unity_core
from .unity_status import online, projects


window = None
_TOOLBAR = "AssetBridge1Toolbar"


class UnityPage(unity_ui.Panel):
    """Keep the original bindings and add project discovery from Unity's editor package."""
    def __init__(self):
        super().__init__()
        self.receiver = W.QLabel()
        self.receiver.setObjectName("muted")
        self.receiver.setWordWrap(True)
        self.layout().insertWidget(self.layout().indexOf(self.path) + 1, self.receiver)
        self.recent = [Path(self.projects.itemData(i)) for i in range(1, self.projects.count())]
        self.live = None
        self.monitor = C.QTimer(self)
        self.monitor.timeout.connect(self.update_receiver)
        self.monitor.start(2000)
        self.update_receiver()

    def update_receiver(self):
        combo = self.projects
        live = tuple(Path(root) for root in projects())
        if live != self.live and not combo.view().isVisible():
            selected = combo.currentData()
            self.live = live
            for i in range(combo.count() - 1, 0, -1):
                combo.removeItem(i)
            for root in dict.fromkeys([*live, *self.recent]):
                combo.addItem(root.name + (" · 在线" if root in live else ""), str(root))
                combo.setItemData(combo.count() - 1, str(root), C.Qt.ToolTipRole)
            combo.setCurrentIndex(max(0, combo.findData(selected)))
        folder = Path(self.full_path).parent if self.uid else Path(self.directory)
        root = next((p.parent for p in (folder, *folder.parents)
                     if p.name.lower() == "assets" and p.parent in live), None)
        if not self.uid and not self.directory:
            self.receiver.setText(f"在线项目 · {len(live)}    也可选择本地项目")
        elif root and online(str(root)):
            self.receiver.setText("Unity 接收插件在线")
        else:
            self.receiver.setText("未检测到接收插件 · 仍可发送到 Assets")

    def run(self, task):
        super().run(task)
        self.update_receiver()


class Panel(W.QDialog):
    def __init__(self):
        super().__init__(qtmax.GetQMaxMainWindow(), C.Qt.Tool)
        self.setWindowTitle("Asset Bridge  ·  3ds Max")
        self.setObjectName("AssetBridgeSuiteMax")
        self.setAttribute(C.Qt.WA_DeleteOnClose)
        self.setStyleSheet("""
            QDialog#AssetBridgeSuiteMax {background:#25292e}
            QTabWidget::pane {border:0}
            QTabBar::tab {background:#303840;color:#cbd5dc;min-width:83px;min-height:30px;padding:4px 6px;
                          font:13px "Microsoft YaHei UI";border-bottom:2px solid #404850}
            QTabBar::tab:selected {color:#8be2cc;border-bottom-color:#81dcc2}
            QTabBar::tab:hover {background:#3a444e}
            QCheckBox#receive {color:#d5e0e4;font:12px "Microsoft YaHei UI";padding:7px 12px}
        """)
        self.closed = False
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(0)
        self.tabs = W.QTabWidget()
        self.tabs.tabBar().setExpanding(True)
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs)
        self.unity = self._add(UnityPage(), "Unity")
        self.unreal = ue.window = self._add(ue.Panel(), "UE5")
        self.godot = gd.window = self._add(gd.Panel(), "Godot")
        self.exchange = dcc.window = self._add(dcc.Panel(), "FBX 互传")
        # Use the actual receiver control on every tab, including its scene-change logic.
        receive = self.exchange.auto
        receive.setObjectName("receive")
        receive.setText("自动接收 FBX · 从 Unity 接收时绑定原资产")
        self.exchange.layout().removeWidget(receive)
        layout.addWidget(receive)
        receive.show()
        self.tabs.currentChanged.connect(self._changed)
        self._changed(0)
        self.exchange.bridge.enable_unity(self.receive_unity)
        self.resize(402, 535)
        W.QApplication.instance().aboutToQuit.connect(self.shutdown)

    def receive_unity(self, request):
        if self.closed or not self.exchange.auto.isChecked() or self.exchange.changing:
            raise RuntimeError("请在 3ds Max 面板开启自动接收")
        try:
            link = unity_core.receive_unity(request)
        except Exception as exc:
            self.unity.note(str(exc), True)
            raise
        self.unity.signature = None
        self.tabs.setCurrentWidget(self.unity)
        self.unity.refresh()
        self.unity.update_receiver()
        message = "已绑定 " + Path(link["path"]).name
        self.unity.note(message + "。修改后点「同步更新」写回原资产。")
        return message

    def _add(self, page, title):
        page.setParent(self.tabs, C.Qt.Widget)
        page.installEventFilter(self)
        self.tabs.addTab(page, title)
        return page

    def eventFilter(self, source, event):
        # Embedded QDialogs otherwise dismiss only their contents on Escape.
        if event.type() == C.QEvent.KeyPress and event.key() == C.Qt.Key_Escape:
            self.close()
            return True
        return super().eventFilter(source, event)

    def _changed(self, index):
        # Only poll the visible engine's UI. Save hooks and FBX delivery stay active.
        for i, page in enumerate((self.unity, self.unreal, self.godot)):
            if i == index:
                page.refresh()
                page.timer.start()
            else:
                page.timer.stop()
        if index == 0:
            self.unity.update_receiver()
            self.unity.monitor.start()
        else:
            self.unity.monitor.stop()

    def shutdown(self):
        global window
        if self.closed:
            return
        self.closed = True
        self.unity.monitor.stop()
        self.unity.close()
        self.unreal.shutdown()
        self.godot.shutdown()
        gd.window = None
        self.exchange.shutdown()
        if ue.window is self.unreal:
            ue.window = None
        if dcc.window is self.exchange:
            dcc.window = None
        if window is self:
            window = None

    def reject(self):
        self.close()

    def closeEvent(self, event):
        self.shutdown()
        event.accept()


def show():
    global window
    if window is None or not shiboken2.isValid(window) or window.closed:
        window = Panel()
        screen = window.screen().availableGeometry()
        window.move(screen.right() - window.width() - 50,
                    screen.top() + max(0, min(120, screen.height() - window.height())))
    window.showNormal()
    window.raise_()
    window.activateWindow()
    return window


def install_toolbar():
    """Only add our own toolbar. Re-running the startup script is idempotent."""
    main = qtmax.GetQMaxMainWindow()
    if main is None:
        return None
    bar = main.findChild(W.QToolBar, _TOOLBAR)
    if bar is None:
        bar = W.QToolBar("Asset Bridge", main)
        bar.setObjectName(_TOOLBAR)
        bar.setToolButtonStyle(C.Qt.ToolButtonTextOnly)
        bar.addAction("Asset Bridge").triggered.connect(show)
        main.addToolBar(C.Qt.TopToolBarArea, bar)
        bar.show()
    return bar
