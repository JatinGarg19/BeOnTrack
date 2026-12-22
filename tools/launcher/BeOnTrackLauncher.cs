// BeOnTrack.exe - double-click launcher for the Docker setup.
// It runs "Start BeOnTrack.bat", which holds all the start logic, in a visible window.
// Build with scripts\build_exe.ps1; that script also fills in ProjectDir below.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("BeOnTrack")]
[assembly: AssemblyProduct("BeOnTrack")]
[assembly: AssemblyDescription("Starts BeOnTrack with Docker")]
[assembly: AssemblyVersion("1.0.0.0")]

static class BeOnTrackLauncher
{
    const string StartScript = "Start BeOnTrack.bat";

    // Replaced at build time with the project folder, so a copy of the .exe
    // elsewhere (for example on the desktop) still finds the project.
    const string ProjectDir = @"__PROJECT_DIR__";

    [STAThread]
    static int Main()
    {
        string exeDir = AppDomain.CurrentDomain.BaseDirectory;
        string dir = null;
        foreach (string candidate in new[] { exeDir, ProjectDir })
        {
            if (!string.IsNullOrEmpty(candidate) && File.Exists(Path.Combine(candidate, StartScript)))
            {
                dir = candidate;
                break;
            }
        }

        if (dir == null)
        {
            MessageBox.Show(
                "Could not find \"" + StartScript + "\".\n\nPut BeOnTrack.exe in the BeOnTrack project folder, " +
                "or rebuild it there with scripts\\build_exe.ps1.",
                "BeOnTrack", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        var psi = new ProcessStartInfo
        {
            FileName = Path.Combine(Environment.SystemDirectory, "cmd.exe"),
            Arguments = "/c \"\"" + Path.Combine(dir, StartScript) + "\"\"",
            WorkingDirectory = dir,
            UseShellExecute = true,
        };
        try
        {
            Process.Start(psi);
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("Could not start BeOnTrack:\n\n" + e.Message, "BeOnTrack",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
