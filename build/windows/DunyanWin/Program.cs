using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Newtonsoft.Json.Linq;

namespace DunyanWin
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm());
        }
    }

    public sealed class MainForm : Form
    {
        private const uint WDA_EXCLUDEFROMCAPTURE = 0x00000011;

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint dwAffinity);

        private readonly WebView2 _webView;
        private readonly string _sessionToken;
        private readonly string _tempUserDataDir;
        private Process _backendProc;
        private string _lastSensitiveCopy = string.Empty;
        private int _copySequence = 0;

        public MainForm()
        {
            _sessionToken = GenerateSessionToken();
            _tempUserDataDir = Path.Combine(
                Path.GetTempPath(),
                "dunyan-wv2-" + Guid.NewGuid().ToString("N")
            );

            Text = "遁言";
            Width = 1160;
            Height = 820;
            MinimumSize = new Size(920, 640);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(0xF5, 0xF0, 0xE6); // #F5F0E6 宣纸色

            var icoPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "dunyan.ico");
            if (File.Exists(icoPath))
            {
                try { Icon = new Icon(icoPath); } catch { }
            }

            _webView = new WebView2
            {
                Dock = DockStyle.Fill,
                DefaultBackgroundColor = Color.FromArgb(0xF5, 0xF0, 0xE6),
            };
            Controls.Add(_webView);

            Shown += OnFormShown;
            FormClosing += OnFormClosing;
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            // Windows 10 2004+ / Windows 11 硬件合成层硬防截屏与防录屏（与 macOS NSWindowSharingNone 对齐）
            try
            {
                SetWindowDisplayAffinity(Handle, WDA_EXCLUDEFROMCAPTURE);
            }
            catch
            {
                // 低版本系统静默降级
            }
        }

        private static string GenerateSessionToken()
        {
            var bytes = new byte[32];
            using (var rng = new RNGCryptoServiceProvider())
            {
                rng.GetBytes(bytes);
            }
            var sb = new StringBuilder(64);
            foreach (var b in bytes)
            {
                sb.Append(b.ToString("x2"));
            }
            return sb.ToString();
        }

        private async void OnFormShown(object sender, EventArgs e)
        {
            try
            {
                Directory.CreateDirectory(_tempUserDataDir);
                var env = await CoreWebView2Environment.CreateAsync(null, _tempUserDataDir);
                await _webView.EnsureCoreWebView2Async(env);

                var core = _webView.CoreWebView2;
                core.Settings.AreDefaultContextMenusEnabled = true;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.IsStatusBarEnabled = false;

                core.NavigationStarting += OnNavigationStarting;
                core.NewWindowRequested += OnNewWindowRequested;
                core.WebMessageReceived += OnWebMessageReceived;

                var loadingHtml =
                    "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"UTF-8\"><style>"
                    + "body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
                    + "background:#F5F0E6;color:#6C6459;font-family:'Microsoft YaHei',serif;"
                    + "letter-spacing:3px;font-size:18px;}</style></head><body>正在排盘起局…</body></html>";
                core.NavigateToString(loadingHtml);

                await StartBackendAndNavigateAsync();
            }
            catch (WebView2RuntimeNotFoundException)
            {
                MessageBox.Show(
                    "未检测到 Microsoft Edge WebView2 运行时。\n请前往微软官网安装 Evergreen WebView2 Runtime 后重新打开遁言，或使用免安装便携包 Dunyan-v3.0.0-Windows.zip。",
                    "缺少运行组件",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                Close();
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "启动失败：" + ex.Message,
                    "遁言启动异常",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                Close();
            }
        }

        private async Task StartBackendAndNavigateAsync()
        {
            var baseDir = AppDomain.CurrentDomain.BaseDirectory;
            var pythonExe = Path.Combine(baseDir, "python", "python.exe");
            var appDir = Path.Combine(baseDir, "app");
            var entryScript = Path.Combine(appDir, "run_dunyan.py");

            if (!File.Exists(pythonExe))
            {
                // 兼容开发机未内置 python 目录时回退系统 python
                pythonExe = "python";
            }
            if (!File.Exists(entryScript))
            {
                throw new FileNotFoundException("未找到内置应用脚本：" + entryScript);
            }

            var dataDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "Dunyan"
            );
            Directory.CreateDirectory(dataDir);

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = "\"" + entryScript + "\" --no-browser --port 0",
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            psi.EnvironmentVariables["DUNYAN_DATA_DIR"] = dataDir;
            psi.EnvironmentVariables["DUNYAN_SESSION_TOKEN"] = _sessionToken;
            psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

            _backendProc = new Process { StartInfo = psi };
            var readyTcs = new TaskCompletionSource<int>();

            _backendProc.OutputDataReceived += (s, args) =>
            {
                var line = args.Data;
                if (line != null && line.StartsWith("DUNYAN_READY "))
                {
                    if (int.TryParse(line.Substring("DUNYAN_READY ".Length).Trim(), out var port) && port > 0)
                    {
                        readyTcs.TrySetResult(port);
                    }
                }
            };

            var stderrBuf = new StringBuilder();
            _backendProc.ErrorDataReceived += (s, args) =>
            {
                if (!string.IsNullOrEmpty(args.Data))
                {
                    stderrBuf.AppendLine(args.Data);
                }
            };

            if (!_backendProc.Start())
            {
                throw new InvalidOperationException("无法启动本地 Python 加密引擎进程。");
            }
            _backendProc.BeginOutputReadLine();
            _backendProc.BeginErrorReadLine();

            var completed = await Task.WhenAny(readyTcs.Task, Task.Delay(15000));
            if (completed != readyTcs.Task)
            {
                var err = stderrBuf.ToString().Trim();
                throw new TimeoutException(
                    "本地加密引擎启动超时。" + (string.IsNullOrEmpty(err) ? "" : "\n" + err)
                );
            }

            var actualPort = readyTcs.Task.Result;
            var targetUrl = $"http://127.0.0.1:{actualPort}/?auth={Uri.EscapeDataString(_sessionToken)}";
            _webView.CoreWebView2.Navigate(targetUrl);
        }

        private void OnNavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs e)
        {
            if (string.IsNullOrWhiteSpace(e.Uri)) return;
            if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out var uri)) return;

            var scheme = uri.Scheme.ToLowerInvariant();
            var host = uri.Host.ToLowerInvariant();
            if (scheme == "about" || scheme == "data" || (scheme == "http" && (host == "127.0.0.1" || host == "localhost")))
            {
                return;
            }
            e.Cancel = true;
            if (scheme == "https" || scheme == "mailto")
            {
                try
                {
                    Process.Start(new ProcessStartInfo(e.Uri) { UseShellExecute = true });
                }
                catch { }
            }
        }

        private void OnNewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            if (!string.IsNullOrWhiteSpace(e.Uri) &&
                (e.Uri.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ||
                 e.Uri.StartsWith("mailto:", StringComparison.OrdinalIgnoreCase)))
            {
                try
                {
                    Process.Start(new ProcessStartInfo(e.Uri) { UseShellExecute = true });
                }
                catch { }
            }
        }

        private void OnWebMessageReceived(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            try
            {
                var json = e.WebMessageAsJson;
                var obj = JObject.Parse(json);
                if (!string.Equals((string)obj["type"], "copyText", StringComparison.OrdinalIgnoreCase))
                {
                    return;
                }

                var text = (string)obj["text"] ?? string.Empty;
                var sensitive = (bool?)obj["sensitive"] ?? false;
                var clearSec = (int?)obj["clearAfterSeconds"] ?? 30;
                if (clearSec < 5) clearSec = 5;
                if (clearSec > 120) clearSec = 120;

                var dataObj = new DataObject();
                dataObj.SetData(DataFormats.UnicodeText, true, text);
                if (sensitive)
                {
                    // 指示 Windows 剪贴板历史（Win+V）与云剪贴板跳过记录此敏感内容
                    var zeroBytes = new MemoryStream(BitConverter.GetBytes(0));
                    dataObj.SetData("CanIncludeInClipboardHistory", false, zeroBytes);
                    dataObj.SetData("CanUploadToCloudClipboard", false, new MemoryStream(BitConverter.GetBytes(0)));
                    dataObj.SetData("ExcludeClipboardContentFromMonitorProcessing", false, new MemoryStream(new byte[] { 1 }));
                }
                Clipboard.SetDataObject(dataObj, true);

                if (sensitive)
                {
                    var seq = Interlocked.Increment(ref _copySequence);
                    _lastSensitiveCopy = text;
                    var timer = new System.Windows.Forms.Timer { Interval = clearSec * 1000 };
                    timer.Tick += (s, args) =>
                    {
                        timer.Stop();
                        timer.Dispose();
                        if (_copySequence == seq)
                        {
                            try
                            {
                                if (Clipboard.ContainsText() && Clipboard.GetText() == _lastSensitiveCopy)
                                {
                                    Clipboard.Clear();
                                }
                            }
                            catch { }
                        }
                    };
                    timer.Start();
                }
            }
            catch { }
        }

        private void OnFormClosing(object sender, FormClosingEventArgs e)
        {
            try
            {
                if (_backendProc != null && !_backendProc.HasExited)
                {
                    _backendProc.Kill();
                    _backendProc.WaitForExit(1500);
                }
            }
            catch { }

            try
            {
                _webView?.Dispose();
            }
            catch { }

            // 清理临时无痕 WebView2 用户数据目录
            try
            {
                if (Directory.Exists(_tempUserDataDir))
                {
                    Directory.Delete(_tempUserDataDir, true);
                }
            }
            catch { }
        }
    }
}
