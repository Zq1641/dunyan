import Cocoa
import Security
import WebKit

final class DunyanAppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var backendProcess: Process?
    private var backendPort: Int = 0
    private var sessionToken: String = ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        self.sessionToken = generateSessionToken()
        setupMainMenu()
        setupWindow()
        startBackendAndLoad()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopBackend()
    }

    private func generateSessionToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        if status == errSecSuccess {
            return bytes.map { String(format: "%02x", $0) }.joined()
        }
        return UUID().uuidString.replacingOccurrences(of: "-", with: "")
            + UUID().uuidString.replacingOccurrences(of: "-", with: "")
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // 应用菜单
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        let aboutItem = NSMenuItem(title: "关于遁言", action: #selector(showAboutPanel), keyEquivalent: "")
        aboutItem.target = self
        appMenu.addItem(aboutItem)
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "隐藏遁言", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出遁言", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        // 编辑菜单（确保 WKWebView 内 ⌘C / ⌘V / ⌘X / ⌘A / ⌘Z 原生可用）
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        // 窗口菜单
        let winMenuItem = NSMenuItem()
        mainMenu.addItem(winMenuItem)
        let winMenu = NSMenu(title: "窗口")
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winMenuItem.submenu = winMenu

        NSApp.mainMenu = mainMenu
    }

    private func setupWindow() {
        let contentRect = NSRect(x: 0, y: 0, width: 1160, height: 820)
        window = NSWindow(
            contentRect: contentRect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "遁言"
        window.minSize = NSSize(width: 920, height: 640)
        window.backgroundColor = NSColor(red: 0.961, green: 0.941, blue: 0.902, alpha: 1.0) // #F5F0E6 宣纸色
        // 终端安全加固：全窗口硬性禁止系统截屏与录屏捕获（NSWindowSharingNone）
        window.sharingType = .none
        window.center()
        window.delegate = self

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent() // 隐私强化：无痕 WebView，不留浏览器缓存、Cookie 或历史记录
        config.userContentController.add(self, name: "copyText")

        webView = WKWebView(frame: contentRect, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.setValue(false, forKey: "drawsBackground")

        let loadingHTML = """
        <!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
        body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
        background:#F5F0E6;color:#6C6459;font-family:"Songti SC",serif;letter-spacing:3px;font-size:18px;}
        </style></head><body>正在排盘起局…</body></html>
        """
        webView.loadHTMLString(loadingHTML, baseURL: nil)

        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func showAboutPanel() {
        let para = NSMutableParagraphStyle()
        para.alignment = .center
        para.lineSpacing = 4
        let creditsText =
            "作者：ponydawu\n"
            + "邮箱：zengqiang5@gmail.com\n"
            + "开源仓库：https://github.com/Zq1641/dunyan\n"
            + "X25519 + ChaCha20-Poly1305 · 八宫均匀跳频 · 系统级防截屏"
        let credits = NSAttributedString(
            string: creditsText,
            attributes: [
                .font: NSFont.systemFont(ofSize: 12),
                .foregroundColor: NSColor.secondaryLabelColor,
                .paragraphStyle: para,
            ]
        )
        NSApp.orderFrontStandardAboutPanel(options: [
            .applicationName: "遁言",
            .applicationVersion: "3.0.0",
            .version: "2026.2",
            .credits: credits,
        ])
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        let scheme = (url.scheme ?? "").lowercased()
        let host = (url.host ?? "").lowercased()
        if scheme == "about" || ((scheme == "http") && (host == "127.0.0.1" || host == "localhost")) {
            decisionHandler(.allow)
            return
        }
        if scheme == "https" || scheme == "mailto" {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "copyText" else { return }
        let pb = NSPasteboard.general
        if let dict = message.body as? [String: Any], let text = dict["text"] as? String {
            let sensitive = (dict["sensitive"] as? Bool) ?? false
            let clearSec = (dict["clearAfterSeconds"] as? Int) ?? 30
            pb.clearContents()
            pb.setString(text, forType: .string)
            if sensitive {
                // 标记敏感临时内容，提示第三方剪贴板历史工具与通用剪贴板勿记录/同步
                pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType"))
                pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))
                pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.AutoGeneratedType"))
                let expectedCount = pb.changeCount
                let delay = max(5, min(clearSec, 120))
                DispatchQueue.main.asyncAfter(deadline: .now() + .seconds(delay)) {
                    let curPb = NSPasteboard.general
                    if curPb.changeCount == expectedCount {
                        curPb.clearContents()
                    }
                }
            }
        } else if let text = message.body as? String {
            pb.clearContents()
            pb.setString(text, forType: .string)
        }
    }

    private func findPython3() -> String? {
        let candidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
            "/usr/bin/python3",
        ]
        let fm = FileManager.default
        for p in candidates where fm.isExecutableFile(atPath: p) {
            return p
        }
        let which = Process()
        which.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        which.arguments = ["which", "python3"]
        let pipe = Pipe()
        which.standardOutput = pipe
        which.standardError = Pipe()
        try? which.run()
        which.waitUntilExit()
        let out = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !out.isEmpty && fm.isExecutableFile(atPath: out) {
            return out
        }
        return nil
    }

    private func showFatalAlert(_ title: String, _ message: String) {
        DispatchQueue.main.async {
            let alert = NSAlert()
            alert.alertStyle = .critical
            alert.messageText = title
            alert.informativeText = message
            alert.addButton(withTitle: "确定")
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    private func startBackendAndLoad() {
        guard let pyPath = findPython3() else {
            showFatalAlert("未检测到 Python 3", "遁言需要 Python 3.10+ 运行环境（零第三方依赖），请先安装 Python 3 后重新打开。")
            return
        }
        guard let resPath = Bundle.main.resourcePath else {
            showFatalAlert("应用资源异常", "未找到内置应用资源目录。")
            return
        }

        let appDir = (resPath as NSString).appendingPathComponent("app")
        let entryScript = (appDir as NSString).appendingPathComponent("run_dunyan.py")
        let dataDir = (NSHomeDirectory() as NSString).appendingPathComponent("Library/Application Support/Dunyan")
        try? FileManager.default.createDirectory(atPath: dataDir, withIntermediateDirectories: true)

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pyPath)
        proc.arguments = [entryScript, "--no-browser", "--port", "0"]
        proc.currentDirectoryURL = URL(fileURLWithPath: appDir)
        var env = ProcessInfo.processInfo.environment
        env["DUNYAN_DATA_DIR"] = dataDir
        env["DUNYAN_SESSION_TOKEN"] = self.sessionToken
        env["PYTHONUNBUFFERED"] = "1"
        proc.environment = env

        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        proc.standardOutput = stdoutPipe
        proc.standardError = stderrPipe

        self.backendProcess = proc

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do {
                try proc.run()
            } catch {
                self?.showFatalAlert("启动失败", "无法启动本地加密引擎：\(error.localizedDescription)")
                return
            }

            let handle = stdoutPipe.fileHandleForReading
            var buffer = ""
            while true {
                let chunk = handle.availableData
                if chunk.isEmpty {
                    let errData = stderrPipe.fileHandleForReading.readDataToEndOfFile()
                    let errStr = String(data: errData, encoding: .utf8) ?? "未知错误"
                    self?.showFatalAlert("本地服务异常退出", errStr)
                    return
                }
                if let str = String(data: chunk, encoding: .utf8) {
                    buffer += str
                    for line in buffer.components(separatedBy: .newlines) {
                        if line.hasPrefix("DUNYAN_READY ") {
                            let portStr = line.replacingOccurrences(of: "DUNYAN_READY ", with: "")
                                .trimmingCharacters(in: .whitespacesAndNewlines)
                            if let port = Int(portStr), port > 0, let token = self?.sessionToken {
                                self?.backendPort = port
                                DispatchQueue.main.async {
                                    var comps = URLComponents()
                                    comps.scheme = "http"
                                    comps.host = "127.0.0.1"
                                    comps.port = port
                                    comps.path = "/"
                                    comps.queryItems = [URLQueryItem(name: "auth", value: token)]
                                    if let url = comps.url {
                                        self?.webView.load(URLRequest(url: url))
                                    }
                                }
                                return
                            }
                        }
                    }
                }
            }
        }
    }

    private func stopBackend() {
        guard let proc = backendProcess, proc.isRunning else { return }
        proc.terminate()
        let deadline = Date().addingTimeInterval(1.0)
        while proc.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
        if proc.isRunning {
            kill(proc.processIdentifier, SIGKILL)
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = DunyanAppDelegate()
app.delegate = delegate
app.run()
