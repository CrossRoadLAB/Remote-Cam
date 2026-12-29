package lab.remote.cam;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Riparte dopo il riavvio del telefono o un aggiornamento dell'app. */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        SyncService.start(c);
    }
}
