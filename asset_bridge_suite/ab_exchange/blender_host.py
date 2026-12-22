"""One-click Blender sender and main-thread FBX receiver."""
from pathlib import Path
import unicodedata
import bpy
from bpy.app.handlers import persistent
from .transport import Bridge, LABELS, FORMATS

bridge = None
auto = True
peers = {}
last = ""
failure = False
busy = False


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()


def note(message, error=False):
    global last, failure
    if (last, failure) != (str(message),error):
        last, failure = str(message), error
        print("[FBX Exchange]",last)
        redraw()


def export_selected(path):
    path = Path(path)
    if path.suffix.lower() != ".fbx" or path.exists():
        raise ValueError("需要一个新的 FBX 路径")
    context = bpy.context
    objects = list(context.selected_objects)
    if context.mode != 'OBJECT' or not any(o.type=='MESH' for o in objects):
        raise ValueError("请在物体模式中选择网格")
    images = {}
    for obj in objects:
        if obj.type not in {'MESH','EMPTY'} or obj.instance_type != 'NONE' or obj.find_armature():
            raise ValueError("请只选静态网格或普通空物体，排除实例和骨骼")
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type != 'TEX_IMAGE' or not node.image or not any(s.is_linked for s in node.outputs):
                    continue
                image = node.image
                if image.source != 'FILE':
                    continue
                name = bpy.path.basename(image.filepath) or bpy.path.clean_name(image.name)
                if (Path(name).name != name or name.startswith(".") or ":" in name
                        or Path(name).suffix.lower() not in FORMATS):
                    raise ValueError("贴图文件名或格式无效："+name)
                source = Path(bpy.path.abspath(image.filepath,library=image.library))
                if not image.packed_file and not source.is_file():
                    raise ValueError("找不到贴图："+name)
                key = name.casefold()
                if key in images and images[key][1]!=image:
                    old = images[key]
                    if old[2]!=source or old[1].packed_file or image.packed_file:
                        raise ValueError("不同贴图重名："+name)
                images[key]=(name,image,source)
    context.view_layer.update()
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),check_existing=False,use_selection=True,
        object_types={'MESH','EMPTY'},use_mesh_modifiers=True,
        apply_unit_scale=True,apply_scale_options='FBX_SCALE_UNITS',
        axis_forward='-Z',axis_up='Y',bake_anim=False,add_leaf_bones=False,
        path_mode='COPY',embed_textures=False)
    if 'FINISHED' not in result:
        raise RuntimeError("Blender FBX 导出失败")
    for name,image,src in images.values():
        if image.packed_file:
            folder=path.with_suffix(".fbm")
            folder.mkdir(exist_ok=True)
            (folder/name).write_bytes(image.packed_file.data)


def import_fbx(path):
    path=Path(path)
    if path.suffix.lower()!=".fbx" or not path.is_file():
        raise ValueError("只能导入 FBX")
    ctx=bpy.context
    before={obj.as_pointer() for obj in bpy.data.objects}
    if "fbx_import" in dir(bpy.ops.wm):
        result=bpy.ops.wm.fbx_import(filepath=str(path),use_anim=False,
                                    use_custom_props=False,mtl_name_collision_mode='MAKE_UNIQUE')
    else:
        result=bpy.ops.import_scene.fbx(filepath=str(path),use_anim=False,use_custom_props=False)
    added=[obj for obj in bpy.data.objects if obj.as_pointer() not in before]
    meshes=[obj for obj in added if obj.type=='MESH']
    if 'FINISHED' not in result or not meshes:
        raise RuntimeError("未发现新增网格，请检查 FBX")
    for obj in list(ctx.selected_objects):
        if obj not in added:
            obj.select_set(False)
    for obj in added:
        if ctx.view_layer.objects.get(obj.name)==obj:
            obj.select_set(True)
    ctx.view_layer.objects.active=meshes[0]
    return "新增 %d 个网格 · %s" % (len(meshes),meshes[0].name)


def receive(path):
    # Import from a 3D viewport, not from a file browser or an edit session.
    result = bpy.ops.abx.receive('EXEC_DEFAULT', filepath=str(path))
    if 'FINISHED' not in result:
        raise RuntimeError("导入未完成")
    return "已选中新物体，原位可能重叠"


def poll():
    global peers,busy
    if bridge is None:
        return None
    if busy:
        return 0.8
    busy=True
    try:
        observed=bridge.peers()
        if observed!=peers:
            peers=observed
            redraw()
        wm=bpy.context.window_manager
        ready=auto and not wm.is_interface_locked and bpy.context.mode=='OBJECT'
        window=next((w for w in wm.windows if w.screen and not w.screen.is_animation_playing
                     and any(a.type=='VIEW_3D' for a in w.screen.areas)),None)
        if ready and window and not any(a.type=='FILE_BROWSER' for w in wm.windows for a in w.screen.areas):
            area=next(a for a in window.screen.areas if a.type=='VIEW_3D')
            region=next(r for r in area.regions if r.type=='WINDOW')
            modals=getattr(window,'modal_operators',())
            editing=any(op.bl_idname.startswith(('TRANSFORM_OT','MESH_OT','OBJECT_OT','WM_OT_append','WM_OT_link'))
                        for op in modals)
            with bpy.context.temp_override(window=window,area=area,region=region):
                message=bridge.tick(None if editing else receive)
        else:
            message=bridge.tick(None)
        if message:
            note(message)
    except Exception as exc:
        note(exc,True)
    finally:
        busy=False
    return 0.85


def connect():
    global bridge,auto,peers
    if bridge is None:
        bridge=Bridge("blender")
        from ..unity_blender import bridge as unity
        bridge.enable_unity(unity.receive_unity)
        peers=bridge.peers()
        auto=True
        if not bpy.app.timers.is_registered(poll):
            bpy.app.timers.register(poll,first_interval=0.45,persistent=True)
        note("已连接本机 · 等待发送或接收")


def disconnect():
    global bridge,peers
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
    if bridge:
        bridge.close()
    bridge=None
    peers={}


@persistent
def changed_scene(*args):
    global auto
    if bridge:
        auto=False
        note("已切换场景，请按需开启接收")


class ABX_OT_receive(bpy.types.Operator):
    bl_idname="abx.receive"
    bl_label="添加收到的 FBX"
    bl_options={'INTERNAL','UNDO'}
    filepath:bpy.props.StringProperty()

    def execute(self,context):
        import_fbx(self.filepath)
        return {'FINISHED'}


class ABX_OT_connect(bpy.types.Operator):
    bl_idname="abx.connect"
    bl_label="连接或断开 FBX 互传"
    bl_description="同时接收本机 Unity、3ds Max 和 Maya 发送的静态 FBX；Unity 资产将绑定到源文件"
    def execute(self,context):
        try:
            if bridge:
                disconnect()
            else:
                connect()
            redraw()
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


class ABX_OT_auto(bpy.types.Operator):
    bl_idname="abx.auto"
    bl_label="自动接收"
    def execute(self,context):
        global auto
        auto=not auto
        note("接收已开启" if auto else "暂停接收，仍可发送")
        return {'FINISHED'}


class ABX_OT_send(bpy.types.Operator):
    bl_idname="abx.send"
    bl_label="发送所选模型"
    bl_description="导出选中的静态模型，添加到目标软件中，不覆盖已有物体"
    target:bpy.props.StringProperty()

    def execute(self,context):
        global busy
        if not bridge or busy:
            return {'CANCELLED'}
        busy=True
        try:
            obj=next((o for o in context.selected_objects if o.type=='MESH'),None)
            if not obj:
                raise ValueError("请选择静态网格")
            bridge.send(self.target,obj.name,export_selected)
            note("已发往 "+LABELS[self.target]+" · "+obj.name)
            return {'FINISHED'}
        except Exception as exc:
            note(exc,True)
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        finally:
            busy=False


def wrapped(col,text,context):
    width=max(15,int((context.region.width/context.preferences.system.ui_scale-55)/7.8))
    line=""
    used=0
    for char in text:
        units=2 if unicodedata.east_asian_width(char) in 'FWA' else 1
        if used+units>width:
            col.label(text=line,translate=False)
            line=""
            used=0
        line+=char
        used+=units
    if line:
        col.label(text=line,translate=False)


class ABX_PT_main(bpy.types.Panel):
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Asset Bridge'
    bl_label='FBX 互传'
    bl_order=0
    def draw(self,context):
        layout=self.layout
        if not bridge:
            layout.operator('abx.connect',text='连接本机互传',icon='LINKED')
            layout.label(text="连接后会自动接收新物体")
            return
        layout.label(text="已选 %d 个物体" % len(context.selected_objects)
                     if context.mode=='OBJECT' else "请切回物体模式",icon='MESH_CUBE')
        for key in ("max","maya"):
            row=layout.row()
            row.scale_y=1.4
            n=peers.get(key,0)
            suffix="" if n==1 else (" · 多个窗口" if n else " · 未连接")
            row.enabled=n==1 and context.mode=='OBJECT' and bool(context.selected_objects)
            row.operator("abx.send",text="发送到 "+LABELS[key]+suffix,icon='EXPORT').target=key
        layout.operator('abx.auto',text='自动接收 · 添加新物体',
                        icon='CHECKBOX_HLT' if auto else 'CHECKBOX_DEHLT',depress=auto)
        box=layout.box().column(align=True)
        box.alert=failure
        wrapped(box,last,context)
        layout.operator('abx.connect',text='断开互传',icon='UNLINKED')


classes=(ABX_OT_receive,ABX_OT_connect,ABX_OT_auto,ABX_OT_send,ABX_PT_main)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(changed_scene)


def unregister():
    disconnect()
    bpy.app.handlers.load_post.remove(changed_scene)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
