"""One native Maya window for the existing FBX, Unity and Unreal adapters."""
from pathlib import Path

from maya import cmds
from maya.api import OpenMaya as om

from .ab_exchange import maya_host as exchange
from .ab_exchange.maya_asset_bridge import panel as unity
from .abgodot import maya_ui as godot
from .abue import maya_ui as unreal
from .unity_status import online, projects

WINDOW = "AssetBridgeSuiteMaya"
active = None


def _page(tabs):
    scroll = cmds.scrollLayout(parent=tabs, childResizable=True)
    cmds.columnLayout(parent=scroll, adjustableColumn=True, rowSpacing=7,
                      columnAttach=("both", 12))
    cmds.separator(height=5, style="none")
    return scroll


def _unity_menu(panel):
    # Re-evaluate live projects when the menu opens. Keep a manually picked subfolder.
    recent = tuple(panel.projects)
    previous = None

    def update(*_):
        nonlocal previous
        live = tuple(Path(p) for p in projects())
        if previous == live:
            return
        menu = panel.projects_ui
        selected = None
        if previous is not None:
            index = cmds.optionMenu(menu, query=True, select=True) - 2
            if 0 <= index < len(panel.projects):
                selected = panel.projects[index]
            cmds.optionMenu(menu, edit=True, deleteAllItems=True)
        panel.projects = list(dict.fromkeys(live + recent))
        cmds.menuItem(parent=menu, label="选择 Unity 项目 · 也可直接选择文件夹")
        for root in panel.projects:
            prefix = "在线 · " if root in live and online(str(root)) else ""
            cmds.menuItem(parent=menu, label=prefix + str(root))
        if selected in panel.projects:
            cmds.optionMenu(menu, edit=True, select=panel.projects.index(selected) + 2)
        previous = live

    update()
    cmds.optionMenu(panel.projects_ui, edit=True, postMenuCommand=update)


def _engine_page(tabs, panel, is_unity):
    page = _page(tabs)
    guard = panel.safe if is_unity else panel.guarded
    panel.summary = cmds.text(label="", align="left", font="boldLabelFont")
    if is_unity:
        panel.mode = cmds.radioButtonGrp(numberOfRadioButtons=2, select=1,
                    labelArray2=["Unity · Assets", "FBX 交换文件夹"],
                    columnWidth2=(165, 175), changeCommand=panel.change_mode)
    panel.projects_ui = cmds.optionMenu(changeCommand=guard(panel.pick_project))
    if is_unity:
        _unity_menu(panel)
    else:
        cmds.menuItem(label="选择 Godot 项目或子目录" if isinstance(panel,godot.Panel) else "选择 UE 项目或 Content 子目录")
        for project in panel.projects:
            cmds.menuItem(label=str(project))
    panel.folder = cmds.textField(placeholderText="目标文件夹")
    panel.choose = cmds.button(label="选择目标文件夹…", height=29, command=guard(panel.browse))
    panel.filename = cmds.textField(placeholderText="资产名称 · 留空使用模型名")
    panel.path = cmds.text(label="", align="left", wordWrap=True)
    panel.go = cmds.button(label="发送 FBX", height=36, enable=False,
                           backgroundColor=(0.13, 0.49, 0.43), command=guard(panel.transfer))
    panel.auto = cmds.checkBox(label="保存后同步此模型 · 仅本次打开有效",
                               changeCommand=guard(panel.toggle))
    cmds.separator(height=10, style="in")
    cmds.text(label="当前场景的绑定", align="left")
    panel.items = cmds.textScrollList(numberOfRows=3, allowMultiSelection=False)
    cmds.button(label="解除选定的绑定", command=guard(panel.unlink if is_unity else panel.unbind))
    if is_unity:
        cmds.button(label="从本机导入 FBX…", height=30, command=guard(panel.bring_in))
    else:
        panel.result = cmds.text(label="", align="left", wordWrap=True, height=40)
        cmds.button(label="刷新文件状态", command=panel.update_status)
    panel.status = cmds.text(label="发送后请保存 Maya 场景以保留绑定。",
                             align="left", wordWrap=True, height=48)
    return page


def _exchange_page(tabs, panel):
    page = _page(tabs)
    panel.selected = cmds.text(label="", align="left", font="boldLabelFont")
    for target in ("blender", "max"):
        panel.buttons[target] = cmds.button(
            label="发送到 " + exchange.LABELS[target], height=36, enable=False,
            backgroundColor=(0.13, 0.49, 0.43),
            command=lambda *_, key=target: panel.send_to(key))
    cmds.text(label="请同时打开目标软件的 Asset Bridge 面板。多选会合为一个 FBX。",
              align="left", wordWrap=True)
    return page


class Panel:
    def __init__(self):
        self.closed = False
        self.callbacks = []
        self.unity = unity.Panel()
        self.unreal = unreal.Panel()
        self.godot = godot.Panel()
        self.exchange = exchange.Panel()

    def create(self):
        cmds.window(WINDOW, title="Asset Bridge  |  Maya", widthHeight=(460, 630),
                    sizeable=True, retain=False, closeCommand=self.close)
        cmds.scriptJob(uiDeleted=[WINDOW, self.close], runOnce=True)
        layout = cmds.formLayout()
        header = cmds.columnLayout(parent=layout, adjustableColumn=True, rowSpacing=4,
                                   columnAttach=("both", 12))
        self.exchange.auto = cmds.checkBox(label="自动接收 FBX · Unity 来件绑定原资产，其他来件新增物体",
                                           value=True, changeCommand=self.exchange.toggle)
        self.exchange.status = cmds.text(label="关闭窗口将断开互传并停止保存后同步。",
                                         align="left", wordWrap=True, height=32)
        tabs = self.tabs = cmds.tabLayout(parent=layout)
        cmds.formLayout(layout, edit=True, attachForm=[
            (header, "top", 8), (header, "left", 0), (header, "right", 0),
            (tabs, "left", 4), (tabs, "right", 4), (tabs, "bottom", 4)],
            attachControl=[(tabs, "top", 4, header)])
        pages = [(_engine_page(tabs, self.unity, True), "Unity"),
                 (_engine_page(tabs, self.unreal, False), "Unreal Engine"),
                 (_engine_page(tabs, self.godot, False), "Godot"),
                 (_exchange_page(tabs, self.exchange), "FBX 互传")]
        cmds.tabLayout(tabs, edit=True, tabLabel=pages, selectTabIndex=1)
        cmds.scriptJob(event=["SelectionChanged", self.refresh], parent=WINDOW)
        scene = om.MSceneMessage
        for event, callback in (
                (scene.kBeforeNew, self.before_change), (scene.kBeforeOpen, self.before_change),
                (scene.kAfterNew, self.scene_ready), (scene.kAfterOpen, self.scene_ready),
                (scene.kAfterSave, self.saved), (scene.kMayaExiting, self.close)):
            self.callbacks.append(scene.addCallback(event, callback))
        self.refresh()
        self.unreal.timer = exchange.QtCore.QTimer()
        self.unreal.timer.timeout.connect(self.unreal.update_status)
        self.unreal.timer.start(2000)
        self.godot.timer = exchange.QtCore.QTimer()
        self.godot.timer.timeout.connect(self.godot.update_status)
        self.godot.timer.start(2000)
        self.exchange.bridge.enable_unity(self.receive_unity)
        self.exchange.timer.start(1000)
        cmds.showWindow(WINDOW)

    def receive_unity(self, request):
        if self.closed or self.unity.busy or self.exchange.scene_changed:
            raise RuntimeError("Maya 正在切换场景或同步，请稍后重发")
        self.unity.busy = True
        try:
            unity.import_unity(request)
        finally:
            self.unity.busy = False
        cmds.tabLayout(self.tabs, edit=True, selectTabIndex=1)
        self.refresh()
        self.unity.note("已绑定 Unity 原资产。修改后点同步更新，保存 Maya 场景可保留绑定。")
        return "已导入并绑定 " + request.asset

    def refresh(self, *_):
        if not self.closed:
            self.unity.refresh()
            self.unreal.refresh()
            self.godot.refresh()
            self.exchange.refresh()

    def before_change(self, *_):
        self.exchange.pause()
        self.unity.reset()
        self.unreal.reset()
        self.godot.reset()

    def scene_ready(self, *_):
        if not self.closed:
            self.unity.scene_ready()
            self.unreal.scene_ready()
            self.godot.scene_ready()
            cmds.checkBox(self.exchange.auto, edit=True, value=False)

    def saved(self, *_):
        if not self.closed:
            self.unity.saved()
            self.unreal.saved()
            self.godot.saved()

    def close(self, *_):
        global active
        if self.closed:
            return
        self.closed = True
        if active is self:
            active = None
        removals = [self.unity.dispose, self.unreal.dispose, self.godot.dispose, self.exchange.shutdown]
        while self.callbacks:
            ident = self.callbacks.pop()
            removals.append(lambda key=ident: om.MMessage.removeCallback(key))
        for cleanup in removals:
            try:
                cleanup()
            except Exception as exc:
                cmds.warning("Asset Bridge · " + str(exc))


def show():
    global active
    if active and not active.closed:
        if cmds.window(WINDOW, exists=True):
            cmds.showWindow(WINDOW)
            return active
        active.close()
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    panel = Panel()
    active = panel
    try:
        panel.create()
    except Exception:
        panel.close()
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW, window=True)
        raise
    return panel
