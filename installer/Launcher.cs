// Peluncur: menjalankan server Python tanpa jendela dan menaruh ikon di dekat jam Windows.
//   Ruang Router.exe          jalankan (atau buka dashboard bila sudah berjalan)
//   Ruang Router.exe /diam    jalankan tanpa membuka browser
//   Ruang Router.exe /copot   copot pemasangan (/S tanpa pertanyaan, data disimpan)
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        List<string> a = new List<string>(args);
        try
        {
            if (a.Contains("/copot")) return Uninstaller.Begin(a.Contains("/S"));
            if (a.Count >= 2 && a[0] == "/copot-dari") return Uninstaller.Run(a[1], a.Contains("/S"));
            bool first;
            using (Mutex m = new Mutex(true, Common.MutexName, out first))
            {
                if (!first) { Common.Signal(Common.OpenEvent); return 0; }
                Application.Run(new Tray(a.Contains("/diam")));
                return 0;
            }
        }
        catch (Exception e)
        {
            if (!a.Contains("/S")) MessageBox.Show(e.Message, Common.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}

class Tray : ApplicationContext
{
    readonly string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
    readonly string home = Common.Home;
    readonly NotifyIcon icon = new NotifyIcon();
    readonly Control ui = new Control();
    readonly EventWaitHandle open = new EventWaitHandle(false, EventResetMode.AutoReset, Common.OpenEvent);
    readonly EventWaitHandle quit = new EventWaitHandle(false, EventResetMode.AutoReset, Common.QuitEvent);
    readonly Job job = new Job();
    readonly object logLock = new object();
    StreamWriter log;
    Process server;
    string url;
    bool openWhenReady, closing;
    int failures;
    DateTime started;

    public Tray(bool quiet)
    {
        openWhenReady = !quiet;
        IntPtr force = ui.Handle;       // agar BeginInvoke bisa dipakai dari thread lain
        Directory.CreateDirectory(home);
        string path = Path.Combine(home, "aplikasi.log");
        if (File.Exists(path) && new FileInfo(path).Length > 1000000)
        {
            File.Delete(path + ".lama");
            File.Move(path, path + ".lama");
        }
        log = new StreamWriter(new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false));
        log.AutoFlush = true;

        MenuItem dashboard = new MenuItem("Buka dashboard", delegate { OpenDashboard(); });
        dashboard.DefaultItem = true;
        MenuItem auto = new MenuItem("Jalankan saat Windows menyala");
        auto.Click += delegate { Common.SetAutoStart(Common.AutoStart ? null : Application.ExecutablePath); };
        ContextMenu menu = new ContextMenu(new MenuItem[] {
            dashboard, auto, new MenuItem("Buka folder data", delegate { Common.Open(home); }),
            new MenuItem("-"), new MenuItem("Keluar", delegate { Quit(); }) });
        menu.Popup += delegate { auto.Checked = Common.AutoStart; };
        icon.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        icon.Text = Common.Name + ": memulai";
        icon.ContextMenu = menu;
        icon.DoubleClick += delegate { OpenDashboard(); };
        icon.Visible = true;

        Thread t = new Thread(delegate()
        {
            while (true)
            {
                int which = WaitHandle.WaitAny(new WaitHandle[] { open, quit });
                ui.BeginInvoke(new Action(which == 0 ? (Action)OpenDashboard : Quit));
                if (which == 1) return;
            }
        });
        t.IsBackground = true;
        t.Start();
        StartServer();
    }

    static int FreePort()
    {
        for (int p = 8600; p < 8650; p++)
        {
            TcpListener l = new TcpListener(IPAddress.Loopback, p);
            l.ExclusiveAddressUse = true;
            try { l.Start(); return p; }
            catch (SocketException) { }
            finally { l.Stop(); }
        }
        throw new Exception("Port 8600 sampai 8649 semuanya sedang dipakai program lain.");
    }

    void StartServer()
    {
        // opsi.txt boleh berisi opsi tambahan app.py, misalnya --host 0.0.0.0 --cert ... --key ...
        string options = Path.Combine(home, "opsi.txt");
        string extra = File.Exists(options) ? File.ReadAllText(options).Replace("\r", " ").Replace("\n", " ").Trim() : "";
        string arguments = "-X utf8 -u \"" + Path.Combine(dir, @"app\app.py") + "\" --data \"" + Path.Combine(home, "data") + "\"";
        if (!extra.Contains("--port")) arguments += " --port " + FreePort();
        ProcessStartInfo s = new ProcessStartInfo(Path.Combine(dir, @"python\python.exe"), arguments + " " + extra);
        s.UseShellExecute = false;
        s.CreateNoWindow = true;
        s.WorkingDirectory = home;
        s.RedirectStandardOutput = s.RedirectStandardError = true;
        s.StandardOutputEncoding = s.StandardErrorEncoding = Encoding.UTF8;
        url = null;
        started = DateTime.Now;
        Process p = new Process();
        p.StartInfo = s;
        p.EnableRaisingEvents = true;
        p.OutputDataReceived += delegate(object o, DataReceivedEventArgs e)
        {
            Log(e.Data);
            if (e.Data != null && e.Data.StartsWith("Dashboard: ")) ui.BeginInvoke(new Action<string>(Ready), e.Data.Substring(11).Split(' ')[0]);
        };
        p.ErrorDataReceived += delegate(object o, DataReceivedEventArgs e) { Log(e.Data); };
        p.Exited += delegate { ui.BeginInvoke(new Action(Stopped)); };
        Log("--- dimulai");
        p.Start();
        job.Add(p);
        server = p;
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
    }

    void Log(string line)
    {
        if (line == null) return;
        lock (logLock) if (log != null) log.WriteLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + line);
    }

    void Ready(string address)
    {
        url = address;
        icon.Text = Common.Name + ": " + url;
        if (openWhenReady) OpenDashboard();
        openWhenReady = false;
    }

    void OpenDashboard()
    {
        if (url == null) openWhenReady = true;
        else Common.Open(url);
    }

    void Stopped()
    {
        if (closing) return;
        url = null;
        // Dicoba lagi otomatis, kecuali bila terus gagal dalam waktu singkat.
        failures = DateTime.Now - started > TimeSpan.FromMinutes(5) ? 1 : failures + 1;
        string problem = null;
        if (failures <= 3)
        {
            try { StartServer(); return; }
            catch (Exception e) { problem = e.Message; }
        }
        MessageBox.Show((problem ?? "Aplikasi berhenti karena kesalahan.") + "\n\nRinciannya ada di:\n" + Path.Combine(home, "aplikasi.log"),
            Common.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
        Quit();
    }

    void Quit()
    {
        if (closing) return;
        closing = true;
        icon.Visible = false;
        icon.Dispose();
        try { if (server != null && !server.HasExited) { server.Kill(); server.WaitForExit(5000); } }
        catch (Exception) { }
        lock (logLock) { log.Dispose(); log = null; }
        ExitThread();
    }
}

// Server ikut berhenti walau peluncur ditutup paksa.
class Job
{
    [StructLayout(LayoutKind.Sequential)]
    struct Basic { public long a, b; public uint LimitFlags; public UIntPtr c, d; public uint e; public UIntPtr f; public uint g, h; }
    [StructLayout(LayoutKind.Sequential)]
    struct Extended { public Basic Basic; public ulong i1, i2, i3, i4, i5, i6; public UIntPtr m1, m2, m3, m4; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr CreateJobObject(IntPtr security, string name);
    [DllImport("kernel32.dll")]
    static extern bool SetInformationJobObject(IntPtr job, int type, ref Extended info, int size);
    [DllImport("kernel32.dll")]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    readonly IntPtr handle = CreateJobObject(IntPtr.Zero, null);

    public Job()
    {
        Extended e = new Extended();
        e.Basic.LimitFlags = 0x2000;    // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        SetInformationJobObject(handle, 9, ref e, Marshal.SizeOf(e));
    }
    public void Add(Process p) { AssignProcessToJobObject(handle, p.Handle); }
}

static class Uninstaller
{
    // Program yang sedang berjalan tidak bisa menghapus dirinya, jadi pencopotan dilanjutkan oleh salinannya.
    public static int Begin(bool silent)
    {
        string copy = Path.Combine(Path.GetTempPath(), "RuangRouter-copot.exe");
        File.Copy(Application.ExecutablePath, copy, true);
        string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        Process.Start(new ProcessStartInfo(copy, "/copot-dari \"" + dir + "\"" + (silent ? " /S" : "")) { UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
        return 0;
    }

    public static int Run(string dir, bool silent)
    {
        if (!Common.IsInstalled(dir)) throw new Exception("Ruang Router tidak ditemukan di " + dir);
        bool wipe = false;
        if (!silent)
        {
            DialogResult r = MessageBox.Show("Copot Ruang Router dari komputer ini?\n\nKonfigurasi di router tidak berubah.", Common.Name, MessageBoxButtons.OKCancel, MessageBoxIcon.Question);
            if (r != DialogResult.OK) return 2;
            if (Directory.Exists(Common.Home))
                wipe = MessageBox.Show("Hapus juga datanya?\n\nIsinya daftar router, password tersimpan, dan riwayat trafik. Data yang dihapus tidak bisa dikembalikan.\n\nPilih Tidak bila Anda akan memasang lagi.",
                    Common.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
        if (!Common.StopRunning()) throw new Exception("Ruang Router masih berjalan. Tutup dulu lewat ikonnya di dekat jam, lalu coba lagi.");
        foreach (string f in Common.Folders) Common.Remove(dir, f);
        foreach (string f in Common.Files) Common.Remove(dir, f);
        if (Directory.GetFileSystemEntries(dir).Length == 0) Common.Retry(delegate { Directory.Delete(dir); });
        File.Delete(Common.StartMenuLink);
        File.Delete(Common.DesktopLink);
        Common.SetAutoStart(null);
        Registry.CurrentUser.DeleteSubKeyTree(Common.UninstallKey, false);
        if (wipe) Common.Retry(delegate { Directory.Delete(Common.Home, true); });
        if (!silent) MessageBox.Show("Ruang Router sudah dicopot." + (wipe || !Directory.Exists(Common.Home) ? "" : "\n\nDatanya masih tersimpan di:\n" + Common.Home), Common.Name, MessageBoxButtons.OK, MessageBoxIcon.Information);
        return 0;
    }
}
