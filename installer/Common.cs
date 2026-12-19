// Dipakai bersama oleh peluncur (Launcher.cs) dan installer (Setup.cs).
// Ditulis untuk C# 5 karena dibangun dengan csc.exe bawaan Windows.
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using Microsoft.Win32;

static class Common
{
    public const string Name = "Ruang Router";
    public const string Exe = "Ruang Router.exe";
    public const string MutexName = @"Local\RuangRouter.Jalan";
    public const string OpenEvent = @"Local\RuangRouter.Buka";
    public const string QuitEvent = @"Local\RuangRouter.Keluar";
    public const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RuangRouter";
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string RunValue = "RuangRouter";

    // Semua yang dipasang. Pencopotan dan pembaruan hanya menyentuh nama-nama ini.
    public static readonly string[] Folders = { "app", "python" };
    public static readonly string[] Files = { Exe, "LISENSI-PYTHON.txt" };

    public static string Home
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Name); }
    }
    public static string StartMenuLink
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Name + ".lnk"); }
    }
    public static string DesktopLink
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Name + ".lnk"); }
    }

    public static bool IsInstalled(string dir)
    {
        return File.Exists(Path.Combine(dir, Exe)) && Directory.Exists(Path.Combine(dir, "python"));
    }

    public static bool AutoStart
    {
        get { using (RegistryKey k = Registry.CurrentUser.OpenSubKey(RunKey)) return k != null && k.GetValue(RunValue) != null; }
    }
    public static void SetAutoStart(string exe)
    {
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(RunKey))
        {
            if (exe == null) k.DeleteValue(RunValue, false);
            else k.SetValue(RunValue, "\"" + exe + "\" /diam");
        }
    }

    public static bool Signal(string name)
    {
        EventWaitHandle h;
        if (!EventWaitHandle.TryOpenExisting(name, out h)) return false;
        using (h) return h.Set();
    }

    // Meminta aplikasi yang sedang berjalan berhenti, lalu menunggu sampai benar-benar selesai.
    public static bool StopRunning()
    {
        for (int i = 0; i < 60; i++)
        {
            Mutex m;
            if (!Mutex.TryOpenExisting(MutexName, out m)) return true;
            m.Dispose();
            Signal(QuitEvent);
            Thread.Sleep(250);
        }
        return false;
    }

    // Antivirus atau proses yang baru berhenti kadang masih menahan file sebentar.
    public static void Retry(Action action)
    {
        for (int i = 0; ; i++)
        {
            try { action(); return; }
            catch (Exception e)
            {
                if (i >= 20 || !(e is IOException || e is UnauthorizedAccessException)) throw;
                Thread.Sleep(250);
            }
        }
    }

    public static void Remove(string dir, string name)
    {
        string path = Path.Combine(dir, name);
        Retry(delegate
        {
            if (Directory.Exists(path)) Directory.Delete(path, true);
            else if (File.Exists(path)) File.Delete(path);
        });
    }

    public static void Open(string target)
    {
        Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
    }
}
