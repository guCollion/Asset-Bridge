@tool
extends EditorPlugin

const RECEIPTS := "res://.asset_bridge/"
var panel: VBoxContainer
var models: ItemList
var status: Label

func _enter_tree() -> void:
    panel = VBoxContainer.new()
    var bar := HBoxContainer.new()
    panel.add_child(bar)
    var refresh := Button.new()
    refresh.text = "刷新 FBX"
    refresh.pressed.connect(_refresh)
    bar.add_child(refresh)
    var locate := Button.new()
    locate.text = "定位所选模型"
    locate.pressed.connect(_locate_selected)
    bar.add_child(locate)
    status = Label.new()
    bar.add_child(status)
    models = ItemList.new()
    models.custom_minimum_size.y = 140
    models.size_flags_vertical = Control.SIZE_EXPAND_FILL
    models.item_activated.connect(_locate)
    panel.add_child(models)
    add_control_to_bottom_panel(panel, "Asset Bridge")
    EditorInterface.get_resource_filesystem().filesystem_changed.connect(_list_models)
    _list_models()

func _exit_tree() -> void:
    EditorInterface.get_resource_filesystem().filesystem_changed.disconnect(_list_models)
    remove_control_from_bottom_panel(panel)
    panel.queue_free()

func _refresh() -> void:
    var fs := EditorInterface.get_resource_filesystem()
    if not fs.is_scanning():
        fs.scan()
    _list_models()

func _list_models() -> void:
    var selected := models.get_selected_items()
    var previous := models.get_item_text(selected[0]) if not selected.is_empty() else ""
    models.clear()
    var folder := DirAccess.open(RECEIPTS)
    var paths: Dictionary = {}
    if folder:
        for file in folder.get_files():
            if not file.ends_with(".json"):
                continue
            var data = JSON.parse_string(FileAccess.get_file_as_string(RECEIPTS + file))
            if not data is Dictionary:
                continue
            var path := str(data.get("package", ""))
            if not path.begins_with("res://") or not path.ends_with(".fbx") or path != path.simplify_path():
                continue
            if FileAccess.file_exists(path):
                paths[path] = FileAccess.get_modified_time(path)
    var ordered := paths.keys()
    ordered.sort_custom(func(a,b): return paths[a] > paths[b])
    for path in ordered:
        var index := models.add_item(path)
        if path == previous:
            models.select(index)
    if models.item_count and models.get_selected_items().is_empty():
        models.select(0)
    status.text = "已发送 %d 个 FBX  ·  双击定位" % models.item_count if models.item_count else "在建模软件中选择 Godot，发送到本项目"

func _locate_selected() -> void:
    var selected := models.get_selected_items()
    if not selected.is_empty():
        _locate(selected[0])

func _locate(index: int) -> void:
    var path := models.get_item_text(index)
    if FileAccess.file_exists(path):
        EditorInterface.select_file(path)
    else:
        _list_models()
