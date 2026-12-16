// 安装程序和 卸载.exe 用的是同一份代码：带着 payload.zip 的是安装程序，没带的是卸载程序。
// 只装给当前用户，不需要管理员权限。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("视频提取 安装程序")]
[assembly: AssemblyProduct("视频提取")]

class UserError : Exception
{
    public UserError(string message) : base(message) { }
}

static class Program
{
    public const string Name = "视频提取", Exe = "视频提取.exe", Uninstaller = "卸载.exe", Temporary = "安装中";
    public const string AppId = "4563599.VideoExtract", Running = "VideoExtractRunning";
    public const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoExtract";

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        bool quiet = Array.IndexOf(args, "/quiet") >= 0;
        string folder = null;
        foreach (string arg in args)
            if (arg.StartsWith("/dir=")) folder = arg.Substring(5);
        try
        {
            if (Assembly.GetExecutingAssembly().GetManifestResourceInfo("payload.zip") == null)
                return Uninstall.Start(folder, quiet);
            if (quiet) Install.Run(folder ?? Install.Suggest(), false, delegate { });
            else Application.Run(new SetupWindow(folder ?? Install.Suggest()));
            return 0;
        }
        catch (Exception e)
        {
            if (!quiet) MessageBox.Show(Explain(e), Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    public static string Explain(Exception e)
    {
        if (e is UserError) return e.Message;
        if (e is UnauthorizedAccessException) return "没有权限写入这个文件夹。请换一个，比如 D:\\视频提取。";
        return "没有完成：" + e.Message;
    }

    public static void CheckClosed()
    {
        Mutex mutex;
        if (!Mutex.TryOpenExisting(Running, out mutex)) return;
        mutex.Dispose();
        throw new UserError("「视频提取」正在运行，请先关闭它。");
    }

    public static string StartMenu
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Name + ".lnk"); }
    }

    public static string Desktop
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Name + ".lnk"); }
    }

    /// 刚关闭的软件可能还占着文件，多试几次。
    public static void Retry(Action action)
    {
        for (int i = 0; ; i++)
        {
            try { action(); return; }
            catch (IOException) { if (i == 10) throw; }
            catch (UnauthorizedAccessException) { if (i == 10) throw; }
            Thread.Sleep(300);
        }
    }

    public static void Remove(string path)
    {
        if (Directory.Exists(path)) Retry(delegate { if (Directory.Exists(path)) Directory.Delete(path, true); });
        else if (File.Exists(path)) Retry(delegate { File.Delete(path); });
    }
}

static class Install
{
    const long Models = 1400L << 20, Spare = 300L << 20;

    /// 装过就用原来的文件夹；没装过就选剩余空间最大的硬盘。
    public static string Suggest()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Program.Key))
        {
            string old = key == null ? null : key.GetValue("InstallLocation") as string;
            if (old != null && Directory.Exists(old)) return old;
        }
        string system = Path.GetPathRoot(Environment.SystemDirectory);
        DriveInfo best = null;
        foreach (DriveInfo drive in DriveInfo.GetDrives())
            if (drive.DriveType == DriveType.Fixed && drive.IsReady
                && (best == null || drive.AvailableFreeSpace > best.AvailableFreeSpace)) best = drive;
        string folder = best == null || string.Equals(best.Name, system, StringComparison.OrdinalIgnoreCase)
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Program.Name)
            : Path.Combine(best.Name, Program.Name);
        return Directory.Exists(Path.Combine(folder, ".git")) ? folder + "软件" : folder;
    }

    /// 不能装到这个文件夹的原因；可以装就返回 null。
    static string Problem(string folder, long size)
    {
        if (folder.Length < 4) return "请不要直接装在硬盘的根目录，选一个文件夹，比如 D:\\视频提取。";
        if (folder.Length > 90) return "文件夹的路径太长了，请换一个短一点的。";
        if (Directory.Exists(Path.Combine(folder, ".git"))) return "这里放的是软件的源代码，请换一个文件夹。";
        bool ours = File.Exists(Path.Combine(folder, @"app\version.json"));
        foreach (string name in new[] { "app", "runtime", "models" })
            if (!ours && Directory.Exists(Path.Combine(folder, name)))
                return "这个文件夹里已经有别的软件的文件，请换一个空文件夹。";
        long need = size + Spare + (File.Exists(Path.Combine(folder, @"models\sense_voice.int8.onnx")) ? 0 : Models);
        if (new DriveInfo(Path.GetPathRoot(folder)).AvailableFreeSpace < need)
            return string.Format("硬盘空间不够，需要 {0:0.0} GB。请换一个硬盘。", need / 1073741824.0);
        return null;
    }

    public static void Run(string folder, bool desktop, Action<double> progress)
    {
        folder = folder.Trim();
        if (folder.Length < 4 || folder[1] != ':' || folder[2] != '\\')
            throw new UserError("请选择本机硬盘上的一个文件夹，比如 D:\\视频提取。");
        folder = Path.GetFullPath(folder + "\\").TrimEnd('\\');
        Program.CheckClosed();
        using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (ZipArchive payload = new ZipArchive(stream))
        {
            long size = 0, done = 0;
            foreach (ZipArchiveEntry entry in payload.Entries) size += entry.Length;
            string problem = Problem(folder, size);
            if (problem != null) throw new UserError(problem);

            string temporary = Path.Combine(folder, Program.Temporary), fresh = Path.Combine(temporary, "新");
            Program.Remove(temporary);
            try
            {
                foreach (ZipArchiveEntry entry in payload.Entries)
                {
                    string path = Path.Combine(fresh, entry.FullName.Replace('/', '\\'));
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    entry.ExtractToFile(path);
                    done += entry.Length;
                    progress((double)done / size);
                }
                Swap(folder, fresh, Path.Combine(temporary, "旧"));
            }
            finally
            {
                try { Program.Remove(temporary); } catch (Exception) { }  // 留下一点临时文件不影响使用
            }
            foreach (string name in new[] { "启动.bat", "安装.bat", "python", @"tools\uv.exe", @"tools\uvw.exe", @"tools\uvx.exe", @"tools\uv.zip" })  // 以前用 .bat 装的，现在用不到了
                Program.Remove(Path.Combine(folder, name));
            string exe = Path.Combine(folder, Program.Exe);
            Shortcut.Save(Program.StartMenu, exe);
            if (desktop) Shortcut.Save(Program.Desktop, exe);
            Register(folder, size);
        }
    }

    /// 全部解压好了才替换；中途失败就换回原来的，不会留下半个软件。
    static void Swap(string folder, string fresh, string old)
    {
        string[] names = { "runtime", "app", Program.Exe, Program.Uninstaller };
        Directory.CreateDirectory(old);
        List<string> moved = new List<string>();
        try
        {
            foreach (string name in names)
            {
                string now = Path.Combine(folder, name);
                if (Directory.Exists(now) || File.Exists(now)) Program.Retry(delegate { Directory.Move(now, Path.Combine(old, name)); });
                moved.Add(name);
                Program.Retry(delegate { Directory.Move(Path.Combine(fresh, name), now); });
            }
        }
        catch (Exception)
        {
            foreach (string name in moved)
            {
                string now = Path.Combine(folder, name), before = Path.Combine(old, name);
                Program.Remove(now);
                if (Directory.Exists(before) || File.Exists(before)) Directory.Move(before, now);
            }
            throw;
        }
    }

    static void Register(string folder, long size)
    {
        string uninstaller = "\"" + Path.Combine(folder, Program.Uninstaller) + "\"";
        using (RegistryKey key = Registry.CurrentUser.CreateSubKey(Program.Key))
        {
            key.SetValue("DisplayName", Program.Name);
            key.SetValue("DisplayVersion", FileVersionInfo.GetVersionInfo(Application.ExecutablePath).ProductVersion);
            key.SetValue("DisplayIcon", Path.Combine(folder, Program.Exe));
            key.SetValue("Publisher", "4563599");
            key.SetValue("URLInfoAbout", "https://github.com/4563599/video");
            key.SetValue("InstallLocation", folder);
            key.SetValue("UninstallString", uninstaller);
            key.SetValue("QuietUninstallString", uninstaller + " /quiet");
            key.SetValue("EstimatedSize", (int)((size + Models) / 1024), RegistryValueKind.DWord);
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
    }
}

static class Uninstall
{
    /// 正在运行的程序删不掉自己，所以先复制到临时文件夹，再由那一份来卸载。
    public static int Start(string folder, bool quiet)
    {
        if (folder == null)
        {
            string here = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string copy = Path.Combine(Path.GetTempPath(), "video-extract-uninstall.exe");
            File.Copy(Application.ExecutablePath, copy, true);
            Process.Start(copy, "\"/dir=" + here + "\"" + (quiet ? " /quiet" : ""));
            return 0;
        }
        if (!File.Exists(Path.Combine(folder, @"app\version.json")) || !File.Exists(Path.Combine(folder, Program.Uninstaller))
            || Directory.Exists(Path.Combine(folder, ".git")))
            throw new UserError("这个文件夹里没有找到安装好的「视频提取」。");
        if (!quiet && MessageBox.Show("确定卸载「视频提取」吗？\n\n下载的模型会一起删除，提取好的结果会保留。", Program.Name,
                MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return 0;
        Program.CheckClosed();

        foreach (string link in new[] { Program.StartMenu, Program.Desktop })
            if (Shortcut.PointsInto(link, folder)) Program.Remove(link);
        // app 留到最后删：中途失败时还能认出这个文件夹，可以再卸载一次
        foreach (string name in new[] { "models", "runtime", Program.Temporary, "设置.json", "错误日志.txt", Program.Exe, "app", Program.Uninstaller })
            Program.Remove(Path.Combine(folder, name));
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Program.Key))
            if (key != null && string.Equals(key.GetValue("InstallLocation") as string, folder, StringComparison.OrdinalIgnoreCase))
                Registry.CurrentUser.DeleteSubKey(Program.Key, false);

        string results = Path.Combine(folder, "结果");
        if (Directory.Exists(results) && Directory.GetFileSystemEntries(results).Length == 0) Directory.Delete(results);
        bool kept = Directory.Exists(results);
        if (Directory.GetFileSystemEntries(folder).Length == 0) Directory.Delete(folder);
        if (!quiet) MessageBox.Show("已经卸载。" + (kept ? "\n\n提取好的结果还在：\n" + results : ""), Program.Name,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
        return 0;
    }
}

class SetupWindow : Form
{
    readonly TextBox folder = new TextBox();
    readonly Button browse = new Button(), action = new Button();
    readonly CheckBox desktop = new CheckBox();
    readonly Label title = new Label(), note = new Label();
    readonly ProgressBar bar = new ProgressBar();
    bool busy, finished;

    public SetupWindow(string suggested)
    {
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Microsoft YaHei UI", 9.5f);
        Text = "安装「视频提取」";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(540, 262);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;

        title.SetBounds(24, 20, 492, 32);
        title.Font = new Font(Font.FontFamily, 14f);
        title.Text = "安装到哪里？";
        folder.SetBounds(24, 66, 388, 28);
        folder.Text = suggested;
        browse.SetBounds(422, 64, 94, 30);
        browse.Text = "浏览…";
        browse.Click += Browse;
        desktop.SetBounds(24, 104, 492, 26);
        desktop.Text = "在桌面创建图标";
        desktop.Checked = true;
        note.SetBounds(24, 138, 492, 56);
        note.ForeColor = Color.FromArgb(90, 100, 112);
        note.Text = "需要约 2 GB 空间。第一次打开时会下载识别模型（约 1.4 GB）。\n以前用过的，请选原来的文件夹：结果会保留，模型也不用重新下载。";
        bar.SetBounds(24, 215, 372, 18);
        bar.Maximum = 1000;
        bar.Visible = false;
        action.SetBounds(406, 206, 110, 36);
        action.Text = "安装";
        action.Click += delegate { if (finished) Open(); else Begin(); };
        AcceptButton = action;
        Controls.AddRange(new Control[] { folder, browse, desktop, title, note, bar, action });
        ResumeLayout(false);
        PerformLayout();
        FormClosing += delegate(object sender, FormClosingEventArgs e) { e.Cancel = busy; };
        Shown += delegate { action.Focus(); };
    }

    void Browse(object sender, EventArgs e)
    {
        using (FolderBrowserDialog dialog = new FolderBrowserDialog())
        {
            dialog.Description = "选择安装位置";
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            string path = dialog.SelectedPath;
            // 选的是原来的软件文件夹就直接用，其他情况在里面新建一个
            bool ours = File.Exists(Path.Combine(path, @"app\version.json")) || Path.GetFileName(path) == Program.Name;
            folder.Text = ours ? path : Path.Combine(path, Program.Name);
        }
    }

    void Begin()
    {
        SetBusy(true);
        string path = folder.Text;
        bool link = desktop.Checked;
        Thread thread = new Thread(delegate()
        {
            int shown = -1;
            Exception error = null;
            try
            {
                Install.Run(path, link, delegate(double value)
                {
                    int now = (int)(value * 1000);
                    if (now == shown) return;
                    shown = now;
                    BeginInvoke((Action)delegate { bar.Value = now; });
                });
            }
            catch (Exception e) { error = e; }
            BeginInvoke((Action)delegate { End(error); });
        });
        thread.IsBackground = true;
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }

    void SetBusy(bool on)
    {
        busy = on;
        bar.Visible = on;
        bar.Value = 0;
        folder.Enabled = browse.Enabled = desktop.Enabled = action.Enabled = !on;
        title.Text = on ? "正在安装…" : "安装到哪里？";
    }

    void End(Exception error)
    {
        SetBusy(false);
        if (error != null)
        {
            MessageBox.Show(this, Program.Explain(error), Program.Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        finished = true;
        title.Text = "安装好了";
        folder.Enabled = browse.Enabled = desktop.Enabled = false;
        note.Text = "以后从" + (desktop.Checked ? "桌面或" : "") + "开始菜单打开「视频提取」。";
        action.Text = "打开软件";
        action.Focus();
    }

    void Open()
    {
        Process.Start(Path.Combine(folder.Text.Trim(), Program.Exe));
        Close();
    }
}

/// 快捷方式。带上软件标识，固定到任务栏后才会和打开的窗口合在一起。
static class Shortcut
{
    public static void Save(string path, string exe)
    {
        IShellLinkW link = (IShellLinkW)new ShellLink();
        link.SetPath(exe);
        link.SetWorkingDirectory(Path.GetDirectoryName(exe));
        link.SetDescription("把视频里讲的话和画面整理成图文笔记");
        PropertyKey key = new PropertyKey { Id = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Number = 5 };
        PropVariant value = new PropVariant { Type = 31, Pointer = Marshal.StringToCoTaskMemUni(Program.AppId) };
        IPropertyStore store = (IPropertyStore)link;
        store.SetValue(ref key, ref value);
        store.Commit();
        Marshal.FreeCoTaskMem(value.Pointer);
        ((IPersistFile)link).Save(path, true);
    }

    public static bool PointsInto(string path, string folder)
    {
        if (!File.Exists(path)) return false;
        IShellLinkW link = (IShellLinkW)new ShellLink();
        ((IPersistFile)link).Load(path, 0);
        StringBuilder target = new StringBuilder(1024);
        link.GetPath(target, target.Capacity, IntPtr.Zero, 0);
        return target.ToString().StartsWith(folder + "\\", StringComparison.OrdinalIgnoreCase);
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int size, IntPtr data, uint flags);
        void GetIDList(out IntPtr list);
        void SetIDList(IntPtr list);
        void GetDescription(IntPtr text, int size);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetWorkingDirectory(IntPtr text, int size);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetArguments(IntPtr text, int size);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetHotkey(out short key);
        void SetHotkey(short key);
        void GetShowCmd(out int command);
        void SetShowCmd(int command);
        void GetIconLocation(IntPtr text, int size, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string text, int index);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string text, uint reserved);
        void Resolve(IntPtr window, uint flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string text);
    }

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
    interface IPropertyStore
    {
        void GetCount(out uint count);
        void GetAt(uint index, out PropertyKey key);
        void GetValue(ref PropertyKey key, out PropVariant value);
        void SetValue(ref PropertyKey key, ref PropVariant value);
        void Commit();
    }

    [StructLayout(LayoutKind.Sequential)]
    struct PropertyKey { public Guid Id; public uint Number; }

    [StructLayout(LayoutKind.Sequential)]
    struct PropVariant { public ushort Type, A, B, C; public IntPtr Pointer, Rest; }
}
