package com.mathcoach.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JsResult;
import android.webkit.URLUtil;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

import java.util.Locale;

/**
 * 最小 WebView 壳：加载局域网内运行的 MathCoach Streamlit 页面。
 *
 * <p>服务器地址保存在本机 SharedPreferences，首次启动和菜单均可修改。
 * 壳本身不保存学习数据，也不持有 AI 密钥。</p>
 */
public class MainActivity extends Activity {

    private static final String PREFS = "mathcoach_shell";
    private static final String KEY_SERVER = "server_url";
    private static final String DEFAULT_SERVER = "https://10.0.2.2:8443";

    private WebView webView;
    private ProgressBar progressBar;
    private String currentServer;
    private boolean errorDialogShown;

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
        settings.setAllowContentAccess(false);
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
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(0);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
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
        return super.onOptionsItemSelected(item);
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
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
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
