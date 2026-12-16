// 视频提取.exe：用软件自带的 Python 打开主窗口。视频和文件夹也可以直接拖到图标上。
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("视频提取")]
[assembly: AssemblyProduct("视频提取")]

static class Launcher
{
    [STAThread]
    static void Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, @"runtime\pythonw.exe");
        if (!File.Exists(python)) python = Path.Combine(root, @"runtime\Scripts\pythonw.exe");  // 用「启动.bat」装的
        string main = Path.Combine(root, @"app\main.py");
        if (!File.Exists(python) || !File.Exists(main))
        {
            Show("软件的文件不完整，请重新运行安装程序，装到原来的文件夹。\n以前的结果和模型都会保留。");
            return;
        }
        StringBuilder line = new StringBuilder(Quote(main));
        foreach (string arg in args) line.Append(' ').Append(Quote(arg));
        ProcessStartInfo info = new ProcessStartInfo(python, line.ToString());
        info.UseShellExecute = false;
        info.WorkingDirectory = root;
        // 电脑上另外装的 Python 不能影响软件
        info.EnvironmentVariables.Remove("PYTHONHOME");
        info.EnvironmentVariables.Remove("PYTHONPATH");
        info.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        try
        {
            using (Process process = Process.Start(info))
                if (process.WaitForExit(5000) && process.ExitCode != 0)
                    Show("软件没有打开。请重新运行安装程序，装到原来的文件夹。\n以前的结果和模型都会保留。");
        }
        catch (Exception e)
        {
            Show("软件没有打开：" + e.Message);
        }
    }

    static string Quote(string text)
    {
        return "\"" + text + (text.EndsWith("\\") ? "\\" : "") + "\"";
    }

    static void Show(string text)
    {
        MessageBox.Show(text, "视频提取", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }
}
