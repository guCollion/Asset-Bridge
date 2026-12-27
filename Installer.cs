using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Asset Bridge")]
[assembly: AssemblyProduct("Asset Bridge")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace BridgeSetup {
    // Relative to a versioned Blender profile, Max language profile, Maya app dir or project.
    internal partial class Package {
        public const string Blender="Blender", Max="3ds Max", Maya="Maya", Unity="Unity", UE="Unreal Engine", Godot="Godot";
        public static readonly string[] Names = {Blender,Max,Maya,Unity,UE,Godot};
        public static readonly string[] Hints = {
            "选择用户配置目录，例如 Blender\\5.3。下次打开 Blender 时，在偏好设置的插件页勾选 Asset Bridge。",
            "选择 3ds Max 2024 用户目录，例如 2024 - 64bit\\CHS。重启 Max 后使用 Asset Bridge 工具栏。",
            "选择 Maya 用户目录，例如 文档\\maya。插件会安装到 modules 目录。重启 Maya 后打开 AssetBridge 工具架。",
            "选择含 Assets 和 ProjectSettings 的 Unity 项目根目录。要从 Unity 发回模型，请同时安装建模软件插件。",
            "选择 UE5 项目根目录，里面应有 .uproject 和 Content。重启编辑器后接收 FBX，并生成 .uasset。",
            "选择含 project.godot 的根目录。助手可选，可刷新或定位 FBX。"
        };
        public static readonly string[] After = {
            "Blender   ·   偏好设置 → 插件 → 勾选 Asset Bridge，然后在视图中按 N。",
            "3ds Max   ·   重启后点击 Asset Bridge 工具栏按钮。",
            "Maya   ·   重启后在 AssetBridge 工具架点击 AB。",
            "Unity   ·   等编译完成，右键 FBX → Asset Bridge → 发送到建模软件。",
            "UE5   ·   重启项目，确认插件 Asset Bridge UE 已启用。",
            "Godot   ·   项目 → 项目设置 → 插件，启用 Asset Bridge。"
        };
        static void Check(string host, string root) {
            string name = Path.GetFileName(root);
            int index = Array.IndexOf(Names,host);
            if (index<0) throw new InvalidOperationException("未知组件");
            bool valid=false;
            switch(host) {
                case Blender:
                    Version v;
                    valid=Version.TryParse(name,out v) && v>=new Version(4,2)
                        && (Directory.Exists(root) || Directory.Exists(Path.GetDirectoryName(root)))
                        && !File.Exists(Path.Combine(Path.GetDirectoryName(root),"blender.exe"));
                    break;
                case Max:
                    valid=Directory.Exists(root) && (File.Exists(Path.Combine(root,"3dsMax.ini"))
                        || File.Exists(Path.Combine(root,"Plugin.UserSettings.ini")));
                    break;
                case Maya:
                    valid=(Directory.Exists(root) && (name.Equals("maya",StringComparison.OrdinalIgnoreCase)
                        || Directory.Exists(Path.Combine(root,"modules")) || root.Equals(Environment.GetEnvironmentVariable("MAYA_APP_DIR"),StringComparison.OrdinalIgnoreCase)))
                        || (name.Equals("maya",StringComparison.OrdinalIgnoreCase) && Directory.Exists(Path.GetDirectoryName(root)));
                    break;
                case Unity:
                    valid=Directory.Exists(Path.Combine(root,"Assets")) && File.Exists(Path.Combine(root,"ProjectSettings","ProjectVersion.txt"));
                    break;
                case Godot:
                    valid=File.Exists(Path.Combine(root,"project.godot"));
                    break;
                case UE:
                    valid=Directory.Exists(Path.Combine(root,"Content")) && Directory.GetFiles(root,"*.uproject").Length==1;
                    break;
            }
            if (!valid) throw new InvalidOperationException(host+" 目录不正确。\n"+Hints[index]);
        }
        readonly Dictionary<string,byte[]> pending=new Dictionary<string,byte[]>(StringComparer.OrdinalIgnoreCase);
        static readonly HashSet<string> Previous=new HashSet<string>{
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/unity_edit.py|447F99AA5CA70955546E95EB353AA7BCD976D61B201E48C093F758F9E834FF05",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/unity_edit.py|447F99AA5CA70955546E95EB353AA7BCD976D61B201E48C093F758F9E834FF05",
            "Blender/scripts/addons/asset_bridge_suite/unity_edit.py|447F99AA5CA70955546E95EB353AA7BCD976D61B201E48C093F758F9E834FF05",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/__init__.py|5C215CEE90253B3574261FB99B472799E3278468546718703F1C3400E3CF87D0",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/panel.py|46753B22DE5008290D37769965CAFB17B7AEAABC4C5A3CE6C743A48A3D4B2B09",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/abue/maya_ui.py|0B880FEDFE18B592B7D25CC815D4E635A48630EDFE17091225E9F969C4CA234D",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/abue/max_ui.py|B1FB8257AFD5143822BDBCA5105566090984D92A98F68B391B3FFB351F54E639",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/abue/client.py|D5F9BA374A5A5F8335AA918CC7DBF3D5C003C7A566135B4EB6C5CD825ED0D98C",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/abue/client.py|D5F9BA374A5A5F8335AA918CC7DBF3D5C003C7A566135B4EB6C5CD825ED0D98C",
            "Blender/scripts/addons/asset_bridge_suite/abue/client.py|D5F9BA374A5A5F8335AA918CC7DBF3D5C003C7A566135B4EB6C5CD825ED0D98C",
            "Blender/scripts/addons/asset_bridge_suite/abue/blender_ui.py|59464614300CC584C19C28501808D93FAADD371B88CB1C27397B4BF40B56727D",
            "Blender/scripts/addons/asset_bridge_suite/abue/blender_bridge.py|CF05A21F21279A4C196FF5EACD278138D6CD82E69354CC0EE8A16B3C5FCDFEF3",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/abgodot/maya_ui.py|27996F5FBA4F6DD7EB1582E1FAD1D3110440F3FCE193621F1A8A625B4EF4332B",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/abgodot/max_ui.py|B558FB8EBBA72D0857771A68C0E4FAF56BD1806914E20F5F6F5EAC85794C04DC",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/abgodot/client.py|8217732FB6FD1D861A1A34532707FB436D0AF166608BAB3D452439924F8845F0",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/abgodot/client.py|8217732FB6FD1D861A1A34532707FB436D0AF166608BAB3D452439924F8845F0",
            "Blender/scripts/addons/asset_bridge_suite/abgodot/client.py|8217732FB6FD1D861A1A34532707FB436D0AF166608BAB3D452439924F8845F0",
            "Blender/scripts/addons/asset_bridge_suite/abgodot/blender_ui.py|6118B9047526B01093851900FED3833A0532BBED9D4379DF78D4747C17A50F62",
            "Blender/scripts/addons/asset_bridge_suite/abgodot/blender_bridge.py|E1AB34AFCBE68CA18DD46DA4F67055FC00D6BB29A441AE47FA7F9BDC5DA7670A",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/maya_asset_bridge/panel.py|2FD76C4DC176B799AF6FA4C4D6CE5E1DF49B33D61AB78DDE49D5FE6C7FF7A6BF",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/maya_asset_bridge/core.py|8B040611E9FE151BD0939D35600879E2CBEAE04199351B31F28D7D5957FDA801",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/unity_edit.py|F62482222E438C2D762898721C75EEE41AE5FE908E127E3CB420CD854245E1DC",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/unity_edit.py|F62482222E438C2D762898721C75EEE41AE5FE908E127E3CB420CD854245E1DC",
            "Blender/scripts/addons/asset_bridge_suite/unity_edit.py|F62482222E438C2D762898721C75EEE41AE5FE908E127E3CB420CD854245E1DC",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/bridge.py|A1D87DA1ED75C24FC9782CC220909A6E09120C9B8FA74692E3D240BDB02550FE",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/__init__.py|F49B99C9DA82DCF0AD12A93B9F4E6A1433EAD82ECD24CDD1129263EFF71EA541",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/panel.py|98F074CE04AA79E970B3FA09AB817D209C357F7A12C5A1FD3B6EE1FA493FCCE8",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/core.py|0E0D1CEF6B4EF195C9AB99AB6CA06A41D4AAACA36075826449B52856CB38F95E",
            "Unity/Assets/AssetBridge/Editor/AssetBridgeWindow.cs|8107CC4745CD1FE61612E62597A0D41F937B80A0062D302FD0C8374BBA6EA964",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/transfer.py|5BE55EB487760B4CC087B5AC1F092A466EDE716883B5768CA1D56FB03B922C3D",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/bridge.py|0A3B2B26F1AEBEBF56324255F71349C26C3A7B07FCBF061D3B74B0DD3FC84CA1",
            "Blender/scripts/addons/asset_bridge_suite/unity_blender/__init__.py|FF7ACE633FF7D24B529CBC7F7B1E75C3D55E765037A1BFE8198C1AAEA6068402",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/maya_panel.py|4D2610F1D34F1B4ECA8F9CF3B12AB76F3511DAADD98CDEB5CA81EECB6103339B",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/transfer.py|5BE55EB487760B4CC087B5AC1F092A466EDE716883B5768CA1D56FB03B922C3D",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/panel.py|AF394FFDDE14117DBF557AEFA58D18FF8C91C93D1B6AD17C0D82CEAB7591F717",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_unity/core.py|291697C231097583627EBD343F683BE2228F1B7873E5226541F97F16A257CC2D",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_panel.py|3D9B380825AC494182FE8144E3005120338B1C741E04E73E408AFDC37F0C6D0D",
            "Blender/scripts/addons/asset_bridge_suite/blender_panel.py|155CCE684DB2CC345486CAB0655B2ABB25A4A53B552D89E1CEAAA6B51EACFBC6",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/ab_exchange/transport.py|93A35EA9F2917203E5911C22619D0F999A6643282CFFE06BAF9D2BBA415C26B8",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/transport.py|93A35EA9F2917203E5911C22619D0F999A6643282CFFE06BAF9D2BBA415C26B8",
            "Blender/scripts/addons/asset_bridge_suite/ab_exchange/transport.py|93A35EA9F2917203E5911C22619D0F999A6643282CFFE06BAF9D2BBA415C26B8",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/maya_asset_bridge/transfer.py|A4E13DF655924A95AC3527EC32A5719F519EFAC71482124E2B1ED00D12023987",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/maya_asset_bridge/panel.py|4CEFF9E05697681745C9D49CC2CA828697941CFF4FFA12036D4712FEE59FEE38",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/ab_exchange/maya_asset_bridge/core.py|3D1496B3213D36D0FA48919D9003EE8163DB2A1D57093B788A71520EDC9F18DA",
            "Blender/scripts/addons/asset_bridge_suite/ab_exchange/blender_host.py|395F531D7557DCA79973D40D191DF92CD5CE155F66EAEDEFAD86F24CE97170EB",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/__init__.py|106EE2FCCE4E0D71B055B956D160E735F0F32926823EE8A17442C1C14B4785DA",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/__init__.py|3532F41DFFFDCECD25BB82AEC2898ECB428B2B1AF1DC07EB0F5B8048643F3F84",
            "3ds Max/scripts/AssetBridge1/asset_bridge_suite/max_panel.py|292C94FFB6BC53C2E904E5CBF1C617BB97957CB241C516E4DD0F126E33EF632D",
            "Blender/scripts/addons/asset_bridge_suite/__init__.py|106EE2FCCE4E0D71B055B956D160E735F0F32926823EE8A17442C1C14B4785DA",
            "Blender/scripts/addons/asset_bridge_suite/__init__.py|3532F41DFFFDCECD25BB82AEC2898ECB428B2B1AF1DC07EB0F5B8048643F3F84",
            "Blender/scripts/addons/asset_bridge_suite/blender_panel.py|102E2BF9F08B0E29BCDA3A4FE9909DD7F5D19A15AC22EA7F9278A4B48BAD74AF",
            "Blender/scripts/addons/asset_bridge_suite/blender_panel.py|B18C134BF006374681522C216914C1F4128CC3158BDA3D1E2FEF4CF68B6D710E",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/__init__.py|106EE2FCCE4E0D71B055B956D160E735F0F32926823EE8A17442C1C14B4785DA",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/__init__.py|3532F41DFFFDCECD25BB82AEC2898ECB428B2B1AF1DC07EB0F5B8048643F3F84",
            "Maya/modules/AssetBridgeSuite/scripts/asset_bridge_suite/maya_panel.py|B13BE348CD1EA769105A450897D06EC0026746664F5A015C4BDEC412E2BA6953",
            "Maya/modules/AssetBridgeSuite/shelves/shelf_AssetBridge.mel|74B4080318F6E4CAC1A2B055F9E7FF1D3369865813001913415598BFA48818D1"
        };
        readonly Dictionary<string,byte[]> originals=new Dictionary<string,byte[]>();
        static bool Recognized(string key,byte[] bytes) {
            using(var sha=System.Security.Cryptography.SHA256.Create())
                return Previous.Contains(key+"|"+BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-",""));
        }
        public int Existing;
        public int Count {get{return pending.Count;}}
        public void Add(string host, string path) {
            path=path.Trim().Trim('"');
            if (!Regex.IsMatch(path,@"^[A-Za-z]:[\\/]")) throw new IOException(host+" 需要本机的完整目录。\n"+Hints[Array.IndexOf(Names,host)]);
            string root=Path.GetFullPath(path).TrimEnd('\\');
            Check(host,root);
            Root=root; Host=host;
            string prefix=host+"/";
            int found=0;
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
            using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)) {
                foreach(var entry in zip.Entries) {
                    if(!entry.FullName.StartsWith(prefix,StringComparison.Ordinal) || String.IsNullOrEmpty(entry.Name)) continue;
                    string file=Path.GetFullPath(Path.Combine(root,entry.FullName.Substring(prefix.Length)));
                    if(!file.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)) throw new IOException("安装包包含无效路径。");
                    if(file.Length>=260) throw new IOException("目录太长，请选择更短的路径。\n"+file);
                    for(string dir=file;dir.Length>=root.Length;dir=Path.GetDirectoryName(dir)) {
                        if (!File.Exists(dir) && !Directory.Exists(dir)) continue;
                        var flags=File.GetAttributes(dir);
                        if((flags & FileAttributes.ReparsePoint)!=0) throw new IOException("目录包含链接，请使用实际路径。\n"+dir);
                        if((dir==file)==((flags & FileAttributes.Directory)!=0)) throw new IOException("文件和目录重名。\n"+dir);
                    }
                    found++;
                    using(var buffer=new MemoryStream()) {
                        using(var src=entry.Open()) src.CopyTo(buffer);
                        byte[] content=buffer.ToArray();
                        if(File.Exists(file)) {
                            if(new FileInfo(file).Length>1048576) throw new IOException("已有文件过大，请检查："+file);
                            var bytes=File.ReadAllBytes(file);
                            Installed.Add(file,bytes);
                            if(bytes.SequenceEqual(content)) Existing++;
                            else if(Recognized(entry.FullName,bytes)) {
                                originals.Add(file,bytes);
                                pending.Add(file,content);
                            } else throw new IOException("已有文件与安装包不同，已保护本地修改。\n\n"+file);
                        } else pending.Add(file,content);
                    }
                }
            }
            if(found==0) throw new IOException("安装包缺少 "+host+" 文件。");
        }
        public void Apply() {
            // Entry points last. A retry skips identical files after an interrupted installation.
            foreach(var item in pending.OrderBy(x=>originals.ContainsKey(x.Key)?2:Regex.IsMatch(x.Key,@"(?i)(\.ms|\.mod|\.uplugin|__init__\.py)$")?1:0)) {
                Directory.CreateDirectory(Path.GetDirectoryName(item.Key));
                bool update=originals.ContainsKey(item.Key);
                string part=update?item.Key+"."+Guid.NewGuid().ToString("N")+".tmp":item.Key;
                using(var dst=new FileStream(part,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                    dst.Write(item.Value,0,item.Value.Length);
                if(update) {
                    if(!File.ReadAllBytes(item.Key).SequenceEqual(originals[item.Key]))
                        throw new IOException("安装期间文件发生变化，已停止更新："+item.Key);
                    File.Replace(part,item.Key,part+".bak");
                }
            }
        }
    }

    internal class Detect {
        public static string Join(params string[] parts) {return Path.Combine(parts);}
        static string Local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        static string App=Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        static string Docs=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        static string Program=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        static string Reg(string key,string value) {
            try{return (Registry.GetValue(key,value,"") as string ?? "").Trim('"');} catch{return "";}
        }
        static string[] Dirs(string root,string pattern) {
            try{return Directory.GetDirectories(root,pattern);} catch{return new string[0];}
        }
        public List<string>[] Paths=Package.Names.Select(n=>new List<string>()).ToArray();
        public string[] Status={"未检测到","未检测到","未检测到 · 预览版","助手可选","接收插件","4.3+  ·  可选"};
        void Add(int i,string s) {
            if(!String.IsNullOrWhiteSpace(s) && !Paths[i].Contains(s,StringComparer.OrdinalIgnoreCase)) Paths[i].Add(s);
        }
        static bool HasProject(string p) {
            try{return Directory.GetFiles(p,"*.uproject").Length==1;}
            catch(IOException){return false;} catch(UnauthorizedAccessException){return false;}
        }
        public Detect() {
            string blender=Join(App,"Blender Foundation","Blender");
            var bins=new List<string>();
            string steam=Reg(@"HKEY_CURRENT_USER\Software\Valve\Steam","SteamPath");
            if(steam.Length>0) bins.Add(Join(steam,"steamapps","common","Blender","blender.exe"));
            bins.Add(Reg(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\blender.exe",""));
            foreach(var dir in Dirs(Join(Program,"Blender Foundation"),"Blender *")) bins.Add(Join(dir,"blender.exe"));
            var versions=new List<Version>();
            foreach(string exe in bins.Where(File.Exists)) {
                var f=FileVersionInfo.GetVersionInfo(exe);
                var v=new Version(f.FileMajorPart,f.FileMinorPart);
                if(v>=new Version(4,2) && !versions.Contains(v)) versions.Add(v);
            }
            foreach(var v in versions.OrderByDescending(v=>v)) Add(0,Join(blender,v.ToString()));
            if(versions.Count>0) Status[0]=versions.Max().ToString()+"  ·  插件";
            foreach(var path in Dirs(blender,"*").OrderByDescending(d=>d)) {
                Version v;
                if(Version.TryParse(Path.GetFileName(path),out v) && v>=new Version(4,2)) Add(0,path);
            }
            if(versions.Count==0 && Paths[0].Count>0) Status[0]="找到用户配置";
            var max=Reg(@"HKEY_LOCAL_MACHINE\SOFTWARE\Autodesk\3dsMax\26.0","Installdir");
            var profiles=Dirs(Join(Local,"Autodesk","3dsMax","2024 - 64bit"),"*")
                .Where(d=>File.Exists(Join(d,"3dsMax.ini"))).OrderByDescending(d=>File.GetLastWriteTimeUtc(Join(d,"3dsMax.ini")));
            foreach(string p in profiles) Add(1,p);
            var demoProfile=Join(Local,"AssetBridge","Max2024","Profile");
            if(File.Exists(Join(demoProfile,"3dsMax.ini"))) Add(1,demoProfile);
            if(max.Length>0 && File.Exists(Join(max,"3dsmax.exe"))) Status[1]="2024  ·  工具栏";
            else if(Paths[1].Count>0) Status[1]="找到 2024 配置";
            string maya=Environment.GetEnvironmentVariable("MAYA_APP_DIR") ?? Join(Docs,"maya");
            if(Directory.Exists(maya) || Dirs(Join(Program,"Autodesk"),"Maya20*").Any(p=>File.Exists(Join(p,"bin","maya.exe")))) {
                Status[2]="工具架  ·  预览版";
                Add(2,maya);
            }
            var unityRoots=new List<string>{Join(Program,"Unity","Hub","Editor")};
            var ueRoots=new List<string>{Join(Program,"Epic Games")};
            foreach(var d in DriveInfo.GetDrives().Where(d=>d.DriveType==DriveType.Fixed && d.IsReady)) {
                string root=d.RootDirectory.FullName;
                unityRoots.Add(Join(root,"Unity","Version"));
                ueRoots.Add(Join(root,"UE"));
            }
            int unity=unityRoots.SelectMany(p=>Dirs(p,"*")).Count(p=>File.Exists(Join(p,"Editor","Unity.exe")));
            if(unity>0) Status[3]=unity+" 个版本  ·  双向";
            var ue=ueRoots.SelectMany(p=>Dirs(p,"UE_5.*")).Where(p=>File.Exists(Join(p,"Engine","Binaries","Win64","UnrealEditor.exe")))
                .Select(p=>Path.GetFileName(p).Substring(3)).Distinct().OrderBy(v=>v).ToArray();
            if(ue.Length>0) Status[4]=String.Join(" / ",ue);
            var projects=new List<string>{Join(Docs,"Unreal Projects")};
            projects.AddRange(ueRoots.Select(p=>Join(p,"Unreal Projects")));
            foreach(string parent in projects)
                foreach(string p in Dirs(parent,"*").OrderByDescending(x=>File.Exists(Join(x,"Plugins","AssetBridgeUE","AssetBridgeUE.uplugin"))))
                    if(Directory.Exists(Join(p,"Content")) && HasProject(p)) Add(4,p);
            try {
                string hub=Join(App,"UnityHub","projectDir.json");
                if(File.Exists(hub)) {
                    var m=Regex.Match(File.ReadAllText(hub),"\"directoryPath\"\\s*:\\s*\"([^\"]+)\"");
                    string parent=m.Groups[1].Value.Replace("\\\\","\\");
                    if(Regex.IsMatch(parent,@"^[a-zA-Z]:[\\/]"))
                        foreach(string p in Dirs(parent,"*").OrderByDescending(x=>File.Exists(Join(x,"Assets","AssetBridge","Editor","AssetBridgeWindow.cs"))))
                            if(File.Exists(Join(p,"ProjectSettings","ProjectVersion.txt")) && Directory.Exists(Join(p,"Assets"))) Add(3,p);
                }
            } catch(IOException){} catch(UnauthorizedAccessException){}
        }
    }
}
