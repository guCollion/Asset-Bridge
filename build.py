"""Windows build with the .NET Framework compiler. No external Python packages."""
from pathlib import Path
import sys, os, subprocess, ast
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
OUT=Path(sys.argv[1]).resolve()
OUT.mkdir(exist_ok=True, parents=True)
B='Blender/scripts/addons/'
X='3ds Max/scripts/AssetBridge1/'
M='Maya/modules/AssetBridgeSuite/scripts/'
ENGINE={'godot':'Godot/addons/','unreal':'Unreal Engine/Plugins/','unity':'Unity/Assets/','max':'3ds Max/scripts/startup/','maya':'Maya/modules/'}
def destinations(path):
    if path.parts[0]=='hosts':
        yield ENGINE[path.parts[1]]+Path(*path.parts[2:]).as_posix()
        return
    p=path.as_posix()
    kind=p.replace('/abgodot/', '/abue/')
    if kind.startswith(('asset_bridge_suite/max_unity/','asset_bridge_suite/max_panel.','asset_bridge_suite/abue/max_', 'asset_bridge_suite/ab_exchange/max_')):
        yield X+p
    elif kind.startswith(('asset_bridge_suite/maya_panel.','asset_bridge_suite/abue/maya_','asset_bridge_suite/ab_exchange/maya_')):
        yield M+p
    elif kind.startswith(('asset_bridge_suite/unity_blender/','asset_bridge_suite/blender_panel.','asset_bridge_suite/abue/blender_', 'asset_bridge_suite/ab_exchange/blender_')):
        yield B+p
    else:
        for root in [B,M,X]: yield root+p

with ZipFile(OUT/'payload.zip','w', ZIP_DEFLATED) as host, ZipFile(OUT/'Asset-Bridge-Blender.zip','w',ZIP_DEFLATED) as blender:
    for directory in ('asset_bridge_suite','hosts'):
        for file in sorted((ROOT/directory).rglob('*')):
            if not file.is_file() or file.suffix not in ('.gd','.cfg','.ms','.mel','.py','.cs','.mod','.uplugin'): continue
            if file.suffix=='.py': ast.parse(file.read_text('utf-8-sig'), filename=file.name)
            for path in destinations(file.relative_to(ROOT)):
                host.write(file, path)
                if path.startswith(B): blender.write(file,path[len(B):])
    for path in [B+'asset_bridge_suite/blender_panel.py',M+'asset_bridge_suite/maya_panel.py',X+'asset_bridge_suite/max_panel.py','3ds Max/scripts/startup/AssetBridge1.ms','Unreal Engine/Plugins/AssetBridgeUE/AssetBridgeUE.uplugin','Maya/modules/AssetBridgeSuite.mod','Unity/Assets/AssetBridge/Editor/AssetBridgeWindow.cs']:
        assert path in host.namelist(),path
csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
args=[str(csc),'/nologo','/optimize+','/codepage:65001','/r:System.IO.Compression.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll', '/resource:'+str(OUT/'payload.zip')+',payload.zip',str(ROOT/'Installer.cs'),str(ROOT/'Maintenance.cs')]
if len(sys.argv)>2:
    args.extend(['/target:exe','/main:QARunner','/out:'+str(OUT/'QA.exe'),str(Path(sys.argv[2]).resolve())])
    if (ROOT/'Window.cs').is_file(): args.append(str(ROOT/'Window.cs'))
else:
    args.extend(['/target:winexe','/out:'+str(OUT/'AssetBridge-Setup.exe'),str(ROOT/'Window.cs'),'/win32manifest:'+str(ROOT/'app.manifest')])
args.sort(key=lambda a: int(a.endswith('.cs')))
subprocess.run(args,check=True)
