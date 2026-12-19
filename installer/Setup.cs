// Installer satu file. Isi aplikasi ada di dalamnya sebagai resource "isi.zip".
//   /S            pasang tanpa jendela (kode keluar 0 bila berhasil)
//   /D=FOLDER     folder tujuan
//   /DESKTOP      buat pintasan di desktop (hanya untuk /S)
//   /OTOMATIS     jalankan saat Windows menyala (hanya untuk /S)
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        string dir = null;
        bool silent = false, desktop = false, auto = false;
        foreach (string a in args)
        {
            if (a == "/S") silent = true;
            else if (a == "/DESKTOP") desktop = true;
            else if (a == "/OTOMATIS") auto = true;
            else if (a.StartsWith("/D=")) dir = a.Substring(3);
        }
        dir = dir ?? Installer.DefaultDir();
        if (silent)
        {
            try { Installer.Install(dir, desktop, auto, delegate { }); return 0; }
            catch (Exception e) { Console.Error.WriteLine(e.Message); return 1; }
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Wizard(dir));
        return 0;
    }
}

static class Installer
{
    public static string Version
    {
        get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); }
    }

    public static string InstalledDir()
    {
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Common.UninstallKey))
        {
            string d = k == null ? null : k.GetValue("InstallLocation") as string;
            return d != null && Common.IsInstalled(d) ? d : null;
        }
    }

    public static string DefaultDir()
    {
        return InstalledDir() ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\" + Common.Name);
    }

    // Memeriksa folder tujuan dan mengembalikan alamatnya yang sudah dirapikan.
    public static string Check(string dir)
    {
        if (!Environment.Is64BitOperatingSystem || Environment.OSVersion.Version.Major < 6) throw new Exception("Perlu Windows 10 atau 11 versi 64-bit.");
        if (!Path.IsPathRooted(dir)) throw new Exception("Tulis alamat folder lengkap, misalnya C:\\Ruang Router.");
        dir = Path.GetFullPath(dir).TrimEnd('\\');
        if (Directory.Exists(dir) && !Common.IsInstalled(dir) && Directory.GetFileSystemEntries(dir).Length > 0)
            throw new Exception("Folder tujuan sudah berisi file lain. Pilih folder kosong atau folder baru.");
        return dir;
    }

    public static void Install(string dir, bool desktop, bool auto, Action<int> progress)
    {
        dir = Check(dir);
        if (!Common.StopRunning()) throw new Exception("Ruang Router masih berjalan. Tutup dulu lewat ikonnya di dekat jam, lalu coba lagi.");

        // Dibongkar dulu ke folder sementara, supaya versi lama tidak rusak bila pembongkaran gagal.
        string fresh = Path.Combine(dir, ".baru");
        Common.Remove(dir, ".baru");
        Directory.CreateDirectory(fresh);
        long size = 0;
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("isi.zip"))
            using (ZipArchive zip = new ZipArchive(s))
            {
                int n = 0;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string target = Path.Combine(fresh, e.FullName.Replace('/', '\\'));
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    e.ExtractToFile(target, true);
                    size += e.Length;
                    progress(++n * 90 / zip.Entries.Count);
                }
            }
            foreach (string f in Common.Folders)
            {
                Common.Remove(dir, f);
                string name = f;
                Common.Retry(delegate { Directory.Move(Path.Combine(fresh, name), Path.Combine(dir, name)); });
            }
            foreach (string f in Common.Files)
            {
                Common.Remove(dir, f);
                string name = f;
                Common.Retry(delegate { File.Move(Path.Combine(fresh, name), Path.Combine(dir, name)); });
            }
        }
        finally { Common.Remove(dir, ".baru"); }

        string exe = Path.Combine(dir, Common.Exe);
        Shortcut(Common.StartMenuLink, exe);
        if (desktop) Shortcut(Common.DesktopLink, exe);
        if (auto) Common.SetAutoStart(exe);
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Common.UninstallKey))
        {
            k.SetValue("DisplayName", Common.Name);
            k.SetValue("DisplayVersion", Version);
            k.SetValue("DisplayIcon", exe);
            k.SetValue("Publisher", Common.Name);
            k.SetValue("InstallLocation", dir);
            k.SetValue("UninstallString", "\"" + exe + "\" /copot");
            k.SetValue("QuietUninstallString", "\"" + exe + "\" /copot /S");
            k.SetValue("EstimatedSize", (int)(size / 1024), RegistryValueKind.DWord);
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        progress(100);
    }

    static void Shortcut(string link, string exe)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic s = shell.CreateShortcut(link);
        s.TargetPath = exe;
        s.WorkingDirectory = Path.GetDirectoryName(exe);
        s.Description = "Memantau dan mengelola banyak MikroTik";
        s.Save();
    }
}

// Langkah: selamat datang, folder, pilihan, ringkasan, proses, selesai.
class Wizard : Form
{
    const int Welcome = 0, Folder = 1, Options = 2, Ready = 3, Progress = 4, Done = 5;
    static readonly int[,] Shapes = {       // sama dengan web/icon.svg tanpa latarnya
        { 6, 13, 8, 8, 0x0B0D0E }, { 8, 11, 4, 2, 0x0B0D0E }, { 6, 17, 8, 4, 0x338CED }, { 6, 8, 3, 1, 0x0AAC23 },
        { 18, 13, 8, 8, 0x0B0D0E }, { 20, 11, 4, 2, 0x0B0D0E }, { 18, 19, 8, 2, 0x338CED }, { 18, 8, 3, 1, 0x0AAC23 } };

    readonly Panel[] pages = new Panel[6];
    readonly Button back = new Button(), next = new Button(), cancel = new Button(), browse = new Button();
    readonly TextBox folder = new TextBox(), summary = new TextBox();
    readonly CheckBox desktop = new CheckBox(), auto = new CheckBox(), run = new CheckBox();
    readonly ProgressBar bar = new ProgressBar();
    readonly bool update;
    int page;
    string dir;
    bool busy;

    public Wizard(string target)
    {
        dir = target;
        update = Common.IsInstalled(dir);
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 9.75f);
        Text = "Wizard Pemasangan " + Common.Name;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(640, 420);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;

        Panel banner = new Panel();
        banner.SetBounds(0, 0, 168, 362);
        banner.BackColor = Color.FromArgb(0x23, 0x28, 0x2B);
        banner.Paint += delegate(object o, PaintEventArgs e)
        {
            float k = banner.Width / 32f, top = banner.Height / 2f - 16 * k;
            for (int i = 0; i < Shapes.GetLength(0); i++)
                using (Brush c = new SolidBrush(Color.FromArgb(255, Color.FromArgb(Shapes[i, 4]))))
                    e.Graphics.FillRectangle(c, Shapes[i, 0] * k, top + Shapes[i, 1] * k, Shapes[i, 2] * k, Shapes[i, 3] * k);
        };
        Controls.Add(banner);
        for (int i = 0; i < pages.Length; i++)
        {
            pages[i] = new Panel();
            pages[i].SetBounds(168, 0, 472, 362);
            pages[i].BackColor = Color.White;
            pages[i].Visible = i == 0;
            Controls.Add(pages[i]);
        }

        Heading(Welcome, update ? "Perbarui Ruang Router" : "Selamat datang", update
            ? "Wizard ini akan memperbarui Ruang Router ke versi " + Installer.Version + ".\n\nDaftar router, akun dashboard, dan riwayat trafik tetap ada. Aplikasi yang sedang berjalan akan ditutup dulu.\n\nKlik Lanjut untuk meneruskan."
            : "Wizard ini akan memasang Ruang Router " + Installer.Version + " di komputer Anda.\n\nRuang Router memantau dan mengelola banyak MikroTik dari satu dashboard. Semua yang diperlukan sudah ada di dalam installer ini, dan tidak perlu hak administrator.\n\nKlik Lanjut untuk meneruskan.");

        Heading(Folder, "Folder pemasangan", update ? "Versi baru dipasang di folder yang sama dengan versi sebelumnya."
            : "Ruang Router akan dipasang di folder berikut. Klik Pilih bila ingin folder lain.");
        folder.Text = dir;
        folder.ReadOnly = update;
        folder.AccessibleName = "Folder pemasangan";
        folder.SetBounds(28, 130, 320, 26);
        browse.Text = "Pilih…";
        browse.Enabled = !update;
        browse.SetBounds(356, 129, 88, 28);
        browse.Click += delegate
        {
            using (FolderBrowserDialog d = new FolderBrowserDialog())
                if (d.ShowDialog(this) == DialogResult.OK) folder.Text = Path.Combine(d.SelectedPath, Common.Name);
        };
        Label space = new Label();
        space.Text = "Perlu ruang kosong sekitar 60 MB selama pemasangan.";
        space.SetBounds(28, 168, 416, 24);
        pages[Folder].Controls.AddRange(new Control[] { folder, browse, space });

        Heading(Options, "Pilihan tambahan", "Pilih yang Anda perlukan. Keduanya bisa diubah lagi nanti.");
        desktop.Text = "Buat pintasan di desktop";
        desktop.Checked = !update || File.Exists(Common.DesktopLink);
        desktop.SetBounds(28, 124, 416, 24);
        auto.Text = "Jalankan otomatis saat Windows menyala";
        auto.Checked = !update || Common.AutoStart;
        auto.SetBounds(28, 156, 416, 24);
        Label why = new Label();
        why.Text = "Disarankan, karena trafik hanya tercatat selama aplikasi berjalan.";
        why.ForeColor = SystemColors.GrayText;
        why.SetBounds(46, 182, 398, 40);
        pages[Options].Controls.AddRange(new Control[] { desktop, auto, why });

        Heading(Ready, update ? "Siap memperbarui" : "Siap memasang", "Periksa pilihan Anda. Klik Kembali bila ada yang ingin diubah.");
        summary.Multiline = summary.ReadOnly = true;
        summary.TabStop = false;
        summary.AccessibleName = "Ringkasan";
        summary.BackColor = Color.FromArgb(0xF4, 0xF5, 0xF6);
        summary.BorderStyle = BorderStyle.FixedSingle;
        summary.SetBounds(28, 124, 416, 170);
        pages[Ready].Controls.Add(summary);

        Heading(Progress, update ? "Sedang memperbarui" : "Sedang memasang", "Mohon tunggu. Biasanya selesai dalam beberapa detik.");
        bar.SetBounds(28, 130, 416, 20);
        pages[Progress].Controls.Add(bar);

        Heading(Done, update ? "Pembaruan selesai" : "Pemasangan selesai", "Ruang Router " + Installer.Version + " sudah terpasang.\n\nSaat dijalankan, dashboard terbuka di browser dan ikon aplikasi muncul di dekat jam Windows."
            + (update ? "" : " Saat pertama dibuka, Anda diminta membuat akun dashboard."));
        run.Text = "Jalankan Ruang Router sekarang";
        run.Checked = true;
        run.SetBounds(28, 210, 416, 24);
        pages[Done].Controls.Add(run);

        back.Text = "< Kembali";
        back.SetBounds(328, 376, 96, 30);
        back.Click += delegate { Go(page - 1); };
        next.SetBounds(428, 376, 96, 30);
        next.Click += delegate { Next(); };
        cancel.Text = "Batal";
        cancel.SetBounds(536, 376, 88, 30);
        cancel.Click += delegate { Close(); };
        Controls.AddRange(new Control[] { back, next, cancel });
        AcceptButton = next;
        CancelButton = cancel;
        FormClosing += delegate(object o, FormClosingEventArgs e)
        {
            if (busy) e.Cancel = true;
            else if (page < Progress && e.CloseReason == CloseReason.UserClosing)
                e.Cancel = MessageBox.Show(this, "Keluar dari wizard? Belum ada yang dipasang.", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes;
        };
        Go(Welcome);
        ResumeLayout(false);
        PerformLayout();
    }

    void Heading(int i, string title, string body)
    {
        Label h = new Label(), b = new Label();
        h.Text = title;
        h.Font = new Font("Segoe UI Semibold", 15f);
        h.SetBounds(26, 24, 420, 34);
        b.Text = body;
        b.SetBounds(28, 68, 416, i == Welcome ? 220 : i == Done ? 130 : 48);
        pages[i].Controls.Add(h);
        pages[i].Controls.Add(b);
    }

    void Go(int to)
    {
        page = to;
        for (int i = 0; i < pages.Length; i++) pages[i].Visible = i == to;
        back.Visible = to < Progress;
        back.Enabled = to > Welcome;
        cancel.Visible = to != Done;
        next.Enabled = cancel.Enabled = to != Progress;
        next.Text = to == Ready ? (update ? "Perbarui" : "Pasang") : to == Done ? "Selesai" : "Lanjut >";
        if (to == Ready)
            summary.Text = "Folder:\r\n    " + dir + "\r\n\r\nPintasan:\r\n    Start Menu" + (desktop.Checked ? " dan desktop" : "")
                + "\r\n\r\nJalan otomatis saat Windows menyala:\r\n    " + (auto.Checked ? "Ya" : "Tidak");
        if (to != Progress) next.Focus();
    }

    void Next()
    {
        if (page == Done)
        {
            if (run.Checked) Common.Open(Path.Combine(dir, Common.Exe));
            Close();
            return;
        }
        if (page == Folder)
        {
            try { dir = Installer.Check(folder.Text.Trim()); }
            catch (Exception e)
            {
                MessageBox.Show(this, e.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                folder.Focus();
                return;
            }
            folder.Text = dir;
        }
        Go(page + 1);
        if (page == Progress) Start();
    }

    void Start()
    {
        bool d = desktop.Checked, a = auto.Checked;
        busy = true;
        bar.Value = 0;
        BackgroundWorker w = new BackgroundWorker();
        w.WorkerReportsProgress = true;
        w.ProgressChanged += delegate(object o, ProgressChangedEventArgs e) { bar.Value = e.ProgressPercentage; };
        w.DoWork += delegate
        {
            // WScript.Shell memerlukan thread STA.
            Exception error = null;
            Thread t = new Thread(delegate()
            {
                try { Installer.Install(dir, d, a, delegate(int p) { w.ReportProgress(p); }); }
                catch (Exception e) { error = e; }
            });
            t.SetApartmentState(ApartmentState.STA);
            t.Start();
            t.Join();
            if (error != null) throw new Exception(error.Message, error);
        };
        w.RunWorkerCompleted += delegate(object o, RunWorkerCompletedEventArgs e)
        {
            busy = false;
            if (e.Error != null)
            {
                Go(Ready);
                MessageBox.Show(this, e.Error.Message, "Pemasangan gagal", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            // Pilihan yang dimatikan saat memperbarui juga diterapkan.
            if (update && !a) Common.SetAutoStart(null);
            if (update && !d) File.Delete(Common.DesktopLink);
            Go(Done);
        };
        w.RunWorkerAsync();
    }
}
