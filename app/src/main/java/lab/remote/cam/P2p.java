package lab.remote.cam;

import android.content.Context;
import android.os.SystemClock;
import android.util.Log;

import com.p2p.pppp_api.PPPP_APIs;

import java.io.File;
import java.io.IOException;

/** Collegamento diretto con la telecamera. Usato da live.py. */
public final class P2p {
    private static final int TIMEOUT = -3003;
    private static final int CHUNK = 256 * 1024;
    private static volatile boolean loaded;
    private static long lastTry;
    private static boolean initialized;
    private static volatile int lastError;
    private static volatile int open = -1;

    private P2p() {}

    /**
     * La libreria P2P e' di YI e non fa parte di questo progetto: si usa quella dell'app
     * ufficiale installata sullo stesso telefono. Senza, tutto funziona tranne la diretta.
     */
    static synchronized boolean available(Context c) {
        if (loaded) return true;
        long now = SystemClock.elapsedRealtime();
        if (lastTry != 0 && now - lastTry < 8000) return false;
        lastTry = now;
        try {
            File library = YiLibrary.get(c);
            if (library == null) return false;
            System.load(library.getAbsolutePath());
            loaded = true;
            Log.i("RemoteCam", "Libreria della diretta pronta");
        } catch (IOException | UnsatisfiedLinkError e) {
            Log.w("RemoteCam", "Diretta non disponibile", e);
        }
        return loaded;
    }

    public static int connect(String did, int flags, String server, String key) {
        if (!loaded) return -3001;
        synchronized (P2p.class) {
            if (!initialized) {
                int r = PPPP_APIs.PPPP_Initialize(new byte[]{0}, 12);
                Log.i("RemoteCam", "P2P avviato: " + r);
                initialized = true;
            }
        }
        int handle = PPPP_APIs.PPPP_Connect(did, (byte) flags, 0, server, key);
        if (handle >= 0) open = handle;
        return handle;
    }

    /** Legge esattamente size byte. Se il collegamento cade ritorna meno byte (vedi error()). */
    public static byte[] read(int handle, int channel, int size) {
        byte[] out = new byte[size];
        byte[] part = null;
        int done = 0;
        int[] n = new int[1];
        while (done < size && open == handle) {
            int want = Math.min(size - done, CHUNK);
            byte[] target = part;
            if (done == 0 && want == size) target = out;
            else if (part == null || part.length < want) target = part = new byte[want];
            n[0] = want;
            int r = PPPP_APIs.PPPP_Read(handle, (byte) channel, target, n, 1000);
            int got = Math.max(0, Math.min(n[0], want));
            if (r < 0 && r != TIMEOUT) {
                lastError = r;
                return new byte[0];
            }
            if (target != out && got > 0) System.arraycopy(target, 0, out, done, got);
            done += got;
        }
        return done == size ? out : new byte[0];
    }

    public static int write(int handle, int channel, byte[] data) {
        return PPPP_APIs.PPPP_Write(handle, (byte) channel, data, data.length);
    }

    public static int error() {
        return lastError;
    }

    public static void close(int handle) {
        open = -1;
        PPPP_APIs.PPPP_ForceClose(handle);
    }
}
