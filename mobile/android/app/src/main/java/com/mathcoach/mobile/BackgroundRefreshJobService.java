package com.mathcoach.mobile;

import android.app.job.JobParameters;
import android.app.job.JobService;
import android.os.SystemClock;
import android.util.Log;

import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.URLConnection;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.net.ssl.HttpsURLConnection;

/**
 * 可选的轻量后台健康检查任务：由系统 JobScheduler 调度，仅访问已保存服务器的
 * HTTPS 健康接口。单次请求、短超时、不重试，不读取或上传任何学习数据。
 */
public class BackgroundRefreshJobService extends JobService {

    private static final String TAG = "MathCoachBg";
    private static final int TIMEOUT_MS = 5000;
    private static final int MAX_RESPONSE_BYTES = 256;

    private final AtomicBoolean cancelled = new AtomicBoolean(false);
    private ExecutorService executor;
    private volatile Future<?> runningTask;
    private volatile HttpsURLConnection activeConnection;

    @Override
    public void onCreate() {
        super.onCreate();
        executor = Executors.newSingleThreadExecutor();
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        cancelled.set(false);
        if (executor == null || executor.isShutdown()) {
            return false;
        }
        runningTask = executor.submit(() -> {
            CheckResult result = checkHealth();
            if (!cancelled.get()) {
                BackgroundRefreshScheduler.recordResult(
                        this,
                        result.atMillis,
                        result.ok,
                        result.latencyMs,
                        result.error
                );
                jobFinished(params, false);
            }
        });
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        cancelled.set(true);
        HttpsURLConnection connection = activeConnection;
        if (connection != null) {
            try {
                connection.disconnect();
            } catch (RuntimeException ignored) {
                // 系统停止任务时只做尽力中断
            }
        }
        Future<?> task = runningTask;
        if (task != null) {
            task.cancel(true);
        }
        // 不请求系统重试，避免额外唤醒与耗电
        return false;
    }

    @Override
    public void onDestroy() {
        if (executor != null) {
            executor.shutdownNow();
        }
        super.onDestroy();
    }

    private CheckResult checkHealth() {
        long startedElapsed = SystemClock.elapsedRealtime();
        long startedWall = System.currentTimeMillis();
        String server = BackgroundRefreshScheduler.prefs(this)
                .getString(BackgroundRefreshScheduler.KEY_SERVER, null);
        String healthUrl = BackgroundRefreshScheduler.buildHealthUrl(server);
        if (healthUrl == null) {
            return new CheckResult(startedWall, false, 0L, "服务器地址无效或不是 HTTPS");
        }

        HttpsURLConnection connection = null;
        try {
            URL url = new URL(healthUrl);
            if (!"https".equalsIgnoreCase(url.getProtocol())) {
                return new CheckResult(startedWall, false, 0L, "仅支持 HTTPS");
            }
            URLConnection raw = url.openConnection();
            if (!(raw instanceof HttpsURLConnection)) {
                return new CheckResult(startedWall, false, 0L, "仅支持 HTTPS");
            }
            connection = (HttpsURLConnection) raw;
            activeConnection = connection;
            connection.setConnectTimeout(TIMEOUT_MS);
            connection.setReadTimeout(TIMEOUT_MS);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestMethod("GET");
            connection.setRequestProperty("Accept", "*/*");

            int code = connection.getResponseCode();
            long latency = Math.max(0L, SystemClock.elapsedRealtime() - startedElapsed);
            long now = System.currentTimeMillis();
            if (code != 200) {
                Log.w(TAG, "background health check http_status=" + code);
                return new CheckResult(now, false, latency, "HTTP " + code);
            }
            try (InputStream input = connection.getInputStream()) {
                byte[] buffer = new byte[64];
                int total = 0;
                while (total < MAX_RESPONSE_BYTES) {
                    int read = input.read(buffer);
                    if (read <= 0) {
                        break;
                    }
                    total += read;
                }
            }
            Log.i(TAG, "background health check ok latency_ms=" + latency);
            return new CheckResult(now, true, latency, "");
        } catch (IOException exc) {
            long latency = Math.max(0L, SystemClock.elapsedRealtime() - startedElapsed);
            String error = cancelled.get()
                    ? "任务被系统停止"
                    : exc.getClass().getSimpleName();
            Log.w(TAG, "background health check failed error=" + error);
            return new CheckResult(System.currentTimeMillis(), false, latency, error);
        } catch (RuntimeException exc) {
            long latency = Math.max(0L, SystemClock.elapsedRealtime() - startedElapsed);
            String error = exc.getClass().getSimpleName();
            Log.w(TAG, "background health check failed error=" + error);
            return new CheckResult(System.currentTimeMillis(), false, latency, error);
        } finally {
            if (connection != null) {
                if (activeConnection == connection) {
                    activeConnection = null;
                }
                try {
                    connection.disconnect();
                } catch (RuntimeException ignored) {
                    // 断开连接失败不影响任务结果
                }
            }
        }
    }

    private static final class CheckResult {
        final long atMillis;
        final boolean ok;
        final long latencyMs;
        final String error;

        CheckResult(long atMillis, boolean ok, long latencyMs, String error) {
            this.atMillis = atMillis;
            this.ok = ok;
            this.latencyMs = latencyMs;
            this.error = error;
        }
    }
}
