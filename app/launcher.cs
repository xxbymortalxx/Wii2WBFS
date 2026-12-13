using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class Launcher
{
    private const string DefaultPythonW = @"C:\Users\PCbiel\AppData\Local\Python\bin\pythonw.exe";
    private const string FallbackRoot = @"C:\Users\PCbiel\.gemini\antigravity\scratch\Wii2WBFS";

    [STAThread]
    private static void Main(string[] args)
    {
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

        string pythonW = File.Exists(DefaultPythonW) ? DefaultPythonW : "pythonw.exe";

        var sb = new StringBuilder();
        sb.Append('"').Append(appScript).Append('"');
        foreach (string arg in args)
        {
            sb.Append(" \"").Append(arg.Replace("\"", "\\\"")).Append('"');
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
