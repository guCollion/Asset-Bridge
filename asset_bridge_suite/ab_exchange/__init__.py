"""Asset Bridge • direct local FBX exchange, no Unity dependency."""
bl_info = {
    "name": "Asset Bridge · FBX 互传",
    "author": "Asset Bridge",
    "description": "本机 Blender、3ds Max、Maya 间发送和接收静态模型",
    "location": "3D Viewport > Sidebar > Asset Bridge",
    "version": (0, 2, 0),
    "blender": (4, 2, 0),
    "category": "Import-Export",
}


def register():
    from . import blender_host
    blender_host.register()


def unregister():
    from . import blender_host
    blender_host.unregister()
