package lab.remote.cam;

import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.util.Log;
import android.view.Surface;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Locale;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/** Decodifica H.264/H.265 con l'hardware del telefono e disegna sullo schermo. */
final class VideoDecoder extends Thread {
    interface Listener {
        void onSize(int width, int height);

        /** Prima immagine davvero disegnata. */
        void onImage();

        void onUnsupported(String detail);
    }

    private static final int CODEC_H265 = 81;
    private static final int ATTEMPTS = 4;

    private static final class Frame {
        final byte[] data;
        final int codec, width, height;
        final boolean key;

        Frame(byte[] data, int codec, int width, int height, boolean key) {
            this.data = data;
            this.codec = codec;
            this.width = width;
            this.height = height;
            this.key = key;
        }
    }

    private final ArrayBlockingQueue<Frame> queue = new ArrayBlockingQueue<>(90);
    private final Surface surface;
    private final Listener listener;
    private volatile boolean running = true;
    private volatile boolean dropped;
    private MediaCodec codec;
    private int current, width, height, failures;
    private boolean image;

    VideoDecoder(Surface surface, Listener listener) {
        super("video");
        this.surface = surface;
        this.listener = listener;
    }

    void push(byte[] data, int codec, int width, int height, boolean key) {
        if (!queue.offer(new Frame(data, codec, width, height, key))) {
            queue.clear(); // troppo indietro: si riparte dal prossimo fotogramma completo
            dropped = true;
        }
    }

    void finish() {
        running = false;
        interrupt();
        try {
            join(1500); // la superficie si puo' liberare solo a decoder fermo
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    public void run() {
        boolean needKey = true;
        while (running) {
            try {
                Frame f = queue.poll(20, TimeUnit.MILLISECONDS);
                if (codec != null) drain();
                if (f == null) continue;
                if (dropped) {
                    dropped = false;
                    needKey = true;
                }
                if (needKey && !f.key) continue;
                if (f.key && (codec == null || f.codec != current || f.width != width || f.height != height)) {
                    open(f);
                }
                needKey = false;
                feed(f);
            } catch (InterruptedException e) {
                break;
            } catch (RuntimeException | IOException e) {
                String detail = e instanceof MediaCodec.CodecException
                        ? ((MediaCodec.CodecException) e).getDiagnosticInfo() : String.valueOf(e.getMessage());
                Log.w("RemoteCam", "Decoder, tentativo " + failures + ": " + detail, e);
                release();
                needKey = true;
                if (++failures == ATTEMPTS && running) {
                    listener.onUnsupported("[" + current + " " + width + "x" + height + " " + detail + "]");
                }
            }
        }
        release();
    }

    private void open(Frame f) throws IOException {
        release();
        current = f.codec;
        width = f.width;
        height = f.height;
        String mime = f.codec == CODEC_H265 ? "video/hevc" : "video/avc";
        MediaFormat format = MediaFormat.createVideoFormat(mime,
                width > 0 ? width : 1920, height > 0 ? height : 1080);
        // Android indica il decoder adatto a questa misura: certi telefoni in hardware non
        // reggono i 2304x1296 delle telecamere 2K. Gli altri tentativi sono di riserva:
        // con i parametri, poi le stesse due strade con il decoder software.
        boolean software = failures % ATTEMPTS >= 2, extended = failures % 2 == 1;
        if (extended) {
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 1024 * 1024);
            parameters(format, f);
        }
        String name = software ? softwareDecoder(mime)
                : new MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(
                        MediaFormat.createVideoFormat(mime, width > 0 ? width : 1920, height > 0 ? height : 1080));
        codec = name != null ? MediaCodec.createByCodecName(name) : MediaCodec.createDecoderByType(mime);
        Log.i("RemoteCam", "Decoder " + codec.getName() + " " + mime + " " + width + "x" + height
                + (extended ? " con parametri" : ""));
        codec.configure(format, surface, null, 0);
        codec.start();
    }

    private static String softwareDecoder(String mime) {
        for (MediaCodecInfo i : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            String n = i.getName().toLowerCase(Locale.ROOT);
            if (i.isEncoder() || !(n.startsWith("c2.android.") || n.startsWith("omx.google."))) continue;
            for (String type : i.getSupportedTypes()) {
                if (type.equalsIgnoreCase(mime)) return i.getName();
            }
        }
        return null;
    }

    /** Passa al decoder i parametri (VPS/SPS/PPS) che stanno all'inizio del fotogramma completo. */
    private static void parameters(MediaFormat format, Frame f) {
        boolean hevc = f.codec == CODEC_H265;
        ByteArrayOutputStream first = new ByteArrayOutputStream(), second = new ByteArrayOutputStream();
        byte[] d = f.data;
        int start = next(d, 0);
        while (start < d.length) {
            int end = next(d, start + 3);
            int head = start + (d[start + 2] == 1 ? 3 : 4);
            if (head >= d.length) break;
            int type = hevc ? (d[head] >> 1) & 0x3F : d[head] & 0x1F;
            if (hevc ? type >= 32 && type <= 34 : type == 7) first.write(d, start, end - start);
            else if (!hevc && type == 8) second.write(d, start, end - start);
            else if (hevc ? type < 32 : type >= 1 && type <= 5) break;
            start = end;
        }
        if (first.size() > 0) format.setByteBuffer("csd-0", ByteBuffer.wrap(first.toByteArray()));
        if (second.size() > 0) format.setByteBuffer("csd-1", ByteBuffer.wrap(second.toByteArray()));
    }

    /** Posizione del prossimo 00 00 01 (o 00 00 00 01), o la fine. */
    private static int next(byte[] d, int from) {
        for (int i = from; i + 3 < d.length; i++) {
            if (d[i] == 0 && d[i + 1] == 0 && (d[i + 2] == 1 || d[i + 2] == 0 && d[i + 3] == 1)) return i;
        }
        return d.length;
    }

    private void feed(Frame f) {
        for (int i = 0; i < 100 && running; i++) {
            int in = codec.dequeueInputBuffer(10_000);
            if (in >= 0) {
                ByteBuffer b = codec.getInputBuffer(in);
                b.clear();
                if (b.remaining() < f.data.length) {
                    throw new IllegalStateException("fotogramma di " + f.data.length + " byte, posto " + b.remaining());
                }
                b.put(f.data);
                codec.queueInputBuffer(in, 0, f.data.length, System.nanoTime() / 1000, 0);
                drain();
                return;
            }
            drain();
        }
        throw new IllegalStateException("decoder fermo");
    }

    private void drain() {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int out = codec.dequeueOutputBuffer(info, 0);
            if (out >= 0) {
                codec.releaseOutputBuffer(out, true);
                if (!image) {
                    image = true;
                    Log.i("RemoteCam", "Prima immagine");
                    listener.onImage();
                }
            } else if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat m = codec.getOutputFormat();
                int w = m.getInteger(MediaFormat.KEY_WIDTH), h = m.getInteger(MediaFormat.KEY_HEIGHT);
                if (m.containsKey("crop-right") && m.containsKey("crop-left")
                        && m.containsKey("crop-bottom") && m.containsKey("crop-top")) {
                    w = m.getInteger("crop-right") - m.getInteger("crop-left") + 1;
                    h = m.getInteger("crop-bottom") - m.getInteger("crop-top") + 1;
                }
                listener.onSize(w, h);
            } else if (out == MediaCodec.INFO_TRY_AGAIN_LATER) {
                return;
            }
        }
    }

    private void release() {
        if (codec == null) return;
        try {
            codec.stop();
        } catch (IllegalStateException ignored) {
            // gia' fermo per un errore
        }
        codec.release();
        codec = null;
    }
}
