#!/usr/bin/env python3
"""Run after 'npx cap add/sync android' and before Gradle. Safe to run repeatedly."""
import pathlib, re, sys

main = pathlib.Path('android/app/src/main')
if not main.is_dir():
    sys.exit('android/app/src/main not found: run this from the project root after "npx cap add android"')

# 1. styles.xml: full screen + draw into the camera cutout
p = main / 'res/values/styles.xml'
s = p.read_text(encoding='utf-8')
items = {'android:windowFullscreen': 'true', 'android:windowLayoutInDisplayCutoutMode': 'shortEdges'}
def style(m):
    head, body, tail = m.groups()
    for name, value in items.items():
        body = re.sub(r'\s*<item name="%s">[^<]*</item>' % name, '', body)
    add = ''.join('\n        <item name="%s">%s</item>' % kv for kv in items.items())
    return head + body.rstrip() + add + '\n    ' + tail
s, n = re.subn(r'(<style name="AppTheme(?:\.NoActionBar|\.NoActionBarLaunch)?"[^>]*>)(.*?)(</style>)', style, s, flags=re.S)
if not n:
    sys.exit('AppTheme not found in styles.xml')
p.write_text(s, encoding='utf-8')

# 2. AndroidManifest.xml: main activity orientation
p = main / 'AndroidManifest.xml'
s = p.read_text(encoding='utf-8')
def activity(m):
    tag = m.group(0)
    if 'MainActivity"' not in tag:
        return tag
    tag = re.sub(r'\s*android:screenOrientation="[^"]*"', '', tag)
    return tag.replace('<activity', '<activity\n            android:screenOrientation="user"', 1)
s = re.sub(r'<activity\b[^>]*>', activity, s)
if 'android:screenOrientation="user"' not in s:
    sys.exit('MainActivity not found in AndroidManifest.xml')
p.write_text(s, encoding='utf-8')

# 3. MainActivity.java
java = r'''package com.vkplayer.app;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebChromeClient;

public class MainActivity extends BridgeActivity {
    private ValueCallback<Uri[]> fileCallback;
    private ActivityResultLauncher<Intent> picker;
    private View fullView;
    private WebChromeClient.CustomViewCallback fullCallback;
    private OnBackPressedCallback backFromFull;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            WindowManager.LayoutParams lp = getWindow().getAttributes();
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(lp);
        }

        picker = registerForActivityResult(new ActivityResultContracts.StartActivityForResult(), result -> {
            if (fileCallback == null) return;
            Uri[] uris = null;
            Intent data = result.getData();
            if (result.getResultCode() == Activity.RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    uris = new Uri[data.getClipData().getItemCount()];
                    for (int i = 0; i < uris.length; i++) uris[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    uris = new Uri[] { data.getData() };
                }
            }
            fileCallback.onReceiveValue(uris);
            fileCallback = null;
        });

        final WebChromeClient chrome = new BridgeWebChromeClient(getBridge()) {
            // The document picker keeps real file names (the gallery picker gives numeric IDs)
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                String accept = String.join(",", params.getAcceptTypes());
                if (accept.isEmpty()) return super.onShowFileChooser(view, callback, params);
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                intent.setType("*/*");
                if (!accept.contains("srt")) {
                    intent.putExtra(Intent.EXTRA_MIME_TYPES,
                        new String[] { "video/*", "application/x-matroska", "application/octet-stream" });
                }
                try {
                    picker.launch(intent);
                } catch (Exception e) {
                    fileCallback = null;
                    return false;
                }
                return true;
            }

            // Capacitor cancels HTML fullscreen by default, so handle it here
            @Override
            public void onShowCustomView(View view, CustomViewCallback callback) {
                if (fullView != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                fullView = view;
                fullCallback = callback;
                view.setBackgroundColor(Color.BLACK);
                ((ViewGroup) getWindow().getDecorView()).addView(view, new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
                backFromFull.setEnabled(true);
                hideSystemBars();
            }

            @Override
            public void onHideCustomView() {
                if (fullView == null) return;
                ((ViewGroup) getWindow().getDecorView()).removeView(fullView);
                fullView = null;
                backFromFull.setEnabled(false);
                fullCallback.onCustomViewHidden();
                hideSystemBars();
            }
        };

        backFromFull = new OnBackPressedCallback(false) {
            @Override
            public void handleOnBackPressed() {
                chrome.onHideCustomView();
            }
        };
        getOnBackPressedDispatcher().addCallback(this, backFromFull);

        WebView web = getBridge().getWebView();
        web.setWebChromeClient(chrome);
        web.addJavascriptInterface(new Object() {
            @JavascriptInterface
            public void setOrientation(String mode) {
                final int o;
                if ("landscape".equals(mode)) o = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE;
                else if ("portrait".equals(mode)) o = ActivityInfo.SCREEN_ORIENTATION_PORTRAIT;
                else if ("sensor".equals(mode)) o = ActivityInfo.SCREEN_ORIENTATION_SENSOR;
                else o = ActivityInfo.SCREEN_ORIENTATION_USER;
                runOnUiThread(() -> setRequestedOrientation(o));
            }
        }, "VKNative");
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemBars();
    }

    @SuppressWarnings("deprecation")
    private void hideSystemBars() {
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            | View.SYSTEM_UI_FLAG_FULLSCREEN);
    }
}
'''
d = main / 'java/com/vkplayer/app'
d.mkdir(parents=True, exist_ok=True)
(d / 'MainActivity.java').write_text(java, encoding='utf-8')
print('VK Player Android patch applied')
