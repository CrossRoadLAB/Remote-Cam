package lab.remote.cam;

import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import android.os.Process;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** Trova la libreria P2P dentro l'app YI Home installata e ne tiene una copia privata. */
final class YiLibrary {
    private static final String YI_HOME = "com.ants360.yicamera.international";
    /** Impronta SHA-256 del certificato con cui YI firma la sua app: evita librerie di copie false. */
    private static final String YI_CERTIFICATE =
            "176126c3eff9d5e80d90cdc01afd3ca32c5125ec6df71f71fae83dfeca4f4283";
    private static final String NAME = "libPPPP_API.so";

    private YiLibrary() {}

    static File get(Context c) throws IOException {
        File copy = new File(c.getNoBackupFilesDir(), NAME);
        if (copy.length() > 0) return copy;
        ApplicationInfo yi = official(c.getPackageManager());
        if (yi == null) return null;
        List<String> apks = new ArrayList<>();
        apks.add(yi.sourceDir);
        if (yi.splitSourceDirs != null) Collections.addAll(apks, yi.splitSourceDirs);
        String[] abis = Process.is64Bit() ? Build.SUPPORTED_64_BIT_ABIS : Build.SUPPORTED_32_BIT_ABIS;
        for (String abi : abis) {
            for (String apk : apks) {
                try (ZipFile zip = new ZipFile(apk)) {
                    ZipEntry entry = zip.getEntry("lib/" + abi + "/" + NAME);
                    if (entry == null) continue;
                    File part = new File(copy.getPath() + ".tmp");
                    try (InputStream in = zip.getInputStream(entry)) {
                        Files.copy(in, part.toPath(), StandardCopyOption.REPLACE_EXISTING);
                    }
                    if (!part.setReadOnly() || !part.renameTo(copy)) throw new IOException("copia non riuscita");
                    return copy;
                }
            }
        }
        Log.w("RemoteCam", "YI Home c'e', ma senza la libreria per questo telefono");
        return null;
    }

    private static ApplicationInfo official(PackageManager pm) {
        try {
            Signature[] signatures;
            PackageInfo info;
            if (Build.VERSION.SDK_INT >= 28) {
                info = pm.getPackageInfo(YI_HOME, PackageManager.GET_SIGNING_CERTIFICATES);
                signatures = info.signingInfo.getApkContentsSigners();
            } else {
                info = pm.getPackageInfo(YI_HOME, PackageManager.GET_SIGNATURES);
                signatures = info.signatures;
            }
            if (signatures != null && signatures.length == 1
                    && YI_CERTIFICATE.equals(sha256(signatures[0].toByteArray()))) {
                return info.applicationInfo;
            }
            Log.w("RemoteCam", "L'app YI Home installata non e' quella ufficiale");
        } catch (PackageManager.NameNotFoundException | NoSuchAlgorithmException e) {
            Log.i("RemoteCam", "YI Home non installata");
        }
        return null;
    }

    private static String sha256(byte[] data) throws NoSuchAlgorithmException {
        StringBuilder s = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(data)) s.append(String.format("%02x", b));
        return s.toString();
    }
}
