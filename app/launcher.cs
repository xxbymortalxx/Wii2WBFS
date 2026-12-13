using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

internal static class Launcher
{
    private const string AppUserModelId = "Wii2WBFS.Converter.1";
    private const string DefaultPythonW = @"C:\Users\PCbiel\AppData\Local\Python\bin\pythonw.exe";
    private const string FallbackRoot = @"C:\Users\PCbiel\.gemini\antigravity\scratch\Wii2WBFS";

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SetCurrentProcessExplicitAppUserModelID(string appID);

    private static string ResolvePythonW()
    {
        if (File.Exists(DefaultPythonW))
            return DefaultPythonW;

        string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string localPythonBin = Path.Combine(localAppData, "Python", "bin", "pythonw.exe");
        if (File.Exists(localPythonBin))
            return localPythonBin;

        string programsPython = Path.Combine(localAppData, "Programs", "Python");
        if (Directory.Exists(programsPython))
        {
            foreach (string dir in Directory.GetDirectories(programsPython, "Python*"))
            {
                string candidate = Path.Combine(dir, "pythonw.exe");
                if (File.Exists(candidate))
                    return candidate;
            }
        }

        string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        foreach (string entry in pathEnv.Split(Path.PathSeparator))
        {
            if (string.IsNullOrWhiteSpace(entry))
                continue;
            if (entry.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0)
                continue;
            string candidate = Path.Combine(entry.Trim(), "pythonw.exe");
            if (File.Exists(candidate))
                return candidate;
        }

        return "pythonw.exe";
    }

    private static string QuoteArg(string arg)
    {
        if (string.IsNullOrEmpty(arg))
            return "\"\"";
        var sb = new StringBuilder();
        sb.Append('"');
        int backslashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\')
            {
                backslashes++;
            }
            else if (c == '"')
            {
                sb.Append('\\', backslashes * 2 + 1);
                sb.Append('"');
                backslashes = 0;
            }
            else
            {
                if (backslashes > 0)
                {
                    sb.Append('\\', backslashes);
                    backslashes = 0;
                }
                sb.Append(c);
            }
        }
        if (backslashes > 0)
            sb.Append('\\', backslashes * 2);
        sb.Append('"');
        return sb.ToString();
    }

    [STAThread]
    private static void Main(string[] args)
    {
        try
        {
            SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
        }
        catch
        {
            // Best-effort taskbar grouping on older/restricted hosts
        }

        string exeDir = AppDomain.CurrentDomain.BaseDirectory;
        string appScript = Path.Combine(exeDir, "app", "main.py");
        string workDir = exeDir;

        if (!File.Exists(appScript))
        {
            appScript = Path.Combine(FallbackRoot, "app", "main.py");
            workDir = FallbackRoot;
        }

        if (!File.Exists(appScript))
        {
            MessageBox.Show(
                "Could not locate app\\main.py.\nExpected at: " + appScript,
                "Wii2WBFS",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return;
        }

        string pythonW = ResolvePythonW();

        var sb = new StringBuilder();
        sb.Append(QuoteArg(appScript));
        foreach (string arg in args)
        {
            sb.Append(' ').Append(QuoteArg(arg));
        }

        var psi = new ProcessStartInfo
        {
            FileName = pythonW,
            Arguments = sb.ToString(),
            WorkingDirectory = workDir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };

        try
        {
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Failed to launch Wii2WBFS:\n" + ex.Message,
                "Wii2WBFS",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
        }
    }
}
