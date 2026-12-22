"""Asset Bridge. Only import host APIs on demand."""
bl_info = {
    "name": "Asset Bridge",
    "author": "Asset Bridge",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "category": "Import-Export",
    "location": "View3D > Sidebar > Asset Bridge",
    "description": "Send FBX to Unity, Unreal Engine, Godot, 3ds Max or Maya",
}

def register():
    from . import blender_panel
    blender_panel.register()

def unregister():
    from . import blender_panel
    blender_panel.unregister()
