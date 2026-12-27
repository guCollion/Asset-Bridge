"""Native Maya UI. Keeps every callback scoped to the lifetime of the window."""
from pathlib import Path
import re
import uuid
from maya import cmds, mel, utils
from maya.api import OpenMaya as om
from . import core, transfer

WINDOW = "AssetBridgeMayaWindowV1"
active = None


def _import_nodes(source, name):
    path = Path(source).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".fbx":
        raise ValueError("仅支持 FBX 文件")
    if not cmds.pluginInfo("fbxmaya", query=True, loaded=True):
        cmds.loadPlugin("fbxmaya", quiet=True)
    mel.eval("FBXPushSettings;")
    try:
        mel.eval("FBXResetImport;")
        mel.eval("FBXImportMode -v add;")
        return cmds.file(path.as_posix(), i=True, type="FBX", namespace=name,
                         mergeNamespacesOnClash=False, returnNewNodes=True,
                         executeScriptNodes=False) or []
    finally:
        mel.eval("FBXPopSettings;")


def import_fbx(source):
    path = Path(source)
    space = "Bridge_" + re.sub("[^A-Za-z0-9_]", "_", path.stem)
    name = space
    serial = 1
    while cmds.namespace(exists=":" + name):
        serial += 1
        name = space + "_" + str(serial)
    nodes = _import_nodes(path, name)
    transforms = cmds.ls(nodes, type="transform", long=True) if nodes else []
    if transforms:
        roots = [t for t in transforms if t.rpartition("|")[0] not in transforms]
        if roots:
            cmds.select(roots, replace=True, noExpand=True)
    return path.name


def import_unity(request):
    """Use Add mode and a fresh namespace, but never export that namespace to Unity."""
    core.check_unity_request(request)
    existing = set(cmds.ls(type="transform", long=True) or [])
    occupied = {node.rsplit("|", 1)[-1] for node in existing}
    for name in request.models:
        if not name or ":" in name or "|" in name or cmds.namespace(validateName=name) != name:
            raise ValueError("Maya 无法保留 FBX 节点名称：" + name)
        if name in occupied:
            raise ValueError("场景已有同名物体，请在空场景接收：" + name)
    source = request.checkout()
    previous = cmds.ls(selection=True, long=True) or []
    space = "UnityFBX_" + uuid.uuid4().hex
    namespace = ":" + space
    if cmds.namespace(exists=namespace):
        raise ValueError("临时命名空间已占用，请重新发送")
    try:
        nodes = _import_nodes(source, namespace)
        added = set(cmds.ls(type="transform", long=True) or []) - existing
        imported = set(cmds.ls(nodes, type="transform", long=True) or []) if nodes else set()
        if not added or imported != added:
            raise ValueError("无法确认新增模型，请检查 FBX")
        names = sorted(node.rsplit("|", 1)[-1] for node in added)
        if names != sorted(space + ":" + name for name in request.models):
            raise ValueError("Maya 改变了模型名称或结构，请核对 FBX")
        roots = sorted(node for node in added if not node.rpartition("|")[0])
        members, _ = core.inspect(roots)
        if set(members.values()) != added:
            raise ValueError("存在非独立模型层级")
        request.validate()
        # Maya refuses name conflicts unless force=True. Preserve material names too.
        try:
            cmds.namespace(moveNamespace=(namespace, ":"))
        except RuntimeError as error:
            raise ValueError("节点或材质名称冲突，请在空场景接收") from error
        cmds.namespace(removeNamespace=namespace)  # only succeeds when empty
        restored = {ident: path.replace("|" + space + ":", "|") for ident, path in members.items()}
        if any((cmds.ls(ident, long=True) or []) != [path] for ident, path in restored.items()):
            raise ValueError("Maya 未能保留节点名称和层级")
        roots = sorted(path for path in restored.values() if not path.rpartition("|")[0])
        cmds.select(roots, replace=True, noExpand=True)
        return core.bind_unity(request, roots)
    except Exception as exc:
        if previous:
            cmds.select(previous, replace=True, noExpand=True)
        else:
            cmds.select(clear=True)
        raise ValueError("未建立 Unity 绑定，已保留现场供检查。" + str(exc)) from exc


class Panel:
    def __init__(self):
        self.uid = None
        self.enabled = set()
        self.callbacks = []
        self.epoch = 0
        self.busy = False
        self.alive = True
        self.projects = transfer.recent_projects()
        self.records = []

    def create(self):
        cmds.window(WINDOW, title="Asset Bridge  |  Maya → Unity", widthHeight=(410, 555),
                    sizeable=True, retain=False)
        cmds.columnLayout(adjustableColumn=True, rowSpacing=7, columnAttach=("both", 12))
        cmds.separator(style="none", height=4)
        cmds.text(label="ASSET BRIDGE     /     FBX", align="left", font="boldLabelFont")
        self.summary = cmds.text(label="选择静态模型或组", align="left")
        self.mode = cmds.radioButtonGrp(numberOfRadioButtons=2,
                     labelArray2=["Unity · Assets", "FBX 交换文件夹"],
                     columnWidth2=(170,190), select=1, changeCommand=self.change_mode)
        self.projects_ui = cmds.optionMenu(changeCommand=self.safe(self.pick_project))
        cmds.menuItem(label="本机 Unity 项目 · 或直接选择文件夹")
        for root in self.projects:
            cmds.menuItem(label=str(root))
        self.folder = cmds.textField(placeholderText="目标文件夹")
        self.choose = cmds.button(label="选择目标文件夹…",height=29,command=self.safe(self.browse))
        self.filename = cmds.textField(placeholderText="文件名 · 留空则使用模型名称")
        self.path = cmds.text(label="", align="left",wordWrap=True)
        self.go = cmds.button(label="发送到 Unity", height=36,
                              backgroundColor=(0.13,0.49,0.43), command=self.safe(self.transfer))
        self.auto = cmds.checkBox(label="保存后同步此 FBX · 仅本次打开有效",
                                  changeCommand=self.safe(self.toggle))
        cmds.separator(height=10,style="in")
        cmds.text(label="当前场景的绑定",align="left")
        self.items = cmds.textScrollList(numberOfRows=3, allowMultiSelection=False)
        cmds.button(label="解除列表中选定的绑定", command=self.safe(self.unlink))
        cmds.button(label="导入 FBX…   /   只添加到当前场景",height=30,
                    command=self.safe(self.bring_in))
        self.status = cmds.text(label="首次发送前请确认目录，发送后保存 Maya 场景。",
                                wordWrap=True, align="left", height=54)
        cmds.scriptJob(uiDeleted=[WINDOW, self.dispose],runOnce=True)
        cmds.scriptJob(event=["SelectionChanged", self.refresh],parent=WINDOW)
        scene = om.MSceneMessage
        for event, callback in ((scene.kBeforeNew,self.reset),(scene.kBeforeOpen,self.reset),
                                (scene.kAfterOpen,self.scene_ready),(scene.kAfterNew,self.scene_ready),
                                (scene.kAfterSave,self.saved)):
            self.callbacks.append(scene.addCallback(event,callback))
        self.refresh()
        cmds.showWindow(WINDOW)

    def safe(self, func):
        def invoke(*args):
            if self.busy or not self.alive:
                return
            self.busy = True
            try:
                func()
            except Exception as error:
                self.note(str(error),True)
            finally:
                self.busy = False
                self.refresh()
        return invoke

    def dispose(self,*args):
        self.alive = False
        self.reset()
        while self.callbacks:
            om.MMessage.removeCallback(self.callbacks.pop())

    def reset(self,*args):
        self.epoch += 1
        self.enabled.clear()
        self.uid = None

    def scene_ready(self,*args):
        if self.alive:
            cmds.textField(self.folder, edit=True, text="")
            cmds.textField(self.filename, edit=True, text="")
            cmds.optionMenu(self.projects_ui,edit=True,select=1)
            self.note("场景已切换，自动同步已关闭")
            self.refresh()

    def note(self,text,error=False):
        if self.alive:
            cmds.text(self.status,edit=True,label=text,annotation=text)
            if error:
                cmds.warning("Asset Bridge · " + text)

    def saved(self,*args):
        if not self.busy and self.enabled:
            epoch, expected = self.epoch, self.enabled.copy()
            utils.executeDeferred(lambda: self.flush(epoch,expected))

    def flush(self,epoch,expected):
        if not self.alive or self.busy or epoch != self.epoch:
            return
        def run():
            done, errors = 0, []
            for item in core.links():
                token = (item["id"],item["path"])
                if token in expected and token in self.enabled:
                    try:
                        core.sync(item["id"],after_save=True)
                        done += 1
                    except Exception as exc:
                        errors.append(str(exc))
            self.note(("同步暂停 · " + errors[0]) if errors else "保存后已同步 %d 项" % done, bool(errors))
        self.safe(run)()

    def target(self):
        return "unity" if cmds.radioButtonGrp(self.mode,query=True,select=True)==1 else "exchange"

    def change_mode(self,*args):
        cmds.textField(self.folder,edit=True,text="")
        cmds.optionMenu(self.projects_ui,edit=True,select=1)
        self.refresh()

    def pick_project(self):
        idx = cmds.optionMenu(self.projects_ui,query=True,select=True)-2
        value = str(self.projects[idx] / "Assets") if idx >= 0 else ""
        cmds.textField(self.folder,edit=True,text=value)

    def browse(self):
        start = cmds.textField(self.folder,query=True,text=True)
        options = dict(startingDirectory=start) if start and Path(start).is_dir() else {}
        paths = cmds.fileDialog2(fileMode=3,caption="选择目标文件夹",**options)
        if paths:
            _,folder = transfer.output_folder(paths[0],self.target())
            cmds.textField(self.folder,edit=True,text=str(folder))
            cmds.optionMenu(self.projects_ui,edit=True,select=1)

    def refresh(self,*args):
        if self.busy or not self.alive:
            return
        try:
            self.records = core.links()
            cmds.textScrollList(self.items,edit=True,removeAll=True)
            for row in self.records:
                cmds.textScrollList(self.items,edit=True,append=row["path"])
            roots = core.selected()
            item = core.match(roots,self.records)
            self.uid = item["id"] if item else None
            unity = self.target()=="unity"
            cmds.radioButtonGrp(self.mode,edit=True,manage=not bool(item))
            cmds.textField(self.folder,edit=True,manage=not bool(item))
            cmds.textField(self.filename,edit=True,manage=not bool(item))
            cmds.button(self.choose,edit=True,manage=not bool(item))
            cmds.optionMenu(self.projects_ui,edit=True,manage=unity and not item)
            cmds.checkBox(self.auto,edit=True,manage=bool(item))
            cmds.checkBox(self.auto,edit=True,value=bool(item and (item["id"], item["path"]) in self.enabled))
            if item:
                label = "同步更新 · 整组"
                summary = "已绑定 %d 个根物体" % len(item["roots"])
                cmds.textScrollList(self.items,edit=True,selectIndexedItem=self.records.index(item)+1)
            else:
                label = "发送到 Unity" if unity else "导出到 FBX 交换文件夹"
                summary = ("选中 %d 个根物体 · 包含子层级" % len(roots)) if roots else "请选择静态模型或组"
            cmds.text(self.summary,edit=True,label=summary)
            cmds.text(self.path,edit=True,label=item["path"] if item else "多选将导出为一个 FBX")
            cmds.button(self.go,edit=True,label=label,enable=bool(roots))
        except Exception as exc:
            self.uid = None
            cmds.button(self.go,edit=True,enable=False)
            cmds.checkBox(self.auto,edit=True,manage=False)
            cmds.text(self.summary,edit=True,label=str(exc))

    def current(self):
        item = core.match(core.selected(),core.links())
        if (item["id"] if item else None) != self.uid:
            raise ValueError("选区已变化，请确认目标后再试")
        return item

    def transfer(self):
        if self.current():
            record = core.sync(self.uid)
        else:
            if not cmds.textField(self.folder, query=True, text=True).strip():
                self.browse()
                if not cmds.textField(self.folder, query=True, text=True).strip():
                    self.note("已取消，未发送模型")
                    return
            record = core.send(cmds.textField(self.folder,query=True,text=True),
                               cmds.textField(self.filename,query=True,text=True),self.target())
            cmds.textField(self.filename,edit=True,text="")
        self.note("已写入 " + Path(record["path"]).name + "，请保存场景以保留绑定")

    def toggle(self):
        item = self.current()
        token = item["id"],item["path"]
        if cmds.checkBox(self.auto,query=True,value=True):
            self.enabled.add(token)
            self.note("已开启保存后同步。关闭面板或切换场景后失效。")
        else:
            self.enabled.discard(token)
            self.note("保存后同步已关闭")

    def unlink(self):
        indices = cmds.textScrollList(self.items,query=True,selectIndexedItem=True) or []
        if not indices:
            raise ValueError("请先在列表里选中一个绑定")
        item = self.records[indices[0]-1]
        if cmds.confirmDialog(title="解除绑定",message="仅解除绑定，保留原文件。\n"+item["path"],
                              button=["解除","取消"],defaultButton="取消",
                              cancelButton="取消",dismissString="取消") == "解除":
            self.enabled.discard((item["id"],item["path"]))
            core.unlink(item["id"])
            self.note("已解除绑定，FBX 保留")

    def bring_in(self):
        paths = cmds.fileDialog2(fileMode=1,caption="导入 FBX",fileFilter="FBX (*.fbx *.FBX)",
                                 startingDirectory=str(Path(__file__).resolve().parents[1]/"Demo"))
        if paths:
            self.note("已导入 " + import_fbx(paths[0]))


def show():
    global active
    if active:
        active.dispose()
    if cmds.window(WINDOW,exists=True):
        cmds.deleteUI(WINDOW,window=True)
    active = Panel()
    try:
        active.create()
    except Exception:
        active.dispose()
        if cmds.window(WINDOW,exists=True):
            cmds.deleteUI(WINDOW,window=True)
        raise
    return active
