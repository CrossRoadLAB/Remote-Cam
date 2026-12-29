package lab.remote.cam;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.util.Log;
import android.view.Gravity;
import android.view.PixelCopy;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** La diretta a schermo intero. I metodi on... pubblici li chiama live.py. */
public class LiveActivity extends Activity implements SurfaceHolder.Callback {
    private static final int HD = 1, SD = 2;

    private FrameLayout root;
    private SurfaceView screen;
    private LinearLayout bar;
    private TextView status, percent, title, sound, quality, retry;
    private ProgressBar loading;
    private float progress, progressLimit;
    private VideoDecoder video;
    private AudioDecoder audio;
    private Viewer viewer;
    private String uid, shotPath;
    private final HandlerThread shots = new HandlerThread("anteprima");
    private boolean soundOn, showing, visible;
    private int level = HD, videoWidth = 16, videoHeight = 9;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        uid = getIntent().getStringExtra("uid");
        shotPath = Host.main().callAttr("camera_shot_path", uid).toString();
        shots.start();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);
        root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);

        screen = new SurfaceView(this);
        root.addView(screen, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        root.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (r - l != or - ol || b - t != ob - ot) root.post(this::fit);
        });
        root.setOnClickListener(v -> {
            int next = bar.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE;
            bar.setVisibility(next);
            title.setVisibility(next);
        });

        status = label(17);
        status.setGravity(Gravity.CENTER);
        percent = label(34);
        percent.setGravity(Gravity.CENTER);
        loading = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        loading.setMax(1000);
        loading.setProgressTintList(ColorStateList.valueOf(0xFF7FCBB6));
        loading.setProgressBackgroundTintList(ColorStateList.valueOf(0xFF5B6864));
        retry = button(Host.t("Riprova"), v -> begin());
        retry.setVisibility(View.GONE);
        LinearLayout middle = new LinearLayout(this);
        middle.setOrientation(LinearLayout.VERTICAL);
        middle.setGravity(Gravity.CENTER);
        middle.setPadding(dp(32), 0, dp(32), 0);
        middle.addView(percent);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(220), dp(20));
        lp.setMargins(0, dp(8), 0, dp(10));
        middle.addView(loading, lp);
        middle.addView(status);
        LinearLayout.LayoutParams rp = new LinearLayout.LayoutParams(-2, dp(48));
        rp.topMargin = dp(20);
        middle.addView(retry, rp);
        root.addView(middle, new FrameLayout.LayoutParams(-1, -2, Gravity.CENTER));

        title = label(18);
        title.setText(Host.main().callAttr("camera_name", uid).toString());
        title.setShadowLayer(6, 0, 1, 0xFF000000);
        FrameLayout.LayoutParams tp = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.START);
        tp.setMargins(dp(20), dp(28), dp(20), 0);
        root.addView(title, tp);

        bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER);
        sound = button(Host.t("Audio"), v -> {
            soundOn = !soundOn;
            paint();
            call("live_sound", soundOn);
        });
        quality = button("HD", v -> {
            level = level == HD ? SD : HD;
            paint();
            call("live_quality", level);
        });
        for (TextView b : new TextView[]{sound, quality, button(Host.t("Chiudi"), v -> finish())}) {
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2, dp(48));
            p.setMargins(dp(6), 0, dp(6), 0);
            bar.addView(b, p);
        }
        FrameLayout.LayoutParams bp = new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM);
        bp.bottomMargin = dp(28);
        root.addView(bar, bp);
        setContentView(root);
        paint();
        screen.getHolder().addCallback(this);
    }

    // ---- sessione: vive quanto la superficie, quindi si ferma quando l'app va in secondo piano

    @Override
    public void surfaceCreated(SurfaceHolder h) {
        begin();
    }

    @Override
    public void surfaceChanged(SurfaceHolder h, int format, int w, int hgt) {
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder h) {
        end();
    }

    /** In pausa la superficie c'e' ancora: e' il momento per tenere l'ultima immagine. */
    @Override
    protected void onPause() {
        root.removeCallbacks(keepImage);
        CountDownLatch saved = saveImage();
        try {
            if (!saved.await(800, TimeUnit.MILLISECONDS)) Log.w("RemoteCam", "Anteprima in ritardo");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        shots.quitSafely();
        super.onDestroy();
    }

    /** Ogni tanto si salva comunque: se la copia finale non riesce, l'anteprima e' recente. */
    private final Runnable keepImage = new Runnable() {
        @Override
        public void run() {
            saveImage();
            root.postDelayed(this, 10_000);
        }
    };

    /** Copia quello che si vede nell'anteprima della telecamera; il risultato si apre a file scritto. */
    private CountDownLatch saveImage() {
        CountDownLatch done = new CountDownLatch(1);
        if (!visible || !screen.getHolder().getSurface().isValid()) {
            done.countDown();
            return done;
        }
        Bitmap image = Bitmap.createBitmap(640, Math.max(2, 640 * videoHeight / videoWidth),
                Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(screen, image, result -> {
                try {
                    if (result == PixelCopy.SUCCESS) write(image);
                    else Log.w("RemoteCam", "Anteprima, copia non riuscita: " + result);
                } catch (IOException | RuntimeException e) {
                    Log.w("RemoteCam", "Anteprima", e);
                } finally {
                    done.countDown();
                }
            }, new Handler(shots.getLooper()));
        } catch (IllegalArgumentException e) {
            Log.w("RemoteCam", "Anteprima", e);
            done.countDown();
        }
        return done;
    }

    private void write(Bitmap image) throws IOException {
        File part = new File(shotPath + ".tmp");
        try (FileOutputStream out = new FileOutputStream(part)) {
            image.compress(Bitmap.CompressFormat.JPEG, 85, out);
        }
        if (!part.renameTo(new File(shotPath))) throw new IOException("rinomina non riuscita");
        Log.i("RemoteCam", "Anteprima salvata");
    }

    private void begin() {
        end();
        showing = visible = false;
        retry.setVisibility(View.GONE);
        status.setVisibility(View.VISIBLE);
        status.setText(Host.t("Mi collego alla telecamera"));
        progress = 0;
        progressLimit = 3;
        showLoading(View.VISIBLE);
        root.removeCallbacks(tick);
        tick.run();
        video = new VideoDecoder(screen.getHolder().getSurface(), new VideoDecoder.Listener() {
            @Override
            public void onSize(int w, int h) {
                runOnUiThread(() -> {
                    videoWidth = w;
                    videoHeight = h;
                    fit();
                });
            }

            @Override
            public void onImage() {
                runOnUiThread(() -> {
                    visible = true;
                    root.removeCallbacks(keepImage);
                    root.postDelayed(keepImage, 1500);
                    status.setVisibility(View.GONE);
                    showLoading(View.GONE);
                });
            }

            @Override
            public void onUnsupported(String detail) {
                runOnUiThread(() -> stopWith(
                        Host.t("Il telefono non riesce ad aprire questo video") + "\n" + detail));
            }
        });
        video.start();
        audio = new AudioDecoder();
        viewer = new Viewer(this, video, audio);
        Host.main().callAttr("live_start", uid, viewer);
    }

    private void end() {
        if (viewer == null) return;
        root.removeCallbacks(keepImage);
        viewer.closed = true;
        viewer = null;
        Host.main().callAttr("live_stop");
        video.finish();
        audio.release();
    }

    private void stopWith(String message) {
        end();
        showLoading(View.GONE);
        status.setText(message);
        status.setVisibility(View.VISIBLE);
        retry.setVisibility(View.VISIBLE);
        bar.setVisibility(View.VISIBLE);
    }

    private void showLoading(int visibility) {
        percent.setVisibility(visibility);
        loading.setVisibility(visibility);
        if (visibility != View.VISIBLE) root.removeCallbacks(tick);
    }

    /** Le tappe sono vere (vedi live.py); tra una e l'altra la barra avanza piano. */
    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            progress += (progressLimit - progress) * 0.025f;
            loading.setProgress(Math.round(progress * 10));
            percent.setText(Math.round(progress) + "%");
            root.postDelayed(this, 100);
        }
    };

    /** I comandi arrivano solo a video avviato: prima non c'e' ancora una sessione. */
    private void call(String name, Object value) {
        if (viewer != null && showing) Host.main().callAttr(name, value);
    }

    private void firstFrame() {
        showing = true;
        progress = Math.max(progress, 95);
        progressLimit = 99;
        if (soundOn) call("live_sound", true);
        if (level != HD) call("live_quality", level);
    }

    /** Quello che vede Python. Dopo la chiusura ignora tutto: puo' arrivare ancora qualcosa. */
    public static final class Viewer {
        private final LiveActivity a;
        private final VideoDecoder video;
        private final AudioDecoder audio;
        private boolean first = true;
        volatile boolean closed;

        Viewer(LiveActivity a, VideoDecoder video, AudioDecoder audio) {
            this.a = a;
            this.video = video;
            this.audio = audio;
        }

        private void ui(Runnable r) {
            a.runOnUiThread(() -> {
                if (!closed) r.run();
            });
        }

        /** Schermo gia' chiuso: la sessione deve fermarsi, a qualunque punto sia. */
        public boolean isClosed() {
            return closed;
        }

        public void onProgress(int reached, int limit) {
            ui(() -> {
                a.progress = Math.max(a.progress, reached);
                a.progressLimit = limit;
            });
        }

        public void onStatus(String text) {
            ui(() -> a.status.setText(text));
        }

        public void onVideo(byte[] data, int codec, int width, int height, boolean key) {
            if (closed) return;
            if (first && key) {
                first = false;
                ui(a::firstFrame);
            }
            video.push(data, codec, width, height, key);
        }

        public void onAudio(byte[] data) {
            if (!closed && a.soundOn) audio.push(data);
        }

        public void onEnd(String error) {
            ui(() -> {
                if (error.isEmpty()) a.finish();
                else a.stopWith(error);
            });
        }
    }

    // ---- aspetto

    /** Tiene le proporzioni del video dentro lo schermo. */
    private void fit() {
        int w = root.getWidth(), h = root.getHeight();
        if (w == 0 || h == 0) return;
        FrameLayout.LayoutParams p = (FrameLayout.LayoutParams) screen.getLayoutParams();
        if ((long) w * videoHeight > (long) h * videoWidth) {
            p.height = h;
            p.width = (int) ((long) h * videoWidth / videoHeight);
        } else {
            p.width = w;
            p.height = (int) ((long) w * videoHeight / videoWidth);
        }
        screen.setLayoutParams(p);
    }

    private void paint() {
        background(sound, soundOn);
        quality.setText(level == HD ? "HD" : "SD");
    }

    private static void background(TextView v, boolean on) {
        GradientDrawable g = new GradientDrawable();
        g.setCornerRadius(v.getResources().getDisplayMetrics().density * 24);
        g.setColor(on ? 0xFFF2F4F1 : 0xB3202B27);
        v.setBackground(g);
        v.setTextColor(on ? 0xFF17211E : 0xFFFFFFFF);
    }

    private TextView label(int size) {
        TextView v = new TextView(this);
        v.setTextColor(0xFFFFFFFF);
        v.setTextSize(size);
        return v;
    }

    private TextView button(String text, View.OnClickListener l) {
        TextView v = label(16);
        v.setText(text);
        v.setGravity(Gravity.CENTER);
        v.setMinWidth(dp(76));
        v.setPadding(dp(20), 0, dp(20), 0);
        v.setOnClickListener(l);
        background(v, false);
        return v;
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }
}
