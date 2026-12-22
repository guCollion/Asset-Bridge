// Asset Bridge · Unity Editor companion. No importer settings are changed.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace AssetBridgeSuite
{
    [InitializeOnLoad]
    internal static class LocalProject
    {
        [Serializable]
        private class Marker
        {
            public string project;
            public int pid;
            public bool online;
        }

        internal static readonly string Root = Directory.GetParent(Application.dataPath).FullName;
        private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
        private static readonly string Folder = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AssetBridge", "Suite", "Unity");
        private static readonly string MarkerName = ProjectKey(Root) + ".json";
        private static readonly int Pid = CurrentProcessId();
        internal static bool Published { get; private set; }
        private static double next;
        private static bool quitting;

        static LocalProject()
        {
            if (Application.isBatchMode || AssetDatabase.IsAssetImportWorkerProcess()) return;
            EditorApplication.update += Tick;
            EditorApplication.quitting += OnQuit;
        }

        private static int CurrentProcessId()
        {
            using (var process = System.Diagnostics.Process.GetCurrentProcess()) return process.Id;
        }

        private static string ProjectKey(string root)
        {
            using (var sha = SHA256.Create())
            {
                var bytes = sha.ComputeHash(Utf8.GetBytes(root.Replace('\\', '/').ToUpperInvariant()));
                return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
            }
        }

        private static void Tick()
        {
            double now = EditorApplication.timeSinceStartup;
            if (quitting || now < next) return;
            next = now + 5;
            Published = Publish(Folder, true);
        }

        private static void OnQuit()
        {
            quitting = true;
            Publish(Folder, false);
        }

        // The temporary file is intentionally not *.json. Readers only see complete markers.
        internal static bool Publish(string directory, bool online)
        {
            try
            {
                Directory.CreateDirectory(directory);
                string output = Path.Combine(directory, MarkerName);
                string pending = output + "." + Pid + ".pending";
                var marker = new Marker { project = Root, pid = Pid, online = online };
                File.WriteAllText(pending, JsonUtility.ToJson(marker), Utf8);
                if (File.Exists(output)) File.Replace(pending, output, null);
                else File.Move(pending, output);
                return true;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (NotSupportedException) { return false; }
            catch (System.Security.SecurityException) { return false; }
        }
    }

    // SessionState survives script recompilation and expires when this editor closes.
    internal sealed class FbxHistory : AssetPostprocessor
    {
        private const string Key = "AssetBridgeSuite.FbxHistory.1";
        private const int Limit = 12;
        internal static event Action Changed;

        internal static string[] Recent
        {
            get { return SessionState.GetString(Key, "").Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries); }
        }

        internal static bool IsProjectFbx(string path)
        {
            return !string.IsNullOrEmpty(path)
                && path.StartsWith("Assets/", StringComparison.Ordinal)
                && path.EndsWith(".fbx", StringComparison.OrdinalIgnoreCase)
                && !path.Contains("/../") && !path.Contains("\\") && !path.Contains("\n");
        }

        private static void OnPostprocessAllAssets(string[] imported, string[] deleted,
                                                    string[] moved, string[] movedFrom)
        {
            if (!(Array.Exists(imported, IsProjectFbx) || Array.Exists(deleted, IsProjectFbx)
                || Array.Exists(moved, IsProjectFbx) || Array.Exists(movedFrom, IsProjectFbx))) return;

            var paths = new System.Collections.Generic.List<string>(Recent);
            foreach (var oldPath in deleted) paths.Remove(oldPath);
            foreach (var oldPath in movedFrom) paths.Remove(oldPath);
            foreach (var batch in new[] { moved, imported })
            {
                foreach (string path in batch)
                {
                    if (!IsProjectFbx(path)) continue;
                    paths.Remove(path);
                    paths.Insert(0, path);
                    if (paths.Count > Limit) paths.RemoveAt(Limit);
                }
            }
            SessionState.SetString(Key, string.Join("\n", paths));
            Changed?.Invoke();
        }
    }

    public sealed class AssetBridgeWindow : EditorWindow
    {
        private Vector2 scroll;
        private string message;
        private bool published;
        [SerializeField] private string pending;
        [SerializeField] private string pendingTarget;
        [SerializeField] private double started;
        [SerializeField] private string feedback;
        [SerializeField] private MessageType level;
        private string source;
        private bool valid;

        [MenuItem("Tools/Asset Bridge")]
        public static void Open()
        {
            var window = GetWindow<AssetBridgeWindow>();
            window.titleContent = new GUIContent("Asset Bridge");
            window.minSize = new Vector2(370, 410);
            window.Show();
        }

        internal static void Dispatch(MenuCommand cmd, string target)
        {
            var selected = cmd != null && cmd.context is GameObject ? cmd.context : Selection.activeObject;
            Open();
            GetWindow<AssetBridgeWindow>().Send(selected, target);
        }

        private void OnEnable()
        {
            FbxHistory.Changed += Repaint;
            EditorApplication.delayCall += OnSelectionChange;
        }
        private void OnDisable()
        {
            FbxHistory.Changed -= Repaint;
            EditorApplication.delayCall -= OnSelectionChange;
        }

        private void OnSelectionChange()
        {
            try
            {
                if (Selection.objects.Length > 1) throw new InvalidOperationException("请一次只选择一个模型。");
                source = UnityEditSender.ResolveAsset(Selection.activeObject);
                valid = true;
            }
            catch (Exception e) { valid = false; source = e.Message; }
            Repaint();
        }

        private void Send(UnityEngine.Object selected, string target)
        {
            try
            {
                if (Selection.objects.Length > 1) throw new InvalidOperationException("请一次只选择一个模型。");
                if (!string.IsNullOrEmpty(pending)) throw new InvalidOperationException("仍在等待上次发送的结果，暂不重复发送。");
                pending = UnityEditSender.Send(selected, target);
                pendingTarget = UnityEditSender.Label(target);
                started = EditorApplication.timeSinceStartup;
                feedback = "等待 " + pendingTarget + " 接收源 FBX…";
                level = MessageType.Info;
            }
            catch (Exception e) { feedback = e.Message; level = MessageType.Warning; }
            Repaint();
        }

        private void Poll()
        {
            if (string.IsNullOrEmpty(pending)) return;
            try
            {
                if (UnityEditSender.TryResult(pending, out bool ok, out string result))
                {
                    feedback = pendingTarget + " · " + result;
                    level = ok ? MessageType.Info : MessageType.Warning;
                    pending = null;
                }
                else if (EditorApplication.timeSinceStartup - started >= 300)
                {
                    pending = null;
                    feedback = "5 分钟未收到回执。请先检查建模软件中是否已接收，再决定是否重发。";
                    level = MessageType.Warning;
                }
                else if (EditorApplication.timeSinceStartup - started >= 60 && level != MessageType.Warning)
                {
                    feedback = "仍在等待 " + pendingTarget + "。请确认已连接、未暂停接收，并退出编辑模式。";
                    level = MessageType.Warning;
                }
                else return;
            }
            catch (Exception e)
            {
                feedback = "读取回执失败，请先检查建模软件。 " + e.Message;
                level = MessageType.Warning;
                pending = null;
            }
            Repaint();
        }

        private void OnInspectorUpdate()
        {
            Poll();
            if (published == LocalProject.Published) return;
            published = LocalProject.Published;
            Repaint();
        }

        private void OnGUI()
        {
            GUILayout.Space(10);
            EditorGUILayout.BeginHorizontal();
            GUILayout.Space(9);
            EditorGUILayout.BeginVertical();
            scroll = EditorGUILayout.BeginScrollView(scroll);
            EditorGUILayout.LabelField("Unity   /   FBX", EditorStyles.boldLabel);
            EditorGUILayout.LabelField("当前项目  ·  " + Path.GetFileName(LocalProject.Root));
            EditorGUILayout.SelectableLabel(LocalProject.Root, EditorStyles.textField,
                GUILayout.Height(EditorGUIUtility.singleLineHeight + 3));
            EditorGUILayout.LabelField(LocalProject.Published ? "本机项目在线" : "仍可在建模软件中手动选择 Assets 目录。",
                EditorStyles.miniLabel);
            GUILayout.Space(8);
            EditorGUILayout.LabelField("发送到建模软件", EditorStyles.boldLabel);
            EditorGUILayout.LabelField(source ?? "在项目或层级窗口选择一个模型。", EditorStyles.wordWrappedLabel);
            EditorGUILayout.LabelField("发送整个源 FBX，不包含场景中的位置或材质覆盖。同步后，所有引用都会更新。",
                EditorStyles.wordWrappedMiniLabel);
            using (new EditorGUI.DisabledScope(!valid || !string.IsNullOrEmpty(pending) ||
                EditorApplication.isCompiling || EditorApplication.isUpdating || EditorApplication.isPlayingOrWillChangePlaymode))
            {
                EditorGUILayout.BeginHorizontal();
                if (GUILayout.Button("Blender", GUILayout.Height(30))) Send(Selection.activeObject, "blender");
                if (GUILayout.Button("3ds Max", GUILayout.Height(30))) Send(Selection.activeObject, "max");
                if (GUILayout.Button("Maya", GUILayout.Height(30))) Send(Selection.activeObject, "maya");
                EditorGUILayout.EndHorizontal();
            }
            if (!string.IsNullOrEmpty(feedback)) EditorGUILayout.HelpBox(feedback, level);
            GUILayout.Space(10);

            using (new EditorGUI.DisabledScope(EditorApplication.isCompiling ||
                EditorApplication.isUpdating || EditorApplication.isPlayingOrWillChangePlaymode))
            {
                EditorGUILayout.BeginHorizontal();
                if (GUILayout.Button("定位 FBX…", GUILayout.Height(26))) ChooseFbx();
                if (GUILayout.Button("刷新项目资源", GUILayout.Height(26)))
                {
                    AssetDatabase.Refresh();
                    message = "已请求 Unity 检查项目资源变化。";
                }
                EditorGUILayout.EndHorizontal();
            }
            if (!string.IsNullOrEmpty(message))
                EditorGUILayout.LabelField(message, EditorStyles.wordWrappedMiniLabel);
            GUILayout.Space(8);
            EditorGUILayout.LabelField("本次打开后导入的 FBX", EditorStyles.boldLabel);
            string[] paths = FbxHistory.Recent;
            if (paths.Length == 0)
                EditorGUILayout.LabelField("还没有导入记录。发送模型后切回 Unity 查看。", EditorStyles.wordWrappedLabel);
            foreach (var path in paths)
            {
                EditorGUILayout.BeginHorizontal(EditorStyles.helpBox);
                EditorGUILayout.BeginVertical();
                EditorGUILayout.LabelField(new GUIContent(Path.GetFileName(path), path), EditorStyles.boldLabel);
                EditorGUILayout.LabelField(Path.GetDirectoryName(path).Replace('\\', '/'), EditorStyles.miniLabel);
                EditorGUILayout.EndVertical();
                if (GUILayout.Button("定位", GUILayout.Width(52), GUILayout.Height(32))) Locate(path);
                EditorGUILayout.EndHorizontal();
            }
            EditorGUILayout.EndScrollView();
            EditorGUILayout.EndVertical();
            GUILayout.Space(9);
            EditorGUILayout.EndHorizontal();
        }

        private void ChooseFbx()
        {
            string selected = EditorUtility.OpenFilePanel("选择当前项目中的 FBX", Application.dataPath, "fbx");
            if (!string.IsNullOrEmpty(selected)) Locate(FileUtil.GetProjectRelativePath(selected));
        }

        internal void Locate(string path)
        {
            if (!FbxHistory.IsProjectFbx(path))
            {
                message = "请选择本项目 Assets 目录中的 FBX。";
                return;
            }
            var model = AssetDatabase.LoadMainAssetAtPath(path);
            if (model == null)
            {
                message = "模型尚未导入或已移走，请刷新后重试。";
                return;
            }
            message = path;
            Selection.activeObject = model;
            EditorGUIUtility.PingObject(model);
        }
    }
}
