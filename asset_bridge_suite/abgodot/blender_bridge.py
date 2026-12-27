"""Blender integration. Each scene stores explicit object pointers per FBX."""
from pathlib import Path
import time
import json

import bpy
from bpy.app.handlers import persistent
from bpy.props import CollectionProperty, PointerProperty, StringProperty

from . import client
from ..abue.transfer import check_texture_name

# Never authorize unattended exports just by opening a .blend.
authorized = set()
status = {}
busy = False


class ABGD_Member(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    original: StringProperty()
    parent_name: StringProperty()


class ABGD_Link(bpy.types.PropertyGroup):
    uid: StringProperty()
    path: StringProperty()
    record: StringProperty()
    package: StringProperty()
    members: CollectionProperty(type=ABGD_Member)


class ABGD_Settings(bpy.types.PropertyGroup):
    directory: StringProperty(name="目标目录")
    filename: StringProperty(name="文件名", description="留空使用活动物体名，可不填 .fbx")
    links: CollectionProperty(type=ABGD_Link)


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


def exporter(context, objects):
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

    return export


def parent_name(obj):
    return obj.parent.name if obj.parent else ""


def send(context, confirm=None):
    settings = context.scene.asset_bridge_godot
    _, folder = client.destination(settings.directory)
    objects = list(context.selected_objects)
    check_members(context, objects)
    if any(for_object(settings, obj) for obj in objects):
        raise ValueError("选区包含已绑定物体，请先同步或解除绑定")
    active = context.active_object
    source = active if active in objects else objects[0]
    bindings = [(json.loads(l.record)["project"], l.path) for l in settings.links
                if any(m.obj and context.scene.objects.get(m.obj.name) == m.obj for m in l.members)]
    record = client.send(folder, settings.filename.strip() or source.name,
                         exporter(context,objects), bindings, confirm)
    for i in reversed(range(len(settings.links))):
        if Path(settings.links[i].path) == Path(record["path"]):
            authorized.discard(key(settings.links[i]))
            settings.links.remove(i)
    link = settings.links.add()
    link.uid = record["id"]
    link.path = record["path"]
    link.package = record["package"]
    link.record = json.dumps(record, ensure_ascii=False)
    for obj in objects:
        member = link.members.add()
        member.obj = obj
        member.original = obj.name
        member.parent_name = parent_name(obj)
    settings.filename = ""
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
    record = json.loads(link.record)
    if (link.uid,link.path)!=(record["id"],record["path"]):
        raise ValueError("模型绑定不一致")
    current = client.sync(record, exporter(context,objects))
    link.record = json.dumps(current, ensure_ascii=False)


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
        for link in scene.asset_bridge_godot.links:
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
            note(scene, f"保存时已写入 {count} 项")
    finally:
        busy = False
