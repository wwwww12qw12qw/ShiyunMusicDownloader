// 网易云音乐免费听 —— 桌面客户端外壳（WinForms + WebView2）。
//
// 一个 exe 里装了三样东西：
//   · 后端：pkg 打出来的 node 服务（dist\music-listen-cli.exe），内嵌为资源，首次运行释放到
//     %LOCALAPPDATA%\music-listen\bin\music-listen-backend.exe
//   · WebView2 托管 DLL：从内存加载（AssemblyResolve），不落盘
//   · WebView2Loader.dll：原生加载器，必须落盘，用 SetLoaderDllFolderPath 指过去
//
// 运行链路：挑一个空闲端口 → 拉起后端（CreateNoWindow，无控制台）→ 轮询 /api/ping
// → 窗口里放 WebView2 打开 http://127.0.0.1:<port>/ → 关窗即 kill 后端（Job Object 兜底，
// 外壳崩了后端也一起死）。后端数据在 %LOCALAPPDATA%\music-listen\data，登录态跨重启保留。

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace MusicListen
{
    internal static class Program
    {
        internal const string Title = "网易云音乐免费听";
        private const string MutexName = @"Local\MusicListenClient";

        [STAThread]
        private static void Main()
        {
            // 内嵌的 WebView2 托管 DLL 在 JIT 碰到 WebView2 类型之前就要能解析到
            AppDomain.CurrentDomain.AssemblyResolve += Embedded.Resolve;

            bool created;
            using (var mutex = new Mutex(true, MutexName, out created))
            {
                if (!created)
                {
                    Native.ActivateWindow(Title);
                    return;
                }
                RunUi();
            }
        }

        // 单独一个方法 + NoInlining：Main 的 JIT 不能碰任何 WebView2 类型，
        // 否则程序集解析器还没挂上，CLR 就要去磁盘找 Microsoft.Web.WebView2.*.dll。
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static void RunUi()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }

    // 内嵌资源读取：两个托管 DLL 直接 Assembly.Load(byte[])，loader / 后端 exe 释放到磁盘。
    internal static class Embedded
    {
        private static readonly Dictionary<string, Assembly> Cache =
            new Dictionary<string, Assembly>(StringComparer.OrdinalIgnoreCase);

        public static Assembly Resolve(object sender, ResolveEventArgs e)
        {
            var name = new AssemblyName(e.Name).Name;
            string resource;
            if (name == "Microsoft.Web.WebView2.Core") resource = "Wv2.Core.dll";
            else if (name == "Microsoft.Web.WebView2.WinForms") resource = "Wv2.WinForms.dll";
            else return null;

            lock (Cache)
            {
                Assembly asm;
                if (Cache.TryGetValue(name, out asm)) return asm;
                using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
                {
                    if (s == null) return null;
                    var buf = new byte[s.Length];
                    var read = 0;
                    while (read < buf.Length)
                    {
                        var n = s.Read(buf, read, buf.Length - read);
                        if (n <= 0) break;
                        read += n;
                    }
                    if (read != buf.Length) return null;
                    asm = Assembly.Load(buf);
                    Cache[name] = asm;
                    return asm;
                }
            }
        }

        // 已释放且大小一致就跳过：123MB 的后端每次启动都重写太浪费
        public static void Extract(string resource, string dest)
        {
            using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
            {
                if (s == null) throw new InvalidOperationException("缺少内嵌资源: " + resource);
                if (File.Exists(dest) && new FileInfo(dest).Length == s.Length) return;
                Directory.CreateDirectory(Path.GetDirectoryName(dest));
                var tmp = dest + ".tmp";
                using (var fs = File.Create(tmp)) s.CopyTo(fs);
                if (File.Exists(dest)) File.Delete(dest);
                File.Move(tmp, dest);
            }
        }
    }

    internal sealed class MainForm : Form
    {
        private readonly WebView2 _view = new WebView2();
        private readonly Label _status = new Label();
        private readonly string _baseDir;
        private readonly bool _dark;
        private Process _backend;
        private IntPtr _job = IntPtr.Zero;
        private string _url = "";
        private bool _closing;

        public MainForm()
        {
            _baseDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "music-listen");
            _dark = Native.AppsUseDarkTheme();

            Text = Program.Title;
            StartPosition = FormStartPosition.Manual;
            // 不用 WinForms 的 Font 自动缩放：碰过一次 1000x760 的窗口在这台 192dpi 的机器上
            // 变成 500x380（正好一半），里面 WebView 的内容还是按 100% 画的，挤成一团。
            // 尺寸改成在 ApplyInitialSize 里按窗口所在显示器的 DPI 换算成物理像素。
            AutoScaleMode = AutoScaleMode.None;
            BackColor = _dark ? Color.Black : Color.FromArgb(242, 242, 247);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            _view.Dock = DockStyle.Fill;
            _view.DefaultBackgroundColor = _dark ? Color.Black : Color.FromArgb(242, 242, 247);

            _status.Dock = DockStyle.Fill;
            _status.TextAlign = ContentAlignment.MiddleCenter;
            _status.Font = new Font("Microsoft YaHei UI", 11f);
            _status.ForeColor = _dark ? Color.White : Color.FromArgb(60, 60, 67);
            _status.Text = "正在启动…";

            Controls.Add(_view);
            Controls.Add(_status);
            _status.BringToFront();

            Shown += async (s, e) => await StartAsync();
            FormClosing += OnFormClosing;
            FormClosed += (s, e) => StopBackend();
        }

        private bool _sized;

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            ApplyInitialSize();
        }

        // 逻辑尺寸按 96dpi 写，乘上窗口所在显示器的 DPI 因子得到物理像素。
        private void ApplyInitialSize()
        {
            if (_sized) return;
            _sized = true;
            var dpi = Native.DpiForWindow(Handle);
            double scale = dpi / 96.0;
            var min = new Size((int)Math.Round(420 * scale), (int)Math.Round(520 * scale));
            var size = new Size((int)Math.Round(980 * scale), (int)Math.Round(720 * scale));
            var area = Screen.FromHandle(Handle).WorkingArea;
            size.Width = Math.Min(size.Width, area.Width);
            size.Height = Math.Min(size.Height, area.Height);
            MinimumSize = min;
            Size = size;
            Location = new Point(area.Left + (area.Width - size.Width) / 2, area.Top + (area.Height - size.Height) / 2);
        }

        private async Task StartAsync()
        {
            var binDir = Path.Combine(_baseDir, "bin");
            var dataDir = Path.Combine(_baseDir, "data");
            var backendExe = Path.Combine(binDir, "music-listen-backend.exe");

            try
            {
                await Task.Run(() =>
                {
                    Directory.CreateDirectory(dataDir);
                    Embedded.Extract("loader.dll", Path.Combine(binDir, "WebView2Loader.dll"));
                    Embedded.Extract("backend.exe", backendExe);
                });
            }
            catch (Exception ex)
            {
                ShowStatus("准备运行文件失败：" + ex.Message);
                return;
            }

            // 必须在任何 CoreWebView2 静态调用之前设好，否则它是去 exe 同目录找 loader
            CoreWebView2Environment.SetLoaderDllFolderPath(binDir);

            var port = FreePort();
            _url = "http://127.0.0.1:" + port + "/";

            try
            {
                StartBackend(backendExe, dataDir, port);
            }
            catch (Exception ex)
            {
                ShowStatus("启动后端失败：" + ex.Message);
                return;
            }

            var ready = WaitForBackendAsync(_url + "api/ping");

            CoreWebView2Environment env = null;
            try
            {
                env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(_baseDir, "webview2"), null);
                await _view.EnsureCoreWebView2Async(env);
                ApplySettings(_view.CoreWebView2);
            }
            catch (Exception ex)
            {
                // 目标机器没装 WebView2 运行时：退回默认浏览器，窗口留着，关窗照样停服务
                if (await ready)
                {
                    ShowStatus("这台电脑没有 WebView2 运行时，已改用默认浏览器打开。\r\n\r\n" +
                               "关掉本窗口即停止后台服务。\r\n\r\n" + ex.Message);
                    try { Process.Start(_url); } catch { }
                }
                return;
            }

            if (!await ready)
            {
                if (!_closing)
                {
                    ShowStatus("后台服务没有在规定时间内就绪。\r\n日志：" +
                               Path.Combine(_baseDir, "logs", "backend.log"));
                }
                return;
            }

            _view.CoreWebView2.Navigate(_url);
            _status.Visible = false;
            _view.BringToFront();
        }

        private void ApplySettings(CoreWebView2 core)
        {
            var st = core.Settings;
            st.AreDevToolsEnabled = false;
            st.IsStatusBarEnabled = false;
            st.IsZoomControlEnabled = false;
            st.IsPinchZoomEnabled = false;
            st.IsSwipeNavigationEnabled = false;
            st.AreDefaultContextMenusEnabled = false;
            // web_ui.js 的「清空记录」用 confirm()，脚本对话框必须开着
            st.AreDefaultScriptDialogsEnabled = true;

            core.NewWindowRequested += (s, e) =>
            {
                e.Handled = true;
                var uri = e.Uri ?? "";
                if (uri.StartsWith(_url, StringComparison.OrdinalIgnoreCase)) core.Navigate(uri);
                else if (uri.StartsWith("http", StringComparison.OrdinalIgnoreCase)) OpenExternal(uri);
            };
        }

        private static void OpenExternal(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch { }
        }

        private void ShowStatus(string text)
        {
            _view.Visible = false;
            _status.Text = text;
            _status.Visible = true;
            _status.BringToFront();
        }

        private static int FreePort()
        {
            var listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            var port = ((IPEndPoint)listener.LocalEndpoint).Port;
            listener.Stop();
            return port;
        }

        private void StartBackend(string exe, string dataDir, int port)
        {
            var logDir = Path.Combine(_baseDir, "logs");
            Directory.CreateDirectory(logDir);
            var logPath = Path.Combine(logDir, "backend.log");
            var log = new StreamWriter(logPath, true, new UTF8Encoding(false)) { AutoFlush = true };
            log.WriteLine("---- " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  port " + port);

            var psi = new ProcessStartInfo(exe)
            {
                WorkingDirectory = Path.GetDirectoryName(exe),
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            psi.EnvironmentVariables["PORT"] = port.ToString();
            psi.EnvironmentVariables["HOST"] = "127.0.0.1";
            psi.EnvironmentVariables["MUSIC_LISTEN_NO_OPEN"] = "1";
            psi.EnvironmentVariables["MUSIC_LISTEN_DATA_DIR"] = dataDir;

            var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
            p.OutputDataReceived += (s, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
            p.Exited += (s, e) =>
            {
                if (_closing) return;
                try
                {
                    BeginInvoke((Action)(() =>
                    {
                        if (_closing) return;
                        MessageBox.Show(this, "后台服务已退出，窗口将关闭。\r\n日志：" + logPath,
                            Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        Close();
                    }));
                }
                catch { }
            };

            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            _backend = p;
            _job = Native.AttachToJob(p);
        }

        private async Task<bool> WaitForBackendAsync(string pingUrl)
        {
            var sw = Stopwatch.StartNew();
            while (sw.ElapsedMilliseconds < 60000)
            {
                if (_closing) return false;
                if (_backend == null || _backend.HasExited) return false;
                try
                {
                    var req = (HttpWebRequest)WebRequest.Create(pingUrl);
                    req.Timeout = 1500;
                    req.Proxy = null;
                    using (var resp = (HttpWebResponse)await req.GetResponseAsync())
                    using (var reader = new StreamReader(resp.GetResponseStream() ?? Stream.Null, Encoding.UTF8))
                    {
                        var body = await reader.ReadToEndAsync();
                        if (body.IndexOf("music-listen", StringComparison.Ordinal) >= 0) return true;
                    }
                }
                catch (WebException) { }
                catch (IOException) { }
                await Task.Delay(250);
            }
            return false;
        }

        private void OnFormClosing(object sender, FormClosingEventArgs e)
        {
            _closing = true;
            StopBackend();
        }

        private void StopBackend()
        {
            _closing = true;
            var p = _backend;
            _backend = null;
            if (p != null)
            {
                try
                {
                    if (!p.HasExited) p.Kill();
                    p.WaitForExit(2000);
                }
                catch { }
                try { p.Dispose(); } catch { }
            }
            if (_job != IntPtr.Zero)
            {
                Native.CloseHandle(_job);
                _job = IntPtr.Zero;
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) StopBackend();
            base.Dispose(disposing);
        }
    }

    internal static class Native
    {
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr FindWindow(string lpClassName, string lpWindowName);

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        private static extern uint GetDpiForWindow(IntPtr hWnd);

        public static uint DpiForWindow(IntPtr hWnd)
        {
            try
            {
                var dpi = GetDpiForWindow(hWnd);
                return dpi == 0 ? 96u : dpi;
            }
            catch (EntryPointNotFoundException)
            {
                // Windows 10 1607 之前没有这个导出
                return 96u;
            }
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr hJob, int infoClass, IntPtr lpInfo, uint cbInfo);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool CloseHandle(IntPtr h);

        public static void ActivateWindow(string title)
        {
            var h = FindWindow(null, title);
            if (h == IntPtr.Zero) return;
            ShowWindow(h, 9); // SW_RESTORE
            SetForegroundWindow(h);
        }

        public static bool AppsUseDarkTheme()
        {
            try
            {
                using (var key = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                    @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"))
                {
                    var value = key == null ? null : key.GetValue("AppsUseLightTheme");
                    return value is int && (int)value == 0;
                }
            }
            catch
            {
                return false;
            }
        }

        // Job Object + KILL_ON_JOB_CLOSE：关掉外壳进程的句柄（正常退出、崩溃、任务管理器结束）
        // 都会把后端一起带走，不留孤儿 node 进程。
        public static IntPtr AttachToJob(Process p)
        {
            var job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero) return IntPtr.Zero;

            var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            info.BasicLimitInformation.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            var size = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
            var ptr = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.StructureToPtr(info, ptr, false);
                if (!SetInformationJobObject(job, 9, ptr, (uint)size) ||
                    !AssignProcessToJobObject(job, p.Handle))
                {
                    CloseHandle(job);
                    return IntPtr.Zero;
                }
            }
            finally
            {
                Marshal.FreeHGlobal(ptr);
            }
            return job;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public ulong ReadOperationCount;
            public ulong WriteOperationCount;
            public ulong OtherOperationCount;
            public ulong ReadTransferCount;
            public ulong WriteTransferCount;
            public ulong OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }
    }
}
