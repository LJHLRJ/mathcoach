import BackgroundTasks
import Foundation

/// 可选的轻量后台检查：默认关闭，由系统 BGTaskScheduler 按预算调度。
///
/// 任务只对已保存的服务器执行一次 HTTPS 健康检查（/_stcore/health），
/// 使用 ephemeral 会话、短超时、无缓存与 Cookie，不读取或上传任何学习数据。
final class BackgroundRefreshManager {
    static let shared = BackgroundRefreshManager()
    static let taskIdentifier = "com.mathcoach.mobile.refresh"

    private let serverKey = "mathcoach.server_url"
    private let enabledKey = "mathcoach.bg_refresh.enabled"
    private let lastAtKey = "mathcoach.bg_refresh.last_at"
    private let lastOkKey = "mathcoach.bg_refresh.last_ok"
    private let lastLatencyKey = "mathcoach.bg_refresh.last_latency_ms"
    private let lastErrorKey = "mathcoach.bg_refresh.last_error"
    private let minimumInterval: TimeInterval = 60 * 60
    private let timeout: TimeInterval = 8
    private let healthPath = "/_stcore/health"

    private init() {}

    var isEnabled: Bool {
        UserDefaults.standard.bool(forKey: enabledKey)
    }

    /// 在 application(_:didFinishLaunchingWithOptions:) 完成前注册处理器。
    func register() {
        let registered = BGTaskScheduler.shared.register(
            forTaskWithIdentifier: Self.taskIdentifier,
            using: nil
        ) { [weak self] task in
            guard let refreshTask = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            self?.handle(refreshTask)
        }
        if !registered {
            NSLog("[MathCoachBg] background refresh task registration skipped")
        }
    }

    func setEnabled(_ enabled: Bool) {
        UserDefaults.standard.set(enabled, forKey: enabledKey)
        if enabled {
            scheduleNext()
        } else {
            cancelPending()
        }
    }

    /// 仅在用户开启时提交下一次系统调度请求；系统可能延后、合并或跳过。
    func scheduleNext() {
        guard isEnabled else { return }
        cancelPending()
        let request = BGAppRefreshTaskRequest(identifier: Self.taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: minimumInterval)
        do {
            try BGTaskScheduler.shared.submit(request)
        } catch {
            NSLog("[MathCoachBg] 无法提交后台检查任务：%@", error.localizedDescription)
        }
    }

    func cancelPending() {
        BGTaskScheduler.shared.cancel(
            taskRequestWithIdentifier: Self.taskIdentifier
        )
    }

    func statusText() -> String {
        let defaults = UserDefaults.standard
        let enabled = isEnabled
        var lines: [String] = []
        if enabled {
            lines.append("当前状态：已开启（由系统按约 60 分钟调度，可能延后或合并）")
            lines.append("系统调度：由 iOS 根据电量、使用习惯与预算决定，不保证准点执行")
        } else {
            lines.append("当前状态：已关闭（默认，不产生后台任务）")
        }
        let lastAt = defaults.double(forKey: lastAtKey)
        if lastAt <= 0 {
            lines.append("上次检查：尚未执行")
            return lines.joined(separator: "\n")
        }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_CN")
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        let time = formatter.string(
            from: Date(timeIntervalSince1970: lastAt)
        )
        if defaults.bool(forKey: lastOkKey) {
            let latency = defaults.integer(forKey: lastLatencyKey)
            lines.append("上次检查：\(time)，成功（\(latency) ms）")
        } else {
            let reason = defaults.string(forKey: lastErrorKey) ?? "未知错误"
            lines.append("上次检查：\(time)，失败（\(reason)）")
        }
        return lines.joined(separator: "\n")
    }

    private func handle(_ task: BGAppRefreshTask) {
        // 先排下一次，避免任务执行失败后后续不再调度
        scheduleNext()
        let session = makeSession()
        let completion = TaskCompletion(task: task)
        task.expirationHandler = {
            session.invalidateAndCancel()
            completion.finish(success: false)
        }
        guard let url = healthURL() else {
            record(ok: false, latencyMs: 0, error: "服务器地址无效或不是 HTTPS")
            NSLog("[MathCoachBg] background health check skipped: invalid server")
            session.finishTasksAndInvalidate()
            completion.finish(success: false)
            return
        }
        let started = Date()
        var request = URLRequest(
            url: url,
            cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: timeout
        )
        request.httpMethod = "GET"
        request.setValue("*/*", forHTTPHeaderField: "Accept")
        let dataTask = session.dataTask(with: request) { [weak self] _, response, error in
            let latency = Int(
                Date().timeIntervalSince(started) * 1000
            )
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            let ok = error == nil && status == 200
            if ok {
                self?.record(ok: true, latencyMs: latency, error: "")
                NSLog(
                    "[MathCoachBg] background health check ok latency_ms=\(latency)"
                )
            } else {
                let raw = error?.localizedDescription ?? "HTTP \(status)"
                let reason = self?.sanitize(raw) ?? "HTTP \(status)"
                self?.record(ok: false, latencyMs: latency, error: reason)
                NSLog(
                    "[MathCoachBg] background health check failed error=%@",
                    reason
                )
            }
            session.finishTasksAndInvalidate()
            completion.finish(success: ok)
        }
        completion.attach(dataTask)
        dataTask.resume()
    }

    private func makeSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = timeout
        configuration.timeoutIntervalForResource = timeout
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        configuration.urlCache = nil
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.waitsForConnectivity = false
        return URLSession(configuration: configuration)
    }

    private func healthURL() -> URL? {
        guard let raw = UserDefaults.standard.string(forKey: serverKey) else {
            return nil
        }
        var base = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        while base.hasSuffix("/") {
            base.removeLast()
        }
        guard !base.isEmpty,
              !base.contains("?"),
              !base.contains("#"),
              let url = URL(string: base + healthPath),
              url.scheme?.lowercased() == "https",
              let host = url.host,
              !host.isEmpty
        else {
            return nil
        }
        return url
    }

    private func record(ok: Bool, latencyMs: Int, error: String) {
        let defaults = UserDefaults.standard
        defaults.set(Date().timeIntervalSince1970, forKey: lastAtKey)
        defaults.set(ok, forKey: lastOkKey)
        defaults.set(ok ? max(0, latencyMs) : 0, forKey: lastLatencyKey)
        if ok {
            defaults.removeObject(forKey: lastErrorKey)
        } else {
            defaults.set(sanitize(error), forKey: lastErrorKey)
        }
    }

    private func sanitize(_ raw: String) -> String {
        let cleaned = raw
            .replacingOccurrences(of: "\n", with: " ")
            .replacingOccurrences(of: "\r", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.isEmpty {
            return "未知错误"
        }
        return String(cleaned.prefix(80))
    }
}

/// 保证后台任务只回调一次 setTaskCompleted，避免超时与网络回调竞态。
private final class TaskCompletion {
    private let lock = NSLock()
    private weak var task: BGAppRefreshTask?
    private var dataTask: URLSessionDataTask?
    private var finished = false

    init(task: BGAppRefreshTask) {
        self.task = task
    }

    func attach(_ task: URLSessionDataTask) {
        lock.lock()
        dataTask = task
        lock.unlock()
    }

    func finish(success: Bool) {
        lock.lock()
        if finished {
            lock.unlock()
            return
        }
        finished = true
        let pending = dataTask
        let activeTask = task
        lock.unlock()
        pending?.cancel()
        activeTask?.setTaskCompleted(success: success)
    }
}
