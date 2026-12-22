"""One sidebar. Keep the same scene properties and operators as the standalone tools."""
import os
from pathlib import Path
import bpy
from . import unity_blender as unity, unity_status
from .abgodot import blender_ui as godot
from .abue import blender_ui as unreal
from .ab_exchange import blender_host as exchange

MODULES = (unity, unreal, godot, exchange)
TARGETS = (('UNITY', 'Unity', '发送到 Unity 的 Assets 文件夹'),
           ('UNREAL', 'UE5', '发送到虚幻引擎的 Content 文件夹'),
           ('GODOT', 'Godot', '发送到 Godot 项目文件夹'),
           ('FBX', 'FBX 互传', '与本机 3ds Max 和 Maya 互传静态模型'))

def status(layout, context):
    current = unity.current(context)
    directory = current.path if current else context.scene.asset_bridge.directory
    if directory:
        target = os.path.normcase(os.path.normpath(directory))
        for root in unity_status.projects():
            local = os.path.normcase(os.path.join(root, 'Assets'))
            if target == local or target.startswith(local + os.sep):
                layout.label(text='Unity 在线 · ' + Path(root).name, icon='CHECKMARK')
                break

def receiver(layout):
    on = exchange.auto
    row = layout.row(align=True)
    row.operator('abx.auto', text='接收新物体' if on else '已暂停接收',
                 icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT', depress=on)
    row.operator('abx.connect', text='断开', icon='UNLINKED')

class ABSUITE_PT_main(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "Asset Bridge"

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        row = layout.row(align=True)
        row.scale_y = 1.25
        row.prop(wm, 'asset_bridge_target', expand=True)
        layout.separator(factor=0.5)
        if exchange.bridge:
            receiver(layout)
        if wm.asset_bridge_target == 'UNITY':
            if not exchange.bridge:
                layout.operator('abx.connect', text='连接本机 · 接收 Unity 模型', icon='LINKED')
            elif exchange.auto:
                layout.label(text="可从 Unity 右键发送模型", icon='IMPORT')
            status(layout, context)
            unity.AB_PT_main.draw(self, context)
        elif wm.asset_bridge_target == 'UNREAL':
            unreal.ABUE_PT_main.draw(self, context)
        elif wm.asset_bridge_target == 'GODOT':
            godot.ABGD_PT_main.draw(self, context)
        elif not exchange.bridge:
            box = layout.box()
            unity.lines(box, context, "请在 3ds Max 或 Maya 中打开 Asset Bridge。连接后会自动接收新物体。", 'INFO')
            row = layout.row()
            row.scale_y = 1.5
            row.operator('abx.connect', text='连接本机互传', icon='LINKED')
        else:
            layout.label(text="已选 %d 个物体" % len(context.selected_objects)
                         if context.mode == 'OBJECT' else "请切回物体模式", icon='MESH_CUBE')
            for key in ('max', 'maya'):
                n = exchange.peers.get(key, 0)
                suffix = "" if n == 1 else (" · 多个窗口" if n else " · 未连接")
                row = layout.row()
                row.enabled = n == 1 and context.mode == 'OBJECT' and bool(context.selected_objects)
                row.scale_y = 1.5
                row.operator("abx.send", text="发送到 " + exchange.LABELS[key] + suffix, icon='EXPORT').target = key
            box = layout.box()
            box.alert = exchange.failure
            unity.lines(box, context, exchange.last, 'ERROR' if exchange.failure else 'INFO')

class ABSUITE_PT_links(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Asset Bridge"
    bl_label = "当前目标的绑定"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return context.window_manager.asset_bridge_target != 'FBX'

    def draw(self, context):
        if context.window_manager.asset_bridge_target == 'UNITY':
            unity.AB_PT_bindings.draw(self, context)
        elif context.window_manager.asset_bridge_target == 'GODOT':
            godot.ABGD_PT_bindings.draw(self, context)
        else:
            unreal.ABUE_PT_bindings.draw(self, context)

PANELS = (ABSUITE_PT_main, ABSUITE_PT_links)
_active = []
_panels = []

def register():
    if _active:
        return
    if (hasattr(bpy.types.Scene, 'asset_bridge') or hasattr(bpy.types.Scene, 'asset_bridge_ue')
            or hasattr(bpy.types, 'ABX_OT_connect')):
        raise RuntimeError('请先在偏好设置中停用旧版 Asset Bridge（Unity、UE 或 FBX 互传），再启用整合插件。已有模型绑定会保留。')
    try:
        for mod in MODULES:
            mod.classes = tuple(c for c in mod.classes if not issubclass(c, bpy.types.Panel))
            mod.register()
            _active.append(mod)
        bpy.types.WindowManager.asset_bridge_target = bpy.props.EnumProperty(
            name='目标', items=TARGETS, default='UNITY', options={'SKIP_SAVE'})
        for cls in PANELS:
            bpy.utils.register_class(cls)
            _panels.append(cls)
    except Exception:
        unregister()
        raise

def unregister():
    while _panels:
        bpy.utils.unregister_class(_panels.pop())
    if hasattr(bpy.types.WindowManager, 'asset_bridge_target'):
        del bpy.types.WindowManager.asset_bridge_target
    while _active:
        _active.pop().unregister()
