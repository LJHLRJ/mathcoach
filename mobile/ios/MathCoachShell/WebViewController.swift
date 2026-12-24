import UIKit
import WebKit

/// 最小 WKWebView 壳：加载局域网内运行的 MathCoach Streamlit 页面。
final class WebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate {
    private let defaultServer = "https://127.0.0.1:8443"
    private let serverKey = "mathcoach.server_url"
    private let webView: WKWebView = {
        let configuration = WKWebViewConfiguration()
        configuration.allowsInlineMediaPlayback = true
        configuration.mediaTypesRequiringUserActionForPlayback = []
        if #available(iOS 14.0, *) {
            configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        }
        return WKWebView(frame: .zero, configuration: configuration)
    }()
    private let progressView = UIProgressView(progressViewStyle: .bar)
    private var progressObservation: NSKeyValueObservation?
    private var currentURL: URL?
    private var errorAlertVisible = false

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "数学陪练"
        view.backgroundColor = UIColor(
            red: 252 / 255, green: 243 / 255, blue: 222 / 255, alpha: 1
        )
        configureNavigation()
        configureWebView()
        loadSavedServer()
    }

    private func configureNavigation() {
        navigationItem.rightBarButtonItems = [
            UIBarButtonItem(
                title: "设置",
                style: .plain,
                target: self,
                action: #selector(editServer)
            ),
            UIBarButtonItem(
                title: "刷新",
                style: .plain,
                target: self,
                action: #selector(reloadPage)
            ),
        ]
    }

    private func configureWebView() {
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.scrollView.contentInsetAdjustmentBehavior = .automatic
        progressView.progressTintColor = UIColor(
            red: 224 / 255, green: 112 / 255, blue: 88 / 255, alpha: 1
        )

        progressView.translatesAutoresizingMaskIntoConstraints = false
        webView.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(progressView)
        view.addSubview(webView)
        NSLayoutConstraint.activate([
            progressView.topAnchor.constraint(
                equalTo: view.safeAreaLayoutGuide.topAnchor
            ),
            progressView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            progressView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            progressView.heightAnchor.constraint(equalToConstant: 2),
            webView.topAnchor.constraint(equalTo: progressView.bottomAnchor),
            webView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            webView.bottomAnchor.constraint(
                equalTo: view.safeAreaLayoutGuide.bottomAnchor
            ),
        ])

        progressObservation = webView.observe(
            \.estimatedProgress, options: [.new]
        ) { [weak self] webView, _ in
            guard let self = self else { return }
            self.progressView.progress = Float(webView.estimatedProgress)
            self.progressView.isHidden = webView.estimatedProgress >= 1.0
        }
    }

    private func loadSavedServer() {
        if let saved = UserDefaults.standard.string(forKey: serverKey),
           let url = normalizedURL(saved) {
            load(url)
            return
        }
        showServerDialog(firstRun: true)
    }

    @objc private func editServer() {
        showServerDialog(firstRun: false)
    }

    @objc private func reloadPage() {
        if webView.url != nil {
            webView.reload()
        } else if let url = currentURL {
            webView.load(URLRequest(url: url))
        } else {
            showServerDialog(firstRun: true)
        }
    }

    private func showServerDialog(firstRun: Bool) {
        let alert = UIAlertController(
            title: "服务器地址",
            message: "填写运行 MathCoach 的电脑 HTTPS 地址。真机用局域网 IP，例如 https://192.168.1.10:8443；iOS 模拟器可用 https://127.0.0.1:8443。首次连接前请安装并完全信任本地 CA。",
            preferredStyle: .alert
        )
        alert.addTextField { field in
            field.placeholder = self.defaultServer
            field.text = UserDefaults.standard.string(
                forKey: self.serverKey
            ) ?? self.defaultServer
            field.keyboardType = .URL
            field.autocapitalizationType = .none
            field.autocorrectionType = .no
        }
        alert.addAction(UIAlertAction(
            title: "保存并加载", style: .default
        ) { [weak self] _ in
            guard let self = self else { return }
            let raw = alert.textFields?.first?.text ?? ""
            guard let url = self.normalizedURL(raw) else {
                self.showAlert(
                    title: "地址无效",
                    message: "请填写 https:// 开头的完整地址。"
                )
                return
            }
            self.load(url)
        })
        if firstRun {
            alert.addAction(UIAlertAction(
                title: "使用默认", style: .cancel
            ) { [weak self] _ in
                guard let self = self,
                      let url = self.normalizedURL(self.defaultServer)
                else { return }
                self.load(url)
            })
        } else {
            alert.addAction(UIAlertAction(title: "取消", style: .cancel))
        }
        present(alert, animated: true)
    }

    private func normalizedURL(_ raw: String) -> URL? {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty {
            return nil
        }
        let lower = text.lowercased()
        if lower.hasPrefix("http://") {
            return nil
        }
        if !lower.hasPrefix("https://") {
            text = "https://" + text
        }
        while text.hasSuffix("/") {
            text.removeLast()
        }
        guard let url = URL(string: text),
              let host = url.host,
              !host.isEmpty
        else {
            return nil
        }
        return url
    }

    private func load(_ url: URL) {
        currentURL = url
        errorAlertVisible = false
        UserDefaults.standard.set(url.absoluteString, forKey: serverKey)
        webView.load(URLRequest(url: url, timeoutInterval: 30))
    }

    private func showAlert(title: String, message: String) {
        guard !errorAlertVisible else { return }
        errorAlertVisible = true
        let alert = UIAlertController(
            title: title, message: message, preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(
            title: "重试", style: .default
        ) { [weak self] _ in
            self?.errorAlertVisible = false
            self?.reloadPage()
        })
        alert.addAction(UIAlertAction(
            title: "服务器设置", style: .default
        ) { [weak self] _ in
            self?.errorAlertVisible = false
            self?.showServerDialog(firstRun: false)
        })
        alert.addAction(UIAlertAction(
            title: "取消", style: .cancel
        ) { [weak self] _ in
            self?.errorAlertVisible = false
        })
        present(alert, animated: true)
    }

    // MARK: - WKNavigationDelegate

    func webView(
        _ webView: WKWebView,
        didStartProvisionalNavigation navigation: WKNavigation!
    ) {
        errorAlertVisible = false
        progressView.isHidden = false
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
        let scheme = url.scheme?.lowercased() ?? ""
        if scheme == "http" {
            decisionHandler(.cancel)
            let alert = UIAlertController(
                title: "仅支持 HTTPS",
                message: "应用不会加载明文 HTTP 地址。",
                preferredStyle: .alert
            )
            alert.addAction(UIAlertAction(title: "好", style: .default))
            present(alert, animated: true)
            return
        }
        if scheme != "https" {
            UIApplication.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        if let host = url.host,
           let currentHost = currentURL?.host,
           host != currentHost {
            UIApplication.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        if #available(iOS 14.5, *),
           let http = navigationResponse.response as? HTTPURLResponse,
           let disposition = http.value(
               forHTTPHeaderField: "Content-Disposition"
           ),
           disposition.lowercased().contains("attachment") {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    @available(iOS 14.5, *)
    func webView(
        _ webView: WKWebView,
        navigationResponse: WKNavigationResponse,
        didBecome download: WKDownload
    ) {
        download.delegate = self
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        handleNavigationError(error)
    }

    func webView(
        _ webView: WKWebView,
        didFail navigation: WKNavigation!,
        withError error: Error
    ) {
        handleNavigationError(error)
    }

    private func handleNavigationError(_ error: Error) {
        progressView.isHidden = true
        showAlert(
            title: "无法连接服务器",
            message: "请确认电脑与手机在同一局域网、已运行 scripts/serve_mobile.py 启动 HTTPS 服务、设备已完全信任本地 CA，并允许防火墙访问。\n\n\(error.localizedDescription)"
        )
    }

    // MARK: - WKUIDelegate

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = UIAlertController(
            title: nil, message: message, preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(
            title: "好", style: .default
        ) { _ in completionHandler() })
        present(alert, animated: true)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = UIAlertController(
            title: nil, message: message, preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(
            title: "确定", style: .default
        ) { _ in completionHandler(true) })
        alert.addAction(UIAlertAction(
            title: "取消", style: .cancel
        ) { _ in completionHandler(false) })
        present(alert, animated: true)
    }

    deinit {
        progressObservation?.invalidate()
    }
}

@available(iOS 14.5, *)
extension WebViewController: WKDownloadDelegate {
    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        let directory = FileManager.default.urls(
            for: .documentDirectory, in: .userDomainMask
        )[0]
        let target = directory.appendingPathComponent(suggestedFilename)
        try? FileManager.default.removeItem(at: target)
        completionHandler(target)
    }

    func downloadDidFinish(_ download: WKDownload) {
        let alert = UIAlertController(
            title: "下载完成",
            message: "文件已保存到 App 文档目录。",
            preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "好", style: .default))
        present(alert, animated: true)
    }

    func download(
        _ download: WKDownload,
        didFailWithError error: Error,
        resumeData: Data?
    ) {
        let alert = UIAlertController(
            title: "下载失败",
            message: error.localizedDescription,
            preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "好", style: .default))
        present(alert, animated: true)
    }
}
