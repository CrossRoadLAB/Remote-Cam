package lab.remote.cam;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/** Ogni pochi minuti chiede al motore Python di salvare i nuovi avvisi. */
public class SyncService extends Service {
    private static final String TAG = "RemoteCam";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final AtomicBoolean busy = new AtomicBoolean();

    static void start(Context c) {
        try {
            c.startForegroundService(new Intent(c, SyncService.class));
        } catch (RuntimeException e) {
            // Android puo' vietare l'avvio dal background: si riprova alla prossima apertura.
            Log.w(TAG, "Servizio non avviato", e);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Host.channels(this);
        Notification n = notification("Remote Cam");
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(1, n);
        }
        if (busy.compareAndSet(false, true)) {
            PowerManager.WakeLock lock = getSystemService(PowerManager.class)
                    .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "remotecam:sync");
            lock.acquire(10 * 60 * 1000L);
            worker.execute(() -> work(lock));
        }
        return START_STICKY;
    }

    private Notification notification(String text) {
        PendingIntent open = PendingIntent.getActivity(this, 0,
                new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, Host.CH_SERVICE)
                .setSmallIcon(R.drawable.ic_stat).setContentTitle(text)
                .setContentIntent(open).setOngoing(true).build();
    }

    private void work(PowerManager.WakeLock lock) {
        int minutes = 5;
        boolean active = true;
        try {
            Host.start(this);
            active = Host.main().callAttr("logged_in").toBoolean();
            minutes = Host.main().callAttr("interval_minutes").toInt();
            if (active) {
                // Il testo tradotto c'e' solo dopo l'avvio di Python.
                getSystemService(NotificationManager.class).notify(1,
                        notification(Host.t("Salvo gli avvisi delle telecamere")));
                schedule(minutes); // prima di lavorare: se il processo muore si riparte
                Host.main().callAttr("sync_once");
            }
        } catch (RuntimeException e) {
            Log.e(TAG, "Sincronizzazione fallita", e);
        } finally {
            busy.set(false);
            if (active) schedule(minutes);
            else stopSelf();
            if (lock.isHeld()) lock.release();
        }
    }

    private void schedule(int minutes) {
        PendingIntent p = PendingIntent.getForegroundService(this, 2,
                new Intent(this, SyncService.class), PendingIntent.FLAG_IMMUTABLE);
        getSystemService(AlarmManager.class).setAndAllowWhileIdle(
                AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + minutes * 60_000L, p);
    }

    @Override
    public void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
