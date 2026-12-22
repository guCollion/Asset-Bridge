using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace BridgeSetup {
    internal partial class Package {
        internal readonly Dictionary<string,byte[]> Installed=new Dictionary<string,byte[]>(StringComparer.OrdinalIgnoreCase);
        internal string Host,Root;
        internal string State {
            get {
                if(Installed.Count==0) return "未安装";
                if(originals.Count>0) return "可更新";
                return pending.Count>0?"安装不完整":"已安装";
            }
        }
        internal static Package Inspect(string host,string path) {
            var p=new Package();
            p.Add(host,path);
            return p;
        }
    }

    internal class Removal {
        readonly Dictionary<string,byte[]> files=new Dictionary<string,byte[]>(StringComparer.OrdinalIgnoreCase);
        readonly List<string> details=new List<string>();
        readonly List<Package> targets=new List<Package>();
        string project;
        byte[] before,after;
        internal int Count {get{return files.Count;}}
        internal string Summary {get{return String.Join("\n\n",details);}}
        static void Guard(string path) {
            for(string x=path;!String.IsNullOrEmpty(x);x=Path.GetDirectoryName(x)) {
                if((File.GetAttributes(x)&FileAttributes.ReparsePoint)!=0)
                    throw new IOException("不能通过链接卸载插件。\n"+x);
            }
        }
        static byte[] Read(string path) {
            Guard(path);
            if(new FileInfo(path).Length>4194304) throw new IOException("请检查异常文件："+path);
            return File.ReadAllBytes(path);
        }
        void GodotSettings(string path) {
            before=Read(path);
            var utf=new UTF8Encoding(false,true);
            string text=utf.GetString(before);
            const string plugin="\"res://addons/asset_bridge/plugin.cfg\"";
            if(!text.Contains(plugin)) return;
            var section=Regex.Match(text,@"(?ms)^\[editor_plugins\][ \t]*\r?\n.*?(?=^\[|\z)");
            var match=Regex.Match(section.Value,@"(?m)^enabled\s*=\s*PackedStringArray\(([^()\r\n]*)\)");
            if(!match.Success || !match.Groups[1].Value.Contains(plugin))
                throw new IOException("请在 Godot 项目设置中停用 Asset Bridge，退出后再卸载。");
            var others=match.Groups[1].Value.Split(',').Select(x=>x.Trim()).Where(x=>x!=plugin).ToArray();
            if(others.Any(x=>!Regex.IsMatch(x,"^\"[^\"]+\"$")))
                throw new IOException("请先在 Godot 中停用 Asset Bridge。");
            int pos=section.Index+match.Groups[1].Index;
            after=utf.GetBytes(text.Substring(0,pos)+String.Join(", ",others)+text.Substring(pos+match.Groups[1].Length));
            project=path;
        }
        internal void Add(string host,string folder) {
            var p=Package.Inspect(host,folder);
            int start=Count;
            foreach(var item in p.Installed) files.Add(item.Key,item.Value);
            if(host==Package.Max) {
                var macro=Path.Combine(p.Root,"usermacros","Asset Bridge-AssetBridgeOpen.mcr");
                if(File.Exists(macro)) {
                    var bytes=Read(macro);
                    using(var sha=System.Security.Cryptography.SHA256.Create())
                        if(BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","")=="5D2D14515D51859D644781C5C7D88C5006C79E90F90653D1949C86B66F512D55")
                            files.Add(macro,bytes);
                }
            }
            if(Count==start) return;
            if(host==Package.Godot) GodotSettings(Path.Combine(p.Root,"project.godot"));
            if(host==Package.UE) {
                string descriptor=Encoding.UTF8.GetString(Read(Directory.GetFiles(p.Root,"*.uproject").Single()));
                if(Regex.Matches(descriptor,@"\{[^{}]*\}").Cast<Match>().Any(m=>m.Value.Contains("\"AssetBridgeUE\"") && Regex.IsMatch(m.Value,"\"Enabled\"\\s*:\\s*true",RegexOptions.IgnoreCase)))
                    throw new IOException("请先在 UE 项目中停用 Asset Bridge UE 并关闭编辑器，再卸载。\n"+p.Root);
            }
            targets.Add(p);
            details.Add(host+"  ·  "+(Count-start)+" 个文件\n"+p.Root+(host==Package.Godot && project!=null?"\n同时备份 project.godot 并停用 Asset Bridge。":""));
        }
        static void Same(string file,byte[] bytes) {
            if(!Read(file).SequenceEqual(bytes)) throw new IOException("文件已变化，已停止。\n"+file);
        }
        internal void Apply(string backup) {
            if(Count==0) return;
            if(Directory.Exists(backup)) throw new IOException("请使用新的备份目录。");
            foreach(var pair in files) Same(pair.Key,pair.Value);
            if(project!=null) Same(project,before);
            var moved=new List<KeyValuePair<string,string>>();
            Directory.CreateDirectory(backup);
            Guard(backup);
            File.WriteAllText(Path.Combine(backup,"安装位置.txt"),Summary);
            try {
                foreach(var entry in files) {
                    var p=targets.Single(x=>entry.Key.StartsWith(x.Root+"\\",StringComparison.OrdinalIgnoreCase));
                    string dest=Path.Combine(backup,p.Host,entry.Key.Substring(p.Root.Length+1));
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    Guard(Path.GetDirectoryName(dest));
                    Same(entry.Key,entry.Value);
                    File.Move(entry.Key,dest);
                    moved.Add(new KeyValuePair<string,string>(entry.Key,dest));
                }
                if(project!=null) {
                    Same(project,before);
                    File.Copy(project,Path.Combine(backup,"Godot","project.godot"));
                    string tmp=project+"."+Guid.NewGuid().ToString("N")+".tmp";
                    using(var stream=File.Open(tmp,FileMode.CreateNew)) stream.Write(after,0,after.Length);
                    Same(project,before);
                    File.Replace(tmp,project,null);
                }
            } catch(Exception e) {
                moved.Reverse();
                var failures=new List<string>();
                foreach(var pair in moved) {
                    try{File.Move(pair.Value,pair.Key);}catch{failures.Add(pair.Key);}
                }
                throw new IOException(e.Message+(failures.Count==0?"\n已撤回文件移动。":"\n部分文件未能自动恢复，请查看备份。\n"+backup),e);
            }
        }
    }
    internal static class Locations {
        static string Dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"AssetBridge","Setup");
        internal static string Backup() {return Path.Combine(Dir,"Backups",DateTime.Now.ToString("yyyyMMdd-HHmmss")+"-"+Guid.NewGuid().ToString("N").Substring(0,6));}
        internal static void Save(int i,string path) {
            try {
                Directory.CreateDirectory(Dir);
                File.WriteAllText(Path.Combine(Dir,i+".txt"),Path.GetFullPath(path.Trim().Trim('"')));
            } catch(IOException){} catch(UnauthorizedAccessException){}
        }
        internal static IEnumerable<string> Recent(int i) {
            var r=new List<string>();
            try {
                string saved=Path.Combine(Dir,i+".txt");
                if(File.Exists(saved)) r.Add(File.ReadAllText(saved));
                if(i==5) {
                    string cfg=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),"Godot","projects.cfg");
                    if(File.Exists(cfg)) r.AddRange(File.ReadLines(cfg).Where(x=>x.StartsWith("[")&&x.EndsWith("]")).Select(x=>x.Trim('[',']','"').Replace('/','\\')));
                }
            } catch(IOException){} catch(UnauthorizedAccessException){}
            return r.Where(x=>Regex.IsMatch(x,@"^[a-zA-Z]:\\") && Directory.Exists(x)).Distinct(StringComparer.OrdinalIgnoreCase);
        }
    }
}
