package lab.remote.cam;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.ContentUris;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.PowerManager;
import android.provider.MediaStore;
import android.provider.Settings;
import android.webkit.JavascriptInterface;
import android.webkit.JsResult;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.util.List;
import java.util.ArrayList;

public class MainActivity extends Activity {
    private WebView web;
    private String base;
    private String pendingAlert;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Host.channels(this);
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.bg));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return base == null || !r.getUrl().toString().startsWith(base);
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                openPending();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            /** Conferme come finestre dell'app, senza l'indirizzo interno nel titolo. */
            @Override
            public boolean onJsConfirm(WebView v, String url, String message, JsResult result) {
                if (isFinishing()) return false;
                new AlertDialog.Builder(MainActivity.this).setMessage(message)
                        .setPositiveButton(Host.t("Conferma"), (d, w) -> result.confirm())
                        .setNegativeButton(Host.t("Annulla"), (d, w) -> result.cancel())
                        .setOnCancelListener(d -> result.cancel()).show();
                return true;
            }
        });
        setContentView(web);
        pendingAlert = getIntent().getStringExtra("alert");
        askPermissions();
        new Thread(() -> {
            try {
                String u = Host.start(this);
                runOnUiThread(() -> {
                    base = u;
                    web.loadUrl(u);
                    SyncService.start(this);
                });
            } catch (RuntimeException e) {
                runOnUiThread(() -> new AlertDialog.Builder(this).setTitle("Avvio non riuscito")
                        .setMessage(String.valueOf(e)).setPositiveButton("Chiudi", null).show());
            }
        }).start();
    }

    /**
     * Ogni permesso si chiede una volta sola. Richiederlo a ogni avvio, dopo un rifiuto, fa
     * lampeggiare la finestra di Android, che si chiude da sola.
     */
    private void askPermissions() {
        // I video servono a riconoscere quelli gia' in Galleria dopo una reinstallazione.
        String[] wanted = Build.VERSION.SDK_INT >= 33
                ? new String[]{Manifest.permission.POST_NOTIFICATIONS, Manifest.permission.READ_MEDIA_VIDEO}
                : new String[]{Manifest.permission.READ_EXTERNAL_STORAGE};
        SharedPreferences asked = getSharedPreferences("permessi", MODE_PRIVATE);
        List<String> missing = new ArrayList<>();
        for (String p : wanted) {
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED && !asked.getBoolean(p, false)) {
                missing.add(p);
            }
        }
        if (!missing.isEmpty()) requestPermissions(missing.toArray(new String[0]), 1);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        // Con una richiesta interrotta l'elenco e' vuoto: si richiede al prossimo avvio.
        SharedPreferences.Editor asked = getSharedPreferences("permessi", MODE_PRIVATE).edit();
        for (String p : permissions) asked.putBoolean(p, true);
        asked.apply();
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        pendingAlert = i.getStringExtra("alert");
        openPending();
    }

    private void openPending() {
        if (pendingAlert == null || base == null) return;
        web.evaluateJavascript("window.openAlert && openAlert(" + JSONObject.quote(pendingAlert) + ")", null);
        pendingAlert = null;
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        if (base != null) web.evaluateJavascript("window.onShow && onShow()", null);
    }

    @Override
    protected void onPause() {
        web.evaluateJavascript("document.querySelectorAll('video').forEach(v => v.pause())", null);
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("window.goBack ? goBack() : false", handled -> {
            if (!"true".equals(handled)) finish();
        });
    }

    private void toast(String s) {
        runOnUiThread(() -> Toast.makeText(this, s, Toast.LENGTH_LONG).show());
    }

    /** Cerca in Galleria un file per colonna (percorso o nome), altrimenti null. */
    private Uri find(boolean video, String column, String value) {
        Uri all = video ? MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                : MediaStore.Images.Media.EXTERNAL_CONTENT_URI;
        try (Cursor c = getContentResolver().query(all, new String[]{MediaStore.MediaColumns._ID},
                column + "=?", new String[]{value}, null)) {
            return c != null && c.moveToFirst() ? ContentUris.withAppendedId(all, c.getLong(0)) : null;
        }
    }

    /**
     * Mette foto o video in Galleria e ritorna l'indirizzo, oppure null (con spiegazione a video).
     * I video si spostano; di una foto si fa una copia sola, anche premendo piu' volte.
     */
    private Uri export(String id, String what) {
        boolean video = what.equals("video");
        String path = Host.main().callAttr(video ? "to_gallery" : "media_path",
                video ? new Object[]{id} : new Object[]{id, what}).toString();
        if (path.isEmpty()) {
            toast(Host.t("File non ancora scaricato"));
            return null;
        }
        File f = new File(path);
        Uri existing = find(video, MediaStore.MediaColumns.DATA, path);
        if (existing == null) existing = find(video, MediaStore.MediaColumns.DISPLAY_NAME, f.getName());
        if (existing != null) return existing;
        if (Build.VERSION.SDK_INT < 29) {
            toast(Host.t("Salvataggio non riuscito") + " (Android < 10)");
            return null;
        }
        ContentValues v = new ContentValues();
        v.put(MediaStore.MediaColumns.DISPLAY_NAME, f.getName());
        v.put(MediaStore.MediaColumns.MIME_TYPE,
                !video ? "image/jpeg" : path.endsWith(".ts") ? "video/mp2t" : "video/mp4");
        v.put(MediaStore.MediaColumns.RELATIVE_PATH,
                (video ? Environment.DIRECTORY_MOVIES : Environment.DIRECTORY_PICTURES) + "/Remote Cam");
        Uri uri = getContentResolver().insert(video ? MediaStore.Video.Media.EXTERNAL_CONTENT_URI
                : MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
        if (uri == null) {
            toast(Host.t("Salvataggio non riuscito"));
            return null;
        }
        try (OutputStream out = getContentResolver().openOutputStream(uri)) {
            Files.copy(f.toPath(), out);
            return uri;
        } catch (IOException e) {
            getContentResolver().delete(uri, null, null);
            toast(Host.t("Salvataggio non riuscito"));
            return null;
        }
    }

    /** Pulsanti dell'interfaccia che hanno bisogno di Android. */
    private class Bridge {
        @JavascriptInterface
        public void live(String uid) {
            startActivity(new Intent(MainActivity.this, LiveActivity.class).putExtra("uid", uid));
        }

        @JavascriptInterface
        public void play(String id) {
            String path = Host.main().callAttr("media_path", id, "video").toString();
            startActivity(new Intent(MainActivity.this, PlayerActivity.class).putExtra("path", path));
        }

        @JavascriptInterface
        public void save(String id, String what) {
            if (export(id, what) != null) toast(Host.t("Salvato in Galleria, album Remote Cam"));
        }

        @JavascriptInterface
        public void share(String id, String what) {
            Uri uri = export(id, what);
            if (uri == null) return;
            startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND)
                    .setType(what.equals("video") ? "video/*" : "image/*")
                    .putExtra(Intent.EXTRA_STREAM, uri)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), Host.t("Condividi")));
        }

        /** Falso se Android ha spento le notifiche dell'app o il canale degli avvisi. */
        @JavascriptInterface
        public boolean notificationsOn() {
            NotificationManager nm = getSystemService(NotificationManager.class);
            NotificationChannel ch = nm.getNotificationChannel(Host.CH_ALERTS);
            return nm.areNotificationsEnabled()
                    && (ch == null || ch.getImportance() != NotificationManager.IMPORTANCE_NONE);
        }

        @JavascriptInterface
        public void openNotifications() {
            startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
        }

        @JavascriptInterface
        public void testNotification() {
            Host.main().callAttr("test_notify");
        }

        @JavascriptInterface
        public boolean batteryFree() {
            return getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName());
        }

        @SuppressLint("BatteryLife")
        @JavascriptInterface
        public void askBattery() {
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:" + getPackageName())));
        }
    }
}
