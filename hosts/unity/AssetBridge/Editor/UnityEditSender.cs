// Only send a reference to an existing FBX, never a scene export or editor assembly.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace AssetBridgeSuite
{
    public static class UnityEditSender
    {
        [Serializable]
        private sealed class Session
        {
            public string host = "";
            public bool online = false;
            public int unity_edit = 0;
        }

        [Serializable]
        private sealed class Ticket
        {
            public int version = 1;
            public string to;
            public string project;
            public string asset;
            public string guid;
            public string checksum;
            public double created;
        }

        [Serializable]
        private sealed class Receipt
        {
            public bool ok = false;
            public string message = "";
        }

        private static readonly Regex Id = new Regex(@"\A[0-9a-f]{32}\z");
        private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
        private static readonly byte[] BinaryMagic = Encoding.ASCII.GetBytes("Kaydara FBX Binary  \0\x1a\0");

        internal static string Label(string host)
        {
            switch (host)
            {
                case "blender": return "Blender";
                case "max": return "3ds Max";
                case "maya": return "Maya";
                default: throw new ArgumentException("请选择 Blender、3ds Max 或 Maya。");
            }
        }

        private static void RequireStatic(GameObject obj)
        {
            if (obj.GetComponentInChildren<SkinnedMeshRenderer>(true))
                throw new InvalidOperationException("选区含蒙皮网格，请改选静态模型。");
        }

        // Bind the whole asset even when the user selected one child or a mesh sub-asset.
        public static string ResolveAsset(Object selection)
        {
            if (!selection) throw new InvalidOperationException("请选择一个 FBX 或它在场景中的模型。");
            var path = AssetDatabase.GetAssetPath(selection);
            if (!(selection is Mesh) && !(selection is GameObject) && !(selection is Component))
                throw new InvalidOperationException("请选择模型或网格，不能直接发送材质、贴图或动画。");
            if (!FbxHistory.IsProjectFbx(path))
            {
                var component = selection as Component;
                var go = component ? component.gameObject : selection as GameObject;
                if (!go) throw new InvalidOperationException("所选网格没有项目内的 FBX 源文件。");
                RequireStatic(go);
                var sources = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var original = PrefabUtility.GetCorrespondingObjectFromOriginalSource(go);
                var originalPath = original ? AssetDatabase.GetAssetPath(original) : null;
                if (FbxHistory.IsProjectFbx(originalPath)) sources.Add(originalPath);
                var filters = go.GetComponentsInChildren<MeshFilter>(true);
                if (filters.Length == 0) throw new InvalidOperationException("选区没有静态网格，请选择模型根节点。");
                foreach (var filter in filters)
                {
                    var mesh = filter.sharedMesh;
                    string source = mesh ? AssetDatabase.GetAssetPath(mesh) : "";
                    if (!FbxHistory.IsProjectFbx(source))
                        throw new InvalidOperationException("选区含没有源 FBX 的网格。请直接选择 Assets 中的 FBX。");
                    sources.Add(source);
                }
                if (sources.Count != 1)
                    throw new InvalidOperationException("选区引用多个 FBX，请选择其中一个模型或直接选择源文件。");
                foreach (string source in sources) path = source;
            }

            if (!FbxHistory.IsProjectFbx(path) || !(AssetImporter.GetAtPath(path) is ModelImporter))
                throw new InvalidOperationException("仅支持本项目 Assets 下已导入的静态 FBX。");
            string canonical = AssetDatabase.GUIDToAssetPath(AssetDatabase.AssetPathToGUID(path));
            if (!string.Equals(path, canonical, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("无法确认源文件路径，请刷新项目后重试。");
            path = canonical;
            var root = AssetDatabase.LoadAssetAtPath<GameObject>(path);
            if (!root) throw new InvalidOperationException("FBX 未成功导入，请检查 Unity 的导入信息。");
            RequireStatic(root);
            if (root.GetComponentInChildren<Light>(true) || root.GetComponentInChildren<Camera>(true))
                throw new InvalidOperationException("源文件包含灯光或摄像机，请改选纯静态模型。");
            bool found = false;
            foreach (Object part in AssetDatabase.LoadAllAssetsAtPath(path))
            {
                if (part is AnimationClip)
                    throw new InvalidOperationException("这个 FBX 包含动画，已停止发送。");
                var mesh = part as Mesh;
                if (!mesh) continue;
                if (mesh.blendShapeCount != 0)
                    throw new InvalidOperationException("这个 FBX 含变形目标，已停止发送。");
                found |= mesh.vertexCount > 0;
            }
            if (!found || !root.GetComponentInChildren<MeshFilter>(true))
                throw new InvalidOperationException("没有找到可回传的静态网格。");
            return path;
        }

        private static void CheckLocalPath(string path)
        {
            if (path.StartsWith(@"\\", StringComparison.Ordinal) || path.StartsWith("//", StringComparison.Ordinal))
                throw new IOException("请选择本机的项目和文件夹。");
            for (string here = path; !string.IsNullOrEmpty(here); here = Path.GetDirectoryName(here))
            {
                if ((File.GetAttributes(here) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("目录或文件含链接，无法安全确定原始路径。");
            }
        }

        private static string CheckedSource(string asset)
        {
            foreach (string part in asset.Split('/'))
            {
                if (string.IsNullOrEmpty(part) || part.StartsWith(".", StringComparison.Ordinal) ||
                    part.EndsWith("~", StringComparison.Ordinal) || part.Equals("Editor", StringComparison.OrdinalIgnoreCase))
                    throw new IOException("请选择普通 Assets 子目录内的 FBX，避开隐藏目录、Editor 和以 ~ 结尾的目录。");
            }
            var file = Path.GetFullPath(Path.Combine(LocalProject.Root, asset));
            var assets = Path.GetFullPath(Application.dataPath) + Path.DirectorySeparatorChar;
            if (!file.StartsWith(assets, StringComparison.OrdinalIgnoreCase) || !File.Exists(file))
                throw new IOException("找不到本项目中的 FBX，请检查移动或重命名操作。");
            CheckLocalPath(file);
            CheckLocalPath(file + ".meta");
            if (!File.Exists(Path.Combine(LocalProject.Root, "ProjectSettings", "ProjectVersion.txt")))
                throw new IOException("未找到当前项目的 ProjectSettings。");
            return file;
        }

        private static string CheckedGuid(string asset, string file)
        {
            var guid = AssetDatabase.AssetPathToGUID(asset);
            if (Id.IsMatch(guid ?? ""))
                foreach (string line in File.ReadLines(file + ".meta"))
                    if (line.StartsWith("guid:", StringComparison.Ordinal))
                    {
                        if (line.Substring(5).Trim() == guid) return guid;
                        break;
                    }
            throw new IOException("磁盘上的 .meta 和 Unity 中的 GUID 不一致。请先刷新项目。");
        }

        private static string Checksum(FileStream stream)
        {
            if (stream.Length < 256) throw new IOException("FBX 不完整。");
            foreach (byte b in BinaryMagic)
                if (stream.ReadByte() != b) throw new IOException("仅支持二进制 FBX，不能回传 ASCII 文件。");
            stream.Position = 0;
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        private static string ExchangeRoot()
        {
            var configured = Environment.GetEnvironmentVariable("ASSET_BRIDGE_EXCHANGE_ROOT");
            return string.IsNullOrEmpty(configured)
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                               "AssetBridge", "ExchangeV1")
                : Path.GetFullPath(configured);
        }

        private static T ReadJson<T>(string path) where T : class
        {
            CheckLocalPath(path);
            if (new FileInfo(path).Length > 65536) throw new IOException("本机连接信息过大。");
            return JsonUtility.FromJson<T>(File.ReadAllText(path, Utf8));
        }

        private static string Receiver(string exchange, string target)
        {
            string name = Label(target);
            string sessions = Path.Combine(exchange, "Sessions");
            string receiver = null;
            bool old = false;
            if (Directory.Exists(sessions))
            {
                CheckLocalPath(sessions);
                foreach (var file in Directory.EnumerateFiles(sessions, "*.json"))
                {
                    string id = Path.GetFileNameWithoutExtension(file);
                    if (!Id.IsMatch(id)) continue;
                    Session info;
                    try
                    {
                        if (Math.Abs((DateTime.UtcNow - File.GetLastWriteTimeUtc(file)).TotalSeconds) > 15) continue;
                        info = ReadJson<Session>(file);
                    }
                    catch (IOException) { continue; }
                    catch (ArgumentException) { continue; }
                    catch (UnauthorizedAccessException) { continue; }
                    if (info == null || !info.online || info.host != target) continue;
                    if (info.unity_edit != 1) { old = true; continue; }
                    if (receiver != null)
                        throw new InvalidOperationException("检测到多个 " + name + " 接收窗口。请只保留一个连接。");
                    receiver = id;
                }
            }
            if (receiver != null) return receiver;
            throw new InvalidOperationException(old
                ? "请更新 " + name + " 的 Asset Bridge 插件，重启后重新连接。"
                : "未连接 " + name + "。请打开它的 Asset Bridge 面板，连接本机互传并开启自动接收。");
        }

        public static string Send(Object selection, string target)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isUpdating || EditorApplication.isCompiling)
                throw new InvalidOperationException("请先停止播放，等 Unity 编译和导入完成。");
            var asset = ResolveAsset(selection);
            var file = CheckedSource(asset);
            var exchange = ExchangeRoot();
            var receiver = Receiver(exchange, target);
            using (var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                var checksum = Checksum(stream);
                var request = new Ticket
                {
                    project = LocalProject.Root, asset = asset, to = receiver, checksum = checksum,
                    guid = CheckedGuid(asset, file), created = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0
                };
                var inbox = Path.Combine(exchange, "UnityEdit");
                if (Directory.Exists(inbox)) CheckLocalPath(inbox);
                var targetBox = Path.Combine(inbox, receiver);
                if (Directory.Exists(targetBox)) CheckLocalPath(targetBox);
                var folder = Path.Combine(targetBox, Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(folder);
                CheckLocalPath(folder);
                string tmp = Path.Combine(folder, "ready.pending");
                using (var writer = new StreamWriter(new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None), Utf8))
                    writer.Write(JsonUtility.ToJson(request));
                File.Move(tmp, Path.Combine(folder, "ready.json"));
                return folder;
            }
        }

        internal static bool TryResult(string folder, out bool ok, out string message)
        {
            ok = false;
            message = "";
            string path = Path.Combine(folder, "result.json");
            if (!File.Exists(path)) return false;
            var result = ReadJson<Receipt>(path);
            if (result == null || string.IsNullOrWhiteSpace(result.message))
                throw new IOException("接收端返回了无效的状态信息。");
            ok = result.ok;
            message = result.message;
            return true;
        }

        [MenuItem("Assets/Asset Bridge/发送到 Blender", false, 2050)]
        [MenuItem("GameObject/Asset Bridge/发送到 Blender", false, 41)]
        private static void Blender(MenuCommand command) { AssetBridgeWindow.Dispatch(command, "blender"); }

        [MenuItem("Assets/Asset Bridge/发送到 3ds Max", false, 2051)]
        [MenuItem("GameObject/Asset Bridge/发送到 3ds Max", false, 42)]
        private static void Max(MenuCommand command) { AssetBridgeWindow.Dispatch(command, "max"); }

        [MenuItem("Assets/Asset Bridge/发送到 Maya", false, 2052)]
        [MenuItem("GameObject/Asset Bridge/发送到 Maya", false, 43)]
        private static void Maya(MenuCommand command) { AssetBridgeWindow.Dispatch(command, "maya"); }
    }
}
