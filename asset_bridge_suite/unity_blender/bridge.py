"""Blender integration. Each scene stores explicit object pointers per FBX."""
from pathlib import Path
import time
import json
import uuid

import bpy
from bpy.app.handlers import persistent
from bpy.props import CollectionProperty, PointerProperty, StringProperty

from . import transfer
from .transfer import asset_name, destination, publish, check_texture_name
from ..unity_edit import check_scene_name

# Never authorize unattended exports just by opening a .blend.
authorized = set()
status = {}
busy = False


class AB_Member(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    original: StringProperty()
    parent_name: StringProperty()


class AB_Link(bpy.types.PropertyGroup):
    uid: StringProperty()
    path: StringProperty()
    checksum: StringProperty()
    guid: StringProperty()
    textures: StringProperty(default="{}")
    members: CollectionProperty(type=AB_Member)


class AB_Settings(bpy.types.PropertyGroup):
    directory: StringProperty(name="目标目录")
    filename: StringProperty(name="文件名", description="留空使用活动物体名，可不填 .fbx")
    links: CollectionProperty(type=AB_Link)


def key(link):
    return (link.uid, link.path)


def for_object(settings, obj):
    if obj:
        for link in settings.links:
            if any(m.obj == obj for m in link.members):
                return link
    return None


def note(scene, message, error=False):
    status[scene.as_pointer()] = (time.strftime("%H:%M:%S"), message, error)
    print("[Asset Bridge]", message)


def check_members(context, objects):
    if not objects or not any(obj and obj.type == 'MESH' for obj in objects):
        raise ValueError("请至少选择一个网格物体")
    for obj in objects:
        if not obj or context.view_layer.objects.get(obj.name) != obj:
            raise ValueError("绑定物体已缺失或不在当前视图层，已停止同步")
        if obj.type not in {'MESH', 'EMPTY'} or obj.instance_type != 'NONE':
            raise ValueError("仅支持静态网格和普通空物体，请排除实例、摄像机等")
        if obj.type == 'MESH' and obj.find_armature():
            raise ValueError("本版仅支持静态网格，不支持骨骼绑定")


def images_for_export(objects):
    names = {}
    for obj in objects:
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or not mat.node_tree:
                continue
            for node in mat.node_tree.nodes:
                if node.type != 'TEX_IMAGE' or not node.image:
                    continue
                if not any(output.is_linked for output in node.outputs):
                    continue
                image = node.image
                if image.source != 'FILE':
                    continue
                name = bpy.path.basename(image.filepath) or bpy.path.clean_name(image.name)
                check_texture_name(name)
                src = Path(bpy.path.abspath(image.filepath, library=image.library))
                if not image.packed_file and not src.is_file():
                    raise ValueError("找不到贴图，请重新关联或打包：" + name)
                prior = names.get(name.lower())
                if prior and prior != image and (prior.filepath != image.filepath
                                                 or prior.packed_file or image.packed_file):
                    raise ValueError("不同贴图文件同名，请先改名：" + name)
                names[name.lower()] = image
    return names.values()


def write_fbx(context, objects, path, previous="", textures="{}", guid="", replacement=None):
    check_members(context, objects)
    if context.mode not in {'OBJECT', 'EDIT_MESH'}:
        raise ValueError("请切换到物体模式后重试")
    context.view_layer.update()
    images = images_for_export(objects)

    def export(staged):
        # The FBX exporter reads context.selected_objects. No select-all/deselect.
        with context.temp_override(selected_objects=list(objects)):
            result = bpy.ops.export_scene.fbx(
                filepath=str(staged), check_existing=False, use_selection=True,
                object_types={'MESH', 'EMPTY'}, use_mesh_modifiers=True,
                apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
                axis_forward='-Z', axis_up='Y', add_leaf_bones=False,
                bake_anim=False, path_mode='COPY', embed_textures=False)
        if 'FINISHED' not in result:
            raise ValueError("Blender FBX 导出失败，原文件未更新")

        # Blender's COPY uses on-disk files. Prefer the actual packed bytes.
        for image in images:
            if image.packed_file:
                name = bpy.path.basename(image.filepath) or bpy.path.clean_name(image.name)
                folder = staged.with_suffix(".fbm")
                folder.mkdir(exist_ok=True)
                (folder / name).write_bytes(image.packed_file.data)

    if replacement:
        fingerprint, manifest = replacement.write(transfer, path, export)
    else:
        fingerprint, manifest = publish(path, previous, export, json.loads(textures), guid=guid)
    return fingerprint, json.dumps(manifest, ensure_ascii=False)


def parent_name(obj):
    return obj.parent.name if obj.parent else ""


def live(scene, link):
    return any(m.obj and scene.objects.get(m.obj.name) == m.obj for m in link.members)


def check_name(scene, path, root, guid=''):
    check_scene_name(path, root, ((l.path, l.guid) for l in scene.asset_bridge.links
                                  if live(scene, l)), guid)


def new_link(scene, path):
    links = scene.asset_bridge.links
    for i in reversed(range(len(links))):
        if Path(links[i].path) == path and not live(scene, links[i]):
            authorized.discard(key(links[i]))
            links.remove(i)
    return links.add()


def send_target(context):
    settings = context.scene.asset_bridge
    root, folder = destination(settings.directory)
    objects = list(context.selected_objects)
    check_members(context, objects)
    if any(for_object(settings, obj) for obj in objects):
        raise ValueError("选区包含已绑定物体，请先同步或解除绑定")
    active = context.active_object
    source = active if active in objects else objects[0]
    path = folder / asset_name(settings.filename.strip() or source.name)
    check_name(context.scene, path, root)
    return path, objects


def send(context, replacement=None):
    settings = context.scene.asset_bridge
    path, objects = send_target(context)
    checksum, textures = write_fbx(context, objects, path, replacement=replacement)
    link = new_link(context.scene, path)
    link.uid = uuid.uuid4().hex
    link.path = str(path)
    link.checksum = checksum
    link.textures = textures
    for obj in objects:
        member = link.members.add()
        member.obj = obj
        member.original = obj.name
        member.parent_name = parent_name(obj)
    settings.filename = ""
    return link


_incoming = None

def receive_unity(req):
    global _incoming
    _incoming=req
    try:
        result=bpy.ops.asset_bridge.receive_unity('EXEC_DEFAULT')
        if 'FINISHED' not in result:
            raise ValueError("没有建立绑定，请检查 Blender 面板")
        return "已绑定 "+req.path.name
    except Exception as exc:
        note(bpy.context.scene, str(exc), True)
        raise
    finally:
        _incoming=None

class AB_OT_receive_unity(bpy.types.Operator):
    bl_idname="asset_bridge.receive_unity"
    bl_label="从 Unity 接收并绑定"
    bl_options={'INTERNAL','UNDO'}

    def execute(self,context):
        if _incoming is None:
            return {'CANCELLED'}
        try:
            bind_unity(context, _incoming)
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

def bind_unity(context, req):
    from ..ab_exchange import blender_host
    settings=context.scene.asset_bridge
    check_name(context.scene, req.path, req.root, req.guid)
    if context.mode!='OBJECT':
        raise ValueError("请切回物体模式后重试")
    for name in req.models:
        if bpy.data.objects.get(name):
            raise ValueError("场景中已有同名物体，请先改名或在空场景接收："+name)
    # Blender retains unused meshes and materials after an object is removed.
    # Free names only for local orphan data, never for a material in real use.
    leftovers = []
    for name in req.materials:
        mat = bpy.data.materials.get(name)
        if mat is None:
            continue
        users = bpy.data.user_map(subset={mat}).get(mat, set())
        if (mat.library or mat.use_fake_user or mat.users > len(users)
                or any(not isinstance(u, bpy.types.Mesh) or u.users or u.library for u in users)):
            raise ValueError("已有同名材质，请在空场景接收，避免 Unity 材质引用变化："+name)
        leftovers.append((mat, name))
    source=req.checkout()
    before={ob.as_pointer() for ob in bpy.data.objects}
    try:
        for mat, name in leftovers:
            mat.name = "AB_unused_" + uuid.uuid4().hex
        blender_host.import_fbx(source)
    finally:
        for mat, name in leftovers:
            mat.name = name  # Blender numbers the orphan if the new model took its name.
    objects=[ob for ob in bpy.data.objects if ob.as_pointer() not in before]
    check_members(context,objects)
    if ({ob.name:parent_name(ob) for ob in objects}!=req.parents or
            {ob.name for ob in objects if ob.type=='MESH'}!=req.meshes):
        raise ValueError("导入后层级或名称发生变化，保留新增物体，未绑定原文件")
    req.validate()
    link=new_link(context.scene, req.path)
    link.uid=uuid.uuid4().hex
    link.path=str(req.path)
    link.guid=req.guid
    link.checksum=req.checksum
    link.textures=json.dumps(req.textures,ensure_ascii=False)
    for ob in objects:
        member=link.members.add()
        member.obj=ob
        member.original=ob.name
        member.parent_name=parent_name(ob)
    context.window_manager.asset_bridge_target='UNITY'
    note(context.scene, "已绑定 "+req.asset+"，修改后点「同步更新」")
    return link

def sync(context, link):
    objects = []
    for member in link.members:
        obj = member.obj
        if not obj:
            raise ValueError("绑定物体已被移除，已停止同步")
        if obj.name != member.original or parent_name(obj) != member.parent_name:
            raise ValueError("名称或父级已改变，请恢复原结构或换名重新发送")
        objects.append(obj)
    link.checksum, link.textures = write_fbx(
        context, objects, Path(link.path), link.checksum, link.textures, link.guid)


@persistent
def on_load(_):
    authorized.clear()
    status.clear()


@persistent
def before_save(_):
    global busy
    if busy or not authorized:
        return
    context = bpy.context
    scene = context.scene
    if not scene:
        return
    busy = True
    try:
        count = 0
        problems = []
        for link in scene.asset_bridge.links:
            if key(link) not in authorized:
                continue
            try:
                if context.mode != 'OBJECT':
                    raise ValueError("自动同步需在物体模式保存")
                sync(context, link)
                count += 1
            except Exception as exc:
                problems.append(f"{Path(link.path).name} · {exc}")
        if problems:
            note(scene, f"跳过 {len(problems)} 项 · " + problems[0], True)
        elif count:
            note(scene, f"保存时已同步 {count} 项")
    finally:
        busy = False
