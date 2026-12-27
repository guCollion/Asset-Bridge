bl_info = {
    "name": "Asset Bridge · Blender → Unreal Engine",
    "author": "Asset Bridge",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar > Asset Bridge",
    "description": "将静态模型发送到 Unreal Engine 项目并更新绑定的 FBX",
    "category": "Import-Export",
}

import os
from pathlib import Path
import unicodedata
import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from . import blender_bridge as bridge
from . import client
import json
from .client import destination, projects as recent_projects


def current(context):
    return bridge.for_object(context.scene.asset_bridge_ue, context.active_object)


def fail(self, context, exc):
    message = str(exc) or "操作失败，请检查目录与模型"
    bridge.note(context.scene, message, True)
    self.report({'ERROR'}, message)
    return {'CANCELLED'}


class ABUE_OT_folder(bpy.types.Operator):
    bl_idname = "asset_bridge_ue.folder"
    bl_label = "选择目标文件夹"
    bl_description = "选择已有的 Unreal Engine 项目根目录、Content 或其下的文件夹"
    directory: StringProperty(subtype='DIR_PATH')
    filter_folder: BoolProperty(default=True, options={'HIDDEN'})
    relative_path: BoolProperty(default=False, options={'HIDDEN'})

    def invoke(self, context, event):
        path = context.scene.asset_bridge_ue.directory
        if path and os.path.isdir(path):
            self.directory = os.path.join(path, "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            _, folder = destination(bpy.path.abspath(self.directory))
            context.scene.asset_bridge_ue.directory = str(folder)
            bridge.note(context.scene, "已选择目标文件夹")
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class ABUE_MT_projects(bpy.types.Menu):
    bl_idname = "ABUE_MT_projects"
    bl_label = "本机 Unreal Engine 项目"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_DEFAULT'
        projects = recent_projects()
        if not projects:
            layout.label(text="未发现项目，请手动选择文件夹")
        for project in projects:
            op = layout.operator("asset_bridge_ue.folder", text=str(project), icon='FILE_FOLDER')
            op.directory = str(project)


class ABUE_OT_send(bpy.types.Operator):
    bl_idname = "asset_bridge_ue.send"
    bl_label = "发送到 Unreal Engine"
    bl_description = "将选中的网格和空物体合为一个新 FBX 文件，并记录同步关系"

    def invoke(self, context, event):
        return self.submit(context, True)

    def draw(self, context):
        self.layout.label(text="将备份并替换 FBX 和同名贴图，引用的模型会更新。", icon='ERROR')
        path = str(self.proposal.path)
        for start in range(0, len(path), 42):
            self.layout.label(text=path[start:start+42])

    def execute(self, context):
        return self.submit(context, False)

    def submit(self, context, interactive):
        from ..engine_send import Existing
        try:
            proposal = getattr(self, 'proposal', None)
            if proposal:
                proposal.verify()
                if self.selection != {o.as_pointer() for o in context.selected_objects}:
                    raise ValueError("选区发生变化，请重试")
            def confirm(item):
                if not proposal or item.path != proposal.path:
                    raise ValueError("目标发生变化，请重试")
                proposal.verify()
                return True
            try:
                link = bridge.send(context, confirm if proposal else None)
            except Existing as item:
                if not interactive:
                    raise
                self.proposal = item
                self.selection = {o.as_pointer() for o in context.selected_objects}
                return context.window_manager.invoke_props_dialog(
                    self, width=510, title="覆盖已有模型？", confirm_text="备份并覆盖")
            message = "已发送 " + Path(link.path).name
            bridge.note(context.scene, message)
            self.report({'INFO'}, message)
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class ABUE_OT_sync(bpy.types.Operator):
    bl_idname = "asset_bridge_ue.sync"
    bl_label = "同步更新"
    bl_description = "用首次绑定的所有物体更新原 FBX，只重新导入原 UE 网格"

    def execute(self, context):
        try:
            link = current(context)
            if not link:
                raise ValueError("请选择已绑定物体")
            bridge.sync(context, link)
            message = "已提交更新 " + Path(link.path).name
            bridge.note(context.scene, message)
            self.report({'INFO'}, message)
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class ABUE_OT_auto(bpy.types.Operator):
    bl_idname = "asset_bridge_ue.auto"
    bl_label = "保存时同步"
    bl_description = "仅本次打开期间有效，在物体模式下保存当前场景时同步这个 FBX"

    def execute(self, context):
        link = current(context)
        if not link:
            return {'CANCELLED'}
        k = bridge.key(link)
        if k in bridge.authorized:
            bridge.authorized.remove(k)
            bridge.note(context.scene, "已关闭保存时同步")
        else:
            bridge.authorized.add(k)
            bridge.note(context.scene, "已开启 · 请在物体模式下保存")
        return {'FINISHED'}


class ABUE_OT_unlink(bpy.types.Operator):
    bl_idname = "asset_bridge_ue.unlink"
    bl_label = "解除绑定"
    bl_description = "只从当前场景移除此绑定，保留 Unreal Engine 文件与 Blender 物体"
    uid: StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="解除此 FBX 的全部物体绑定？",
            message="保留 Unreal Engine 文件和 Blender 物体", confirm_text="解除绑定")

    def execute(self, context):
        links = context.scene.asset_bridge_ue.links
        for i, link in enumerate(links):
            if link.uid == self.uid:
                bridge.authorized.discard(bridge.key(link))
                links.remove(i)
                bridge.note(context.scene, "已解除绑定 · 文件仍保留")
                return {'FINISHED'}
        return {'CANCELLED'}


def lines(layout, context, text, icon='NONE'):
    scale = context.preferences.system.ui_scale
    width = max(12, int((context.region.width / scale - 66) / 7.5))
    block = layout.column(align=True)
    line = ""
    used = 0
    for char in text:
        w = 2 if unicodedata.east_asian_width(char) in 'FWA' else 1
        if line and used + w > width:
            block.label(text=line, icon=icon, translate=False)
            icon = 'BLANK1'
            line = ""
            used = 0
        line += char
        used += w
    block.label(text=line, icon=icon, translate=False)


class ABUE_PT_main(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "Blender  →  Unreal Engine"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.asset_bridge_ue
        link = current(context)
        if link:
            box = layout.box()
            box.label(text=f"已绑定  ·  {len(link.members)} 个物体", icon='LINKED')
            lines(box, context, link.package, 'FILE_3D')
            lines(box, context, client.status(json.loads(link.record)), 'INFO')
            row = layout.row()
            row.scale_y = 1.55
            row.operator("asset_bridge_ue.sync", icon='FILE_REFRESH')
            enabled = bridge.key(link) in bridge.authorized
            layout.operator("asset_bridge_ue.auto", text="保存时同步 · 本次打开有效",
                            icon='CHECKBOX_HLT' if enabled else 'CHECKBOX_DEHLT',
                            depress=enabled)
            if len(link.members) > 1:
                layout.label(text="同步整组，与当前选区无关", icon='INFO')
            layout.operator("asset_bridge_ue.unlink", icon='UNLINKED').uid = link.uid
        else:
            box = layout.box()
            box.menu("ABUE_MT_projects", text="本机 Unreal Engine 项目", icon='DESKTOP')
            if settings.directory:
                lines(box, context, settings.directory, 'FILE_FOLDER')
            box.operator("asset_bridge_ue.folder", icon='FILEBROWSER')
            layout.separator()
            layout.prop(settings, "filename", text="文件名")
            objects = context.selected_objects
            if objects:
                obj = context.active_object
                name = settings.filename.strip() or (obj if obj in objects else objects[0]).name
                if not name.lower().endswith(".fbx"):
                    name += ".fbx"
                lines(layout, context, f"{len(objects)} 个物体 → {name}", 'FILE_3D')
            else:
                layout.label(text="请选择静态网格", icon='INFO')
            if not settings.directory:
                layout.label(text="选择目标文件夹后即可发送", icon='INFO')
            else:
                row = layout.row()
                row.enabled = bool(objects)
                row.scale_y = 1.55
                row.operator("asset_bridge_ue.send", icon='EXPORT')
        last = bridge.status.get(context.scene.as_pointer())
        if last:
            clock, message, error = last
            box = layout.box()
            box.alert = error
            lines(box, context, clock + "  " + message, 'ERROR' if error else 'CHECKMARK')
        if settings.links:
            layout.label(text="保存 .blend 可保留绑定", icon='FILE_TICK')


class ABUE_PT_bindings(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "场景中的 UE 绑定"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        links = context.scene.asset_bridge_ue.links
        if not links:
            layout.label(text="尚未发送模型")
        for link in links:
            box = layout.box()
            row = box.row()
            auto = bridge.key(link) in bridge.authorized
            row.label(text=Path(link.path).name, icon='FILE_REFRESH' if auto else 'FILE_3D')
            row.operator("asset_bridge_ue.unlink", text="", icon='UNLINKED').uid = link.uid
            lines(box, context, str(Path(link.path).parent))
            lines(box, context, " · ".join(m.obj.name if m.obj else "[缺失]" for m in link.members))


classes = (bridge.ABUE_Member, bridge.ABUE_Link, bridge.ABUE_Settings,
           ABUE_OT_folder, ABUE_MT_projects, ABUE_OT_send, ABUE_OT_sync, ABUE_OT_auto,
           ABUE_OT_unlink, ABUE_PT_main, ABUE_PT_bindings)


def refresh_ui():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type=='VIEW_3D':
                for region in area.regions:
                    if region.type=='UI' and region.width>1:
                        region.tag_redraw()
    return 2.5


def register():
    bpy.app.timers.register(refresh_ui,first_interval=1.0,persistent=True)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.asset_bridge_ue = PointerProperty(type=bridge.ABUE_Settings)
    bpy.app.handlers.load_post.append(bridge.on_load)
    bpy.app.handlers.save_pre.append(bridge.before_save)


def unregister():
    if bpy.app.timers.is_registered(refresh_ui):
        bpy.app.timers.unregister(refresh_ui)
    bpy.app.handlers.save_pre.remove(bridge.before_save)
    bpy.app.handlers.load_post.remove(bridge.on_load)
    bridge.on_load(None)
    del bpy.types.Scene.asset_bridge_ue
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
