bl_info = {
    "name": "Asset Bridge · Blender → Unity",
    "author": "Asset Bridge",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar > Asset Bridge",
    "description": "将静态模型发送到 Unity 项目并更新绑定的 FBX",
    "category": "Import-Export",
}

import os
from pathlib import Path
import unicodedata
import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from . import bridge
from .transfer import destination, recent_projects


def current(context):
    return bridge.for_object(context.scene.asset_bridge, context.active_object)


def fail(self, context, exc):
    message = str(exc) or "操作失败，请检查目录与模型"
    bridge.note(context.scene, message, True)
    self.report({'ERROR'}, message)
    return {'CANCELLED'}


class AB_OT_folder(bpy.types.Operator):
    bl_idname = "asset_bridge.folder"
    bl_label = "选择目标文件夹"
    bl_description = "选择已有的 Unity 项目根目录、Assets 或其下的文件夹"
    directory: StringProperty(subtype='DIR_PATH')
    filter_folder: BoolProperty(default=True, options={'HIDDEN'})
    relative_path: BoolProperty(default=False, options={'HIDDEN'})

    def invoke(self, context, event):
        path = context.scene.asset_bridge.directory
        if path and os.path.isdir(path):
            self.directory = os.path.join(path, "")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            _, folder = destination(bpy.path.abspath(self.directory))
            context.scene.asset_bridge.directory = str(folder)
            bridge.note(context.scene, "已选择目标文件夹")
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class AB_MT_projects(bpy.types.Menu):
    bl_idname = "AB_MT_projects"
    bl_label = "本机 Unity 项目"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_DEFAULT'
        from ..unity_status import projects as open_projects
        live = [Path(p) for p in open_projects()]
        projects = list(dict.fromkeys(live + recent_projects()))
        if not projects:
            layout.label(text="未发现项目，请手动选择文件夹")
        for project in projects:
            op = layout.operator("asset_bridge.folder", text=("在线 · " if project in live else "") + str(project), icon='FILE_FOLDER')
            op.directory = str(project)


class AB_OT_send(bpy.types.Operator):
    bl_idname = "asset_bridge.send"
    bl_label = "发送到 Unity"
    bl_description = "将选中的网格和空物体合为一个新 FBX 文件，并记录同步关系"

    def invoke(self, context, event):
        from ..unity_edit import Replacement
        try:
            path, objects = bridge.send_target(context)
            if path.exists():
                self.proposal = Replacement(path)
                self.selection = {o.as_pointer() for o in objects}
                return context.window_manager.invoke_props_dialog(
                    self, width=510, title="覆盖已有 Unity 模型？", confirm_text="备份并覆盖")
        except Exception as exc:
            return fail(self, context, exc)
        return self.execute(context)

    def draw(self, context):
        self.layout.label(text="目标已有同名文件", icon='ERROR')
        path = str(self.proposal.path)
        for start in range(0, len(path), 42):
            self.layout.label(text=path[start:start+42])
        self.layout.label(text="将替换整个 FBX 和同名贴图，保留 .meta。")
        self.layout.label(text="模型结构变化可能影响 Unity 引用。取消可换名发送。")

    def execute(self, context):
        try:
            proposal = getattr(self, "proposal", None)
            if proposal and self.selection != {o.as_pointer() for o in context.selected_objects}:
                raise ValueError("选区已改变，请重新发送")
            link = bridge.send(context, proposal)
            message = "已发送 " + Path(link.path).name
            bridge.note(context.scene, message)
            self.report({'INFO'}, message)
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class AB_OT_sync(bpy.types.Operator):
    bl_idname = "asset_bridge.sync"
    bl_label = "同步更新"
    bl_description = "用首次绑定的所有物体更新原 FBX，不更改 Unity 的 .meta"

    def execute(self, context):
        try:
            link = current(context)
            if not link:
                raise ValueError("请选择已绑定物体")
            bridge.sync(context, link)
            message = "已更新 " + Path(link.path).name
            bridge.note(context.scene, message)
            self.report({'INFO'}, message)
            return {'FINISHED'}
        except Exception as exc:
            return fail(self, context, exc)


class AB_OT_auto(bpy.types.Operator):
    bl_idname = "asset_bridge.auto"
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


class AB_OT_unlink(bpy.types.Operator):
    bl_idname = "asset_bridge.unlink"
    bl_label = "解除绑定"
    bl_description = "只从当前场景移除此绑定，保留 Unity 文件与 Blender 物体"
    uid: StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="解除此 FBX 的全部物体绑定？",
            message="保留 Unity 文件和 Blender 物体", confirm_text="解除绑定")

    def execute(self, context):
        links = context.scene.asset_bridge.links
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


class AB_PT_main(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "Blender  →  Unity"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.asset_bridge
        link = current(context)
        if link:
            box = layout.box()
            box.label(text=f"已绑定  ·  {len(link.members)} 个物体", icon='LINKED')
            if link.guid:
                box.label(text="来自 Unity · 回写原 FBX", icon='IMPORT')
            lines(box, context, link.path, 'FILE_3D')
            row = layout.row()
            row.scale_y = 1.55
            row.operator("asset_bridge.sync", icon='FILE_REFRESH')
            enabled = bridge.key(link) in bridge.authorized
            layout.operator("asset_bridge.auto", text="保存时同步 · 本次打开有效",
                            icon='CHECKBOX_HLT' if enabled else 'CHECKBOX_DEHLT',
                            depress=enabled)
            if len(link.members) > 1:
                layout.label(text="同步整组，与当前选区无关", icon='INFO')
            layout.operator("asset_bridge.unlink", icon='UNLINKED').uid = link.uid
        else:
            box = layout.box()
            box.menu("AB_MT_projects", text="本机 Unity 项目", icon='DESKTOP')
            if settings.directory:
                lines(box, context, settings.directory, 'FILE_FOLDER')
            box.operator("asset_bridge.folder", icon='FILEBROWSER')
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
                row.operator("asset_bridge.send", icon='EXPORT')
        last = bridge.status.get(context.scene.as_pointer())
        if last:
            clock, message, error = last
            box = layout.box()
            box.alert = error
            lines(box, context, clock + "  " + message, 'ERROR' if error else 'CHECKMARK')
        if settings.links:
            layout.label(text="保存 .blend 可保留绑定", icon='FILE_TICK')


class AB_PT_bindings(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "当前场景的绑定"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        links = context.scene.asset_bridge.links
        if not links:
            layout.label(text="尚未发送模型")
        for link in links:
            box = layout.box()
            row = box.row()
            auto = bridge.key(link) in bridge.authorized
            row.label(text=Path(link.path).name, icon='FILE_REFRESH' if auto else 'FILE_3D')
            row.operator("asset_bridge.unlink", text="", icon='UNLINKED').uid = link.uid
            lines(box, context, str(Path(link.path).parent))
            lines(box, context, " · ".join(m.obj.name if m.obj else "[缺失]" for m in link.members))


classes = (bridge.AB_Member, bridge.AB_Link, bridge.AB_Settings,
           AB_OT_folder, AB_MT_projects, AB_OT_send, AB_OT_sync, AB_OT_auto,
           AB_OT_unlink, bridge.AB_OT_receive_unity, AB_PT_main, AB_PT_bindings)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.asset_bridge = PointerProperty(type=bridge.AB_Settings)
    bpy.app.handlers.load_post.append(bridge.on_load)
    bpy.app.handlers.save_pre.append(bridge.before_save)


def unregister():
    bpy.app.handlers.save_pre.remove(bridge.before_save)
    bpy.app.handlers.load_post.remove(bridge.on_load)
    bridge.on_load(None)
    del bpy.types.Scene.asset_bridge
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
