package com.mathcoach.mobile;

import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;

import java.util.Locale;
import java.util.concurrent.TimeUnit;

/**
 * 可选的轻量后台检查调度：默认关闭，开启后由系统 JobScheduler 按约 60 分钟调度。
 *
 * <p>只使用系统后台调度，不常驻、不使用前台服务、不申请唤醒锁或开机广播权限；
 * 系统可能合并或延后执行，应用不保证准点运行。</p>
 */
final class BackgroundRefreshScheduler {

    static final String PREFS = "mathcoach_shell";
    static final String KEY_SERVER = "server_url";
    static final String KEY_ENABLED = "bg_refresh_enabled";
    static final String KEY_LAST_AT = "bg_refresh_last_at";
    static final String KEY_LAST_OK = "bg_refresh_last_ok";
    static final String KEY_LAST_LATENCY_MS = "bg_refresh_last_latency_ms";
    static final String KEY_LAST_ERROR = "bg_refresh_last_error";

    static final String HEALTH_PATH = "/_stcore/health";
    static final int JOB_ID = 3101;
    static final long INTERVAL_MINUTES = 60L;
    static final long INTERVAL_MS = TimeUnit.MINUTES.toMillis(INTERVAL_MINUTES);

    private BackgroundRefreshScheduler() {
    }

    static SharedPreferences prefs(Context context) {
        return context.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    static boolean isEnabled(Context context) {
        return prefs(context).getBoolean(KEY_ENABLED, false);
    }

    /**
     * 保存开关状态并安排/取消系统任务。
     *
     * @return 开启时返回是否成功登记系统排程；关闭固定返回 true
     */
    static boolean setEnabled(Context context, boolean enabled) {
        prefs(context).edit().putBoolean(KEY_ENABLED, enabled).apply();
        if (enabled) {
            return schedule(context);
        }
        cancel(context);
        return true;
    }

    static boolean schedule(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getApplicationContext()
                .getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler == null) {
            return false;
        }
        try {
            if (scheduler.getPendingJob(JOB_ID) != null) {
                return true;
            }
            JobInfo job = new JobInfo.Builder(
                    JOB_ID,
                    new ComponentName(context.getApplicationContext(), BackgroundRefreshJobService.class)
            )
                    .setPeriodic(INTERVAL_MS)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setPrefetch(false)
                    .build();
            return scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS;
        } catch (RuntimeException exc) {
            return false;
        }
    }

    static void cancel(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getApplicationContext()
                .getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler != null) {
            scheduler.cancel(JOB_ID);
        }
    }

    static boolean isScheduled(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getApplicationContext()
                .getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler == null) {
            return false;
        }
        try {
            return scheduler.getPendingJob(JOB_ID) != null;
        } catch (RuntimeException exc) {
            return false;
        }
    }

    /** 应用启动时调用：仅在用户已开启时补齐系统排程，默认关闭时不产生任何调度。 */
    static void ensureScheduledIfEnabled(Context context) {
        if (isEnabled(context)) {
            schedule(context);
        }
    }

    /** 仅为已保存的 HTTPS 服务器构造健康检查地址；无效或非 HTTPS 返回 null。 */
    static String buildHealthUrl(String server) {
        if (server == null) {
            return null;
        }
        String base = server.trim();
        if (base.isEmpty() || base.contains("?") || base.contains("#")) {
            return null;
        }
        while (base.endsWith("/")) {
            base = base.substring(0, base.length() - 1);
        }
        Uri uri = Uri.parse(base);
        String scheme = uri.getScheme() == null
                ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        String host = uri.getHost();
        if (!"https".equals(scheme) || host == null || host.isEmpty()) {
            return null;
        }
        return base + HEALTH_PATH;
    }

    static void recordResult(
            Context context,
            long atMillis,
            boolean ok,
            long latencyMs,
            String error
    ) {
        SharedPreferences.Editor editor = prefs(context).edit()
                .putLong(KEY_LAST_AT, atMillis)
                .putBoolean(KEY_LAST_OK, ok)
                .putLong(KEY_LAST_LATENCY_MS, ok ? Math.max(0L, latencyMs) : 0L);
        if (ok) {
            editor.remove(KEY_LAST_ERROR);
        } else {
            editor.putString(KEY_LAST_ERROR, sanitizeError(error));
        }
        editor.apply();
    }

    static String sanitizeError(String error) {
        if (error == null) {
            return "未知错误";
        }
        String cleaned = error.replace('\n', ' ').replace('\r', ' ').trim();
        if (cleaned.isEmpty()) {
            return "未知错误";
        }
        return cleaned.length() > 80 ? cleaned.substring(0, 80) : cleaned;
    }
}
