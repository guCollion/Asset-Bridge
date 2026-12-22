"""Asset Bridge editor receiver: only the editor thread imports FBX."""
import time
import traceback
from pathlib import Path
import unreal as ue
import abue_protocol as wire

ROOT=Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()
BASE=ROOT/'Saved'/'AssetBridgeUE'
_handle=None
_busy=False
_due=0
_pulse=0
_done={}


def log(message):
    ue.log('[AssetBridge] '+str(message))


def _set(obj,**values):
    for name,value in values.items():
        obj.set_editor_property(name,value)


def import_mesh(job):
    source,target,request,report=wire.validate(ROOT,job)
    package=job["package"]
    assets=ue.get_editor_subsystem(ue.EditorAssetSubsystem)
    exists=assets.does_asset_exist(package)
    if target.with_suffix('.umap').exists() or (target.exists() and not exists):
        raise RuntimeError("磁盘上存在未确认的同名资产，已停止")
    if exists:
        mesh=assets.load_asset(package)
        if not isinstance(mesh,ue.StaticMesh):
            raise RuntimeError("目标不是静态网格，已保护原资产")
        old=mesh.get_editor_property("asset_import_data")
        filename=old.get_first_filename() if old else ''
        if not filename or Path(ue.Paths.convert_relative_path_to_full(filename)).resolve()!=source:
            raise RuntimeError("同名资产来自其他源文件，已停止")
        dirty=ue.EditorLoadingAndSavingUtils.get_dirty_content_packages()
        if any(pkg.get_name()==package or pkg.get_path_name()==package for pkg in dirty):
            raise RuntimeError("请先保存 UE 中正在编辑的模型，再从建模软件同步")
    elif report.is_file() and wire.read(report).get("imported"):
        raise RuntimeError("已导入的模型被移动或缺失，请检查资产位置")
    folder=package.rsplit('/',1)[0]
    prior=set(assets.list_assets(folder,recursive=True,include_folder=False)) if not exists else set()
    options=ue.FbxImportUI()
    _set(options,automated_import_should_detect_type=False,
         mesh_type_to_import=ue.FBXImportType.FBXIT_STATIC_MESH,
         import_mesh=True,import_as_skeletal=False,import_animations=False,
         import_materials=not exists,import_textures=not exists)
    _set(options.static_mesh_import_data,combine_meshes=True,convert_scene_unit=True,
         remove_degenerates=False,generate_lightmap_u_vs=False)
    task=ue.AssetImportTask()
    _set(task,filename=str(source),destination_path=package.rsplit('/',1)[0],
         destination_name=source.stem,automated=True,save=True,replace_existing=exists,
         replace_existing_settings=False,options=options,factory=ue.FbxFactory())
    # Prevent alternating Interchange/legacy reimports from changing unit scale.
    flag="Interchange.FeatureFlags.Import.FBX"
    switched=ue.SystemLibrary.get_console_variable_bool_value(flag)
    editor=ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
    world=editor.get_editor_world() if editor else None
    try:
        if switched:
            ue.SystemLibrary.execute_console_command(world,flag+" 0")
        ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    finally:
        if switched:
            ue.SystemLibrary.execute_console_command(world,flag+" 1")
    results=list(task.get_objects())
    mesh=next((o for o in results if isinstance(o,ue.StaticMesh) and
               o.get_path_name().split('.')[0]==package),None)
    if not mesh or not target.is_file():
        raise RuntimeError("UE 未确认目标网格，详见输出日志")
    if not exists:
        # FBXFactory creates dependencies that the task itself may not save.
        deps={}
        for slot in mesh.get_editor_property("static_materials"):
            mat=slot.material_interface
            if mat:
                deps[mat.get_path_name()]=mat
                for tex in ue.MaterialEditingLibrary.get_used_textures(mat) or []:
                    if tex:
                        deps[tex.get_path_name()]=tex
        for path,asset in reversed(list(deps.items())):
            if path.startswith(folder+"/") and path not in prior:
                if not assets.save_loaded_asset(asset,only_if_is_dirty=True):
                    raise RuntimeError("无法保存新增材质或贴图 "+path)
        assets.save_loaded_asset(mesh,only_if_is_dirty=True)
    size=mesh.get_bounds().box_extent
    log('asset=%s size_cm=(%.3f, %.3f, %.3f) materials=%d' % (
        package,2*size.x,2*size.y,2*size.z,len(mesh.get_editor_property("static_materials"))))
    return ("UE 已重新导入 " if exists else "UE 已导入 ")+package


def process(path):
    job=wire.read(path)
    uid=job["id"]
    if path.name!=uid+".json":
        raise ValueError("请求标识不匹配")
    source,target,request,report=wire.paths(ROOT,job["package"],uid)
    if request!=path or request.resolve()!=request:
        raise ValueError("请求目录异常")
    last=wire.read(report) if report.exists() else {}
    if last.get('rev')==job['rev']:
        return False
    try:
        detail=import_mesh(job)
        success=True
    except Exception as exc:
        success=False
        detail="UE 导入失败 · "+str(exc)[:240]
        ue.log_warning("[AssetBridge] "+traceback.format_exc())
    wire.write(report,dict(rev=job['rev'],ok=success,message=detail,
                           imported=success or bool(last.get('imported'))))
    log(detail)
    return True


def process_pending(limit=1):
    handled=0
    for req in sorted((BASE/'Requests').glob('*.json')):
        try:
            stamp=req.stat().st_mtime_ns
            if _done.get(req)==stamp:
                continue
            _done[req]=stamp
            if process(req):
                handled+=1
        except Exception as exc:
            ue.log_warning('[AssetBridge] Invalid request: '+str(exc))
        if handled>=limit:
            break
    return handled


def tick(delta):
    global _busy,_due,_pulse
    now=time.monotonic()
    if _busy or now<_due:
        return
    _due=now+1.0
    _busy=True
    try:
        if now>_pulse:
            _pulse=now+5
            wire.write(wire.local(BASE/'online.json'),{"version":1})
        editor=ue.get_editor_subsystem(ue.UnrealEditorSubsystem)
        if editor and editor.get_game_world():
            return
        process_pending()
    except Exception as exc:
        ue.log_warning("[AssetBridge] "+str(exc))
        _due=now+10
    finally:
        _busy=False


def start():
    global _handle
    if _handle is None:
        _handle=ue.register_slate_post_tick_callback(tick)
        log("UE receiver loaded")
