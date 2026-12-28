package com.mathcoach.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JsResult;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * 最小 WebView 壳：加载局域网内运行的 MathCoach Streamlit 页面。
 *
 * <p>服务器地址保存在本机 SharedPreferences，首次启动和菜单均可修改。
 * 壳本身不保存学习数据，也不持有 AI 密钥。</p>
 */
public class MainActivity extends Activity {

    private static final String PREFS = BackgroundRefreshScheduler.PREFS;
    private static final String KEY_SERVER = BackgroundRefreshScheduler.KEY_SERVER;
    private static final String DEFAULT_SERVER = "https://10.0.2.2:8443";
    private static final int FILE_CHOOSER_REQUEST = 1001;

    private WebView webView;
    private ProgressBar progressBar;
    private String currentServer;
    private boolean errorDialogShown;
    private boolean pageLoading;
    private boolean reloadOnForeground;
    private ValueCallback<Uri[]> pendingFileChooser;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        // 图标由 assets/branding/mathcoach-mascot 生成并复制到 res/mipmap-*
        setTitle(R.string.app_name);
        buildContentView();

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        String saved = prefs.getString(KEY_SERVER, null);
        String normalized = normalizeUrl(saved);
        if (normalized == null) {
            showServerDialog(true);
        } else {
            loadServer(normalized);
        }
        BackgroundRefreshScheduler.ensureScheduledIfEnabled(this);
    }

    private void buildContentView() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);

        progressBar = new ProgressBar(
                this, null, android.R.attr.progressBarStyleHorizontal
        );
        progressBar.setMax(100);
        progressBar.setVisibility(View.GONE);
        root.addView(
                progressBar,
                new LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT, dp(3)
                )
        );

        webView = new WebView(this);
        webView.setBackgroundColor(0xFFFCF3DE);
        root.addView(
                webView,
                new LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.MATCH_PARENT
                )
        );
        setContentView(root);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        // 系统文件选择器返回 content:// 地址，需要允许 WebView 读取所选文件；
        // file:// 访问保持关闭，页面仍只加载 HTTPS。
        settings.setAllowContentAccess(true);
        // 页面必须全部走 HTTPS，禁止混合内容
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(
                    WebView view, WebResourceRequest request
            ) {
                return handleUrl(request.getUrl());
            }

            @Override
            public void onPageStarted(
                    WebView view, String url, Bitmap favicon
            ) {
                errorDialogShown = false;
                pageLoading = true;
                reloadOnForeground = false;
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(0);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                pageLoading = false;
                progressBar.setVisibility(View.GONE);
            }

            @Override
            public void onReceivedError(
                    WebView view,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (!request.isForMainFrame() || errorDialogShown) {
                    return;
                }
                errorDialogShown = true;
                pageLoading = false;
                progressBar.setVisibility(View.GONE);
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle(R.string.error_title)
                        .setMessage(getString(
                                R.string.error_message, error.getDescription()
                        ))
                        .setPositiveButton(
                                R.string.server_settings,
                                (dialog, which) -> showServerDialog(false)
                        )
                        .setNegativeButton(
                                R.string.retry,
                                (dialog, which) -> webView.reload()
                        )
                        .show();
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                progressBar.setProgress(newProgress);
                if (newProgress >= 100) {
                    pageLoading = false;
                }
                progressBar.setVisibility(
                        newProgress >= 100 ? View.GONE : View.VISIBLE
                );
            }

            @Override
            public boolean onJsAlert(
                    WebView view,
                    String url,
                    String message,
                    JsResult result
            ) {
                new AlertDialog.Builder(MainActivity.this)
                        .setMessage(message)
                        .setPositiveButton(
                                android.R.string.ok,
                                (dialog, which) -> result.confirm()
                        )
                        .setOnCancelListener(dialog -> result.cancel())
                        .show();
                return true;
            }

            @Override
            public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> filePathCallback,
                    FileChooserParams fileChooserParams
            ) {
                if (pendingFileChooser != null) {
                    pendingFileChooser.onReceiveValue(null);
                }
                pendingFileChooser = filePathCallback;
                Intent intent = buildFileChooserIntent(fileChooserParams);
                if (intent == null) {
                    pendingFileChooser = null;
                    filePathCallback.onReceiveValue(null);
                    return false;
                }
                try {
                    startActivityForResult(intent, FILE_CHOOSER_REQUEST);
                    return true;
                } catch (ActivityNotFoundException exc) {
                    pendingFileChooser = null;
                    filePathCallback.onReceiveValue(null);
                    Toast.makeText(
                            MainActivity.this,
                            R.string.file_picker_unavailable,
                            Toast.LENGTH_LONG
                    ).show();
                    return false;
                }
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(
                    String url,
                    String userAgent,
                    String contentDisposition,
                    String mimetype,
                    long contentLength
            ) {
                enqueueDownload(
                        url, userAgent, contentDisposition, mimetype
                );
            }
        });
    }

    private Intent buildFileChooserIntent(
            WebChromeClient.FileChooserParams params
    ) {
        if (params != null) {
            try {
                Intent intent = params.createIntent();
                if (intent != null) {
                    return intent;
                }
            } catch (RuntimeException ignored) {
                // 个别 ROM 的 createIntent 可能抛异常，回退到通用文档选择器
            }
        }
        Intent fallback = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        fallback.addCategory(Intent.CATEGORY_OPENABLE);
        fallback.setType("*/*");
        if (params != null
                && params.getMode()
                == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) {
            fallback.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        }
        return fallback;
    }

    @Override
    protected void onActivityResult(
            int requestCode, int resultCode, Intent data
    ) {
        if (requestCode == FILE_CHOOSER_REQUEST) {
            if (pendingFileChooser != null) {
                Uri[] result = WebChromeClient.FileChooserParams.parseResult(
                        resultCode, data
                );
                pendingFileChooser.onReceiveValue(result);
                pendingFileChooser = null;
            }
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    private boolean handleUrl(Uri uri) {
        String scheme = uri.getScheme() == null
                ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        if ("http".equals(scheme)) {
            Toast.makeText(this, R.string.https_only, Toast.LENGTH_LONG).show();
            return true;
        }
        if (!"https".equals(scheme)) {
            openExternal(uri);
            return true;
        }
        if (currentServer != null) {
            String currentHost = Uri.parse(currentServer).getHost();
            if (currentHost != null && currentHost.equals(uri.getHost())) {
                return false;
            }
            openExternal(uri);
            return true;
        }
        return false;
    }

    private void openExternal(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
        } catch (Exception ignored) {
            Toast.makeText(this, "无法打开链接", Toast.LENGTH_SHORT).show();
        }
    }

    private void enqueueDownload(
            String url,
            String userAgent,
            String contentDisposition,
            String mimetype
    ) {
        try {
            DownloadManager.Request request =
                    new DownloadManager.Request(Uri.parse(url));
            if (userAgent != null && !userAgent.isEmpty()) {
                request.addRequestHeader("User-Agent", userAgent);
            }
            String cookie = CookieManager.getInstance().getCookie(url);
            if (cookie != null && !cookie.isEmpty()) {
                request.addRequestHeader("Cookie", cookie);
            }
            if (mimetype != null && !mimetype.isEmpty()) {
                request.setMimeType(mimetype);
            }
            String fileName = URLUtil.guessFileName(
                    url, contentDisposition, mimetype
            );
            request.setDestinationInExternalFilesDir(
                    this, Environment.DIRECTORY_DOWNLOADS, fileName
            );
            request.setNotificationVisibility(
                    DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED
            );
            DownloadManager manager = (DownloadManager) getSystemService(
                    Context.DOWNLOAD_SERVICE
            );
            manager.enqueue(request);
            Toast.makeText(
                    this,
                    getString(R.string.download_started, fileName),
                    Toast.LENGTH_LONG
            ).show();
        } catch (Exception exc) {
            Toast.makeText(
                    this, R.string.download_failed, Toast.LENGTH_LONG
            ).show();
        }
    }

    private void showServerDialog(boolean firstRun) {
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setText(prefs.getString(KEY_SERVER, DEFAULT_SERVER));
        input.setHint(DEFAULT_SERVER);
        input.setSelectAllOnFocus(true);

        AlertDialog.Builder builder = new AlertDialog.Builder(this)
                .setTitle(R.string.server_title)
                .setMessage(R.string.server_hint)
                .setView(input)
                .setCancelable(!firstRun);
        builder.setPositiveButton(R.string.server_save, null);
        if (firstRun) {
            builder.setNegativeButton(
                    R.string.server_use_default,
                    (dialog, which) -> loadServer(DEFAULT_SERVER)
            );
        } else {
            builder.setNegativeButton(android.R.string.cancel, null);
        }
        AlertDialog dialog = builder.create();
        dialog.setOnShowListener(ignored ->
                dialog.getButton(AlertDialog.BUTTON_POSITIVE)
                        .setOnClickListener(button -> {
                            String normalized = normalizeUrl(
                                    input.getText().toString()
                            );
                            if (normalized == null) {
                                Toast.makeText(
                                        this,
                                        R.string.invalid_server,
                                        Toast.LENGTH_LONG
                                ).show();
                                return;
                            }
                            loadServer(normalized);
                            dialog.dismiss();
                        })
        );
        dialog.show();
    }

    private String normalizeUrl(String raw) {
        if (raw == null) {
            return null;
        }
        String value = raw.trim();
        if (value.isEmpty()) {
            return null;
        }
        String lower = value.toLowerCase(Locale.ROOT);
        if (lower.startsWith("http://")) {
            return null;
        }
        if (!lower.startsWith("https://")) {
            value = "https://" + value;
        }
        Uri uri = Uri.parse(value);
        String host = uri.getHost();
        if (host == null || host.isEmpty()) {
            return null;
        }
        while (value.endsWith("/")) {
            value = value.substring(0, value.length() - 1);
        }
        return value;
    }

    private void loadServer(String url) {
        currentServer = url;
        getSharedPreferences(PREFS, MODE_PRIVATE)
                .edit()
                .putString(KEY_SERVER, url)
                .apply();
        webView.loadUrl(url);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_server) {
            showServerDialog(false);
            return true;
        }
        if (id == R.id.action_reload) {
            String url = webView.getUrl();
            if (url == null && currentServer != null) {
                webView.loadUrl(currentServer);
            } else {
                webView.reload();
            }
            return true;
        }
        if (id == R.id.action_background) {
            showBackgroundDialog();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    private void showBackgroundDialog() {
        CheckBox toggle = new CheckBox(this);
        toggle.setText(R.string.bg_toggle_label);
        toggle.setChecked(BackgroundRefreshScheduler.isEnabled(this));

        LinearLayout container = new LinearLayout(this);
        container.setOrientation(LinearLayout.VERTICAL);
        container.setPadding(dp(24), dp(8), dp(24), 0);
        container.addView(toggle);

        String message = getString(R.string.bg_dialog_summary)
                + "\n\n" + backgroundStatusText();
        new AlertDialog.Builder(this)
                .setTitle(R.string.bg_dialog_title)
                .setMessage(message)
                .setView(container)
                .setPositiveButton(R.string.bg_save, (dialog, which) -> {
                    boolean wantEnabled = toggle.isChecked();
                    boolean scheduled = BackgroundRefreshScheduler.setEnabled(
                            this, wantEnabled
                    );
                    if (wantEnabled) {
                        Toast.makeText(
                                this,
                                scheduled
                                        ? R.string.bg_enabled
                                        : R.string.bg_enabled_schedule_failed,
                                Toast.LENGTH_LONG
                        ).show();
                    } else {
                        Toast.makeText(
                                this, R.string.bg_disabled, Toast.LENGTH_SHORT
                        ).show();
                    }
                })
                .setNeutralButton(
                        R.string.bg_guide_button,
                        (dialog, which) -> showBackgroundGuideDialog()
                )
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private String backgroundStatusText() {
        SharedPreferences prefs = BackgroundRefreshScheduler.prefs(this);
        boolean enabled = BackgroundRefreshScheduler.isEnabled(this);
        StringBuilder builder = new StringBuilder();
        builder.append(getString(
                R.string.bg_status_line,
                getString(enabled ? R.string.bg_status_on : R.string.bg_status_off)
        ));
        if (enabled) {
            builder.append('\n').append(getString(
                    R.string.bg_pending_line,
                    getString(BackgroundRefreshScheduler.isScheduled(this)
                            ? R.string.bg_pending_yes
                            : R.string.bg_pending_no)
            ));
        }
        long lastAt = prefs.getLong(
                BackgroundRefreshScheduler.KEY_LAST_AT, 0L
        );
        if (lastAt <= 0L) {
            builder.append('\n').append(getString(R.string.bg_last_none));
            return builder.toString();
        }
        String time = new SimpleDateFormat(
                "yyyy-MM-dd HH:mm", Locale.getDefault()
        ).format(new Date(lastAt));
        boolean ok = prefs.getBoolean(
                BackgroundRefreshScheduler.KEY_LAST_OK, false
        );
        if (ok) {
            long latency = prefs.getLong(
                    BackgroundRefreshScheduler.KEY_LAST_LATENCY_MS, 0L
            );
            builder.append('\n').append(getString(
                    R.string.bg_last_ok,
                    time,
                    (int) Math.min(latency, Integer.MAX_VALUE)
            ));
        } else {
            String reason = prefs.getString(
                    BackgroundRefreshScheduler.KEY_LAST_ERROR, ""
            );
            if (reason == null || reason.trim().isEmpty()) {
                reason = getString(R.string.bg_unknown_error);
            }
            builder.append('\n').append(getString(
                    R.string.bg_last_fail, time, reason
            ));
        }
        return builder.toString();
    }

    private void showBackgroundGuideDialog() {
        Intent vendorIntent = resolveVendorAutoStartIntent();
        List<String> labels = new ArrayList<>();
        labels.add(getString(R.string.bg_guide_battery));
        labels.add(getString(R.string.bg_guide_details));
        if (vendorIntent != null) {
            labels.add(getString(R.string.bg_guide_autostart));
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.bg_guide_title)
                .setMessage(R.string.bg_guide_message)
                .setItems(labels.toArray(new String[0]), (dialog, which) -> {
                    if (which == 0) {
                        openSystemIntent(new Intent(
                                Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS
                        ));
                    } else if (which == 1) {
                        openAppDetails();
                    } else if (vendorIntent != null) {
                        openSystemIntent(vendorIntent);
                    }
                })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void openSystemIntent(Intent intent) {
        try {
            startActivity(intent);
        } catch (RuntimeException exc) {
            Toast.makeText(
                    this, R.string.bg_guide_unavailable, Toast.LENGTH_LONG
            ).show();
            openAppDetails();
        }
    }

    private void openAppDetails() {
        try {
            startActivity(new Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:" + getPackageName())
            ));
        } catch (RuntimeException exc) {
            Toast.makeText(
                    this, R.string.bg_guide_unavailable, Toast.LENGTH_LONG
            ).show();
        }
    }

    /** 仅按厂商提供已知的系统设置入口；找不到时回退到应用详情，不自动修改系统配置。 */
    private Intent resolveVendorAutoStartIntent() {
        String manufacturer = Build.MANUFACTURER == null
                ? "" : Build.MANUFACTURER.toLowerCase(Locale.ROOT);
        List<ComponentName> candidates = new ArrayList<>();
        if (manufacturer.contains("huawei")) {
            candidates.add(new ComponentName(
                    "com.huawei.systemmanager",
                    "com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"
            ));
            candidates.add(new ComponentName(
                    "com.huawei.systemmanager",
                    "com.huawei.systemmanager.optimize.process.ProtectActivity"
            ));
        } else if (manufacturer.contains("honor")) {
            candidates.add(new ComponentName(
                    "com.hihonor.systemmanager",
                    "com.hihonor.systemmanager.startupmgr.ui.StartupNormalAppListActivity"
            ));
            candidates.add(new ComponentName(
                    "com.huawei.systemmanager",
                    "com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"
            ));
        } else if (manufacturer.contains("xiaomi")
                || manufacturer.contains("redmi")) {
            candidates.add(new ComponentName(
                    "com.miui.securitycenter",
                    "com.miui.permcenter.autostart.AutoStartManagementActivity"
            ));
        } else if (manufacturer.contains("oppo")
                || manufacturer.contains("realme")
                || manufacturer.contains("oneplus")) {
            candidates.add(new ComponentName(
                    "com.coloros.safecenter",
                    "com.coloros.safecenter.permission.startup.StartupAppListActivity"
            ));
            candidates.add(new ComponentName(
                    "com.oplus.safecenter",
                    "com.oplus.safecenter.permission.startup.StartupAppListActivity"
            ));
            candidates.add(new ComponentName(
                    "com.oneplus.security",
                    "com.oneplus.security.chainlaunch.view.ChainLaunchAppListActivity"
            ));
        } else if (manufacturer.contains("vivo")
                || manufacturer.contains("iqoo")) {
            candidates.add(new ComponentName(
                    "com.vivo.permissionmanager",
                    "com.vivo.permissionmanager.activity.BgStartUpManagerActivity"
            ));
            candidates.add(new ComponentName(
                    "com.iqoo.secure",
                    "com.iqoo.secure.ui.phoneoptimize.AddWhiteListActivity"
            ));
        }
        for (ComponentName component : candidates) {
            Intent intent = new Intent().setComponent(component);
            try {
                if (intent.resolveActivity(getPackageManager()) != null) {
                    return intent;
                }
            } catch (RuntimeException ignored) {
                // 某些 ROM 查询组件会抛异常，继续尝试下一个入口
            }
        }
        return null;
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (webView != null) {
            webView.resumeTimers();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
            if (reloadOnForeground) {
                reloadOnForeground = false;
                webView.reload();
            }
        }
    }

    @Override
    protected void onPause() {
        if (webView != null) {
            webView.onPause();
        }
        super.onPause();
    }

    @Override
    protected void onStop() {
        if (webView != null) {
            // 应用退到后台：暂停 WebView 定时器；未完成的加载不留在后台继续占用网络与电量
            webView.pauseTimers();
            if (pageLoading) {
                pageLoading = false;
                reloadOnForeground = true;
                webView.stopLoading();
                progressBar.setVisibility(View.GONE);
            }
        }
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.stopLoading();
            webView.loadUrl("about:blank");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
