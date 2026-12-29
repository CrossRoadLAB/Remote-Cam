package lab.remote.cam;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.MediaScannerConnection;
import android.net.ConnectivityManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.Settings;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.util.Arrays;
import java.util.Locale;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.IvParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Tutto quello che il motore Python chiede ad Android. */
public final class Host {
    static final String CH_ALERTS = "avvisi";
    static final String CH_SERVICE = "servizio";
    private static final String KEY_ALIAS = "remote_cam";

    private static Context app;
    private static String url;

    private Host() {}

    /** Avvia Python (una volta sola) e ritorna l'indirizzo dell'interfaccia. Non sul thread UI. */
    static synchronized String start(Context c) {
        if (url == null) {
            app = c.getApplicationContext();
            if (!Python.isStarted()) Python.start(new AndroidPlatform(app));
            url = main().callAttr("start", app.getFilesDir().getAbsolutePath()).toString();
            channels(app);
        }
        return url;
    }

    static PyObject main() {
        return Python.getInstance().getModule("main");
    }

    static void channels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(
                CH_ALERTS, url == null ? "Remote Cam" : t("Avvisi"), NotificationManager.IMPORTANCE_HIGH));
        NotificationChannel s = new NotificationChannel(
                CH_SERVICE, url == null ? "Remote Cam" : t("Salvo gli avvisi delle telecamere"), NotificationManager.IMPORTANCE_MIN);
        s.setShowBadge(false);
        nm.createNotificationChannel(s);
    }

    // ---- chiamate da Python (host.py)

    public static byte[] aes(String mode, byte[] key, byte[] iv, byte[] data) throws Exception {
        Cipher c = Cipher.getInstance(mode);
        SecretKeySpec k = new SecretKeySpec(key, "AES");
        if (iv == null) c.init(Cipher.DECRYPT_MODE, k);
        else c.init(Cipher.DECRYPT_MODE, k, new IvParameterSpec(iv));
        return c.doFinal(data);
    }

    private static SecretKey secretKey() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        SecretKey k = (SecretKey) ks.getKey(KEY_ALIAS, null);
        if (k != null) return k;
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build());
        return g.generateKey();
    }

    /** Cifra le credenziali con una chiave che resta nel chip sicuro del telefono. */
    public static String seal(String text) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, secretKey());
        byte[] body = c.doFinal(text.getBytes(StandardCharsets.UTF_8));
        byte[] iv = c.getIV();
        byte[] out = Arrays.copyOf(iv, iv.length + body.length);
        System.arraycopy(body, 0, out, iv.length, body.length);
        return Base64.encodeToString(out, Base64.NO_WRAP);
    }

    public static String unseal(String text) throws Exception {
        byte[] in = Base64.decode(text, Base64.NO_WRAP);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, secretKey(), new GCMParameterSpec(128, in, 0, 12));
        return new String(c.doFinal(in, 12, in.length - 12), StandardCharsets.UTF_8);
    }

    public static boolean unmetered() {
        ConnectivityManager cm = app.getSystemService(ConnectivityManager.class);
        return cm.getActiveNetwork() != null && !cm.isActiveNetworkMetered();
    }

    /** Da Android 11 un'app puo' scrivere i propri video in Movies senza permessi. */
    public static String galleryDir() {
        if (Build.VERSION.SDK_INT < 30) return "";
        return new File(Environment.getExternalStoragePublicDirectory(
                Environment.DIRECTORY_MOVIES), "Remote Cam").getAbsolutePath();
    }

    public static String version() throws Exception {
        return app.getPackageManager().getPackageInfo(app.getPackageName(), 0).versionName;
    }

    public static void scan(String path) {
        MediaScannerConnection.scanFile(app, new String[]{path}, null, null);
    }

    /**
     * Installa un aggiornamento dell'app stessa. Da Android 12 puo' avvenire senza conferma;
     * altrimenti la chiede InstallReceiver.
     */
    public static String install(String path) throws IOException {
        PackageManager pm = app.getPackageManager();
        if (!pm.canRequestPackageInstalls()) {
            app.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + app.getPackageName())).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return "permission";
        }
        PackageInstaller installer = pm.getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(app.getPackageName());
        if (Build.VERSION.SDK_INT >= 31) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        }
        int id = installer.createSession(params);
        File apk = new File(path);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (OutputStream out = session.openWrite("app", 0, apk.length())) {
                Files.copy(apk.toPath(), out);
                session.fsync(out);
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT
                    | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            session.commit(PendingIntent.getBroadcast(app, id,
                    new Intent(app, InstallReceiver.class), flags).getIntentSender());
        }
        return "";
    }

    public static boolean liveAvailable() {
        return P2p.available(app);
    }

    /** Lingua del telefono, es. it-IT. */
    public static String language() {
        return Locale.getDefault().toLanguageTag();
    }

    public static void log(String text) {
        Log.i("RemoteCam", text);
    }

    /** Testo nella lingua scelta. Solo dopo start(). */
    static String t(String italian) {
        return main().callAttr("text", italian).toString();
    }

    public static void reschedule() {
        SyncService.start(app);
    }

    public static void notifyAlert(String id, String title, String text, String photo) {
        Intent i = new Intent(app, MainActivity.class).putExtra("alert", id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent open = PendingIntent.getActivity(app, id.hashCode(), i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(app, CH_ALERTS)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(title).setContentText(text)
                .setContentIntent(open).setAutoCancel(true);
        Bitmap bmp = null;
        if (!photo.isEmpty()) {
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inSampleSize = 2;
            bmp = BitmapFactory.decodeFile(photo, o);
        }
        if (bmp != null) {
            b.setLargeIcon(bmp).setStyle(new Notification.BigPictureStyle().bigPicture(bmp));
        }
        app.getSystemService(NotificationManager.class).notify(id.hashCode(), b.build());
    }
}
