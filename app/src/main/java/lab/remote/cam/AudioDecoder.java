package lab.remote.cam;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.util.Log;

import java.io.IOException;
import java.nio.ByteBuffer;

/** Audio della diretta: AAC con intestazione ADTS. Usato da un solo thread. */
final class AudioDecoder {
    private static final int[] RATES = {96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050,
            16000, 12000, 11025, 8000, 7350};
    private MediaCodec codec;
    private AudioTrack track;
    private boolean broken;

    synchronized void push(byte[] d) {
        if (broken) return;
        try {
            int p = 0;
            while (p + 7 <= d.length) {
                if ((d[p] & 0xFF) != 0xFF || (d[p + 1] & 0xF0) != 0xF0) {
                    p++;
                    continue;
                }
                int size = (d[p + 3] & 3) << 11 | (d[p + 4] & 0xFF) << 3 | (d[p + 5] & 0xFF) >> 5;
                int head = (d[p + 1] & 1) == 1 ? 7 : 9;
                if (size <= head || p + size > d.length) return;
                if (codec == null) open(d, p);
                decode(d, p + head, size - head);
                p += size;
            }
        } catch (IOException | RuntimeException e) {
            Log.w("RemoteCam", "Audio", e);
            release();
            broken = true;
        }
    }

    private void open(byte[] d, int p) throws IOException {
        int object = ((d[p + 2] & 0xC0) >> 6) + 1;
        int rate = (d[p + 2] & 0x3C) >> 2;
        int channels = (d[p + 2] & 1) << 2 | (d[p + 3] & 0xC0) >> 6;
        if (rate >= RATES.length) throw new IOException("frequenza audio " + rate);
        MediaFormat f = MediaFormat.createAudioFormat("audio/mp4a-latm", RATES[rate], Math.max(1, channels));
        f.setByteBuffer("csd-0", ByteBuffer.wrap(new byte[]{
                (byte) (object << 3 | rate >> 1), (byte) ((rate & 1) << 7 | channels << 3)}));
        codec = MediaCodec.createDecoderByType("audio/mp4a-latm");
        codec.configure(f, null, null, 0);
        codec.start();
        Log.i("RemoteCam", "Audio " + RATES[rate] + " Hz, canali " + channels);
    }

    private void decode(byte[] d, int from, int size) {
        int in = codec.dequeueInputBuffer(20_000);
        if (in >= 0) {
            ByteBuffer b = codec.getInputBuffer(in);
            b.clear();
            b.put(d, from, size);
            codec.queueInputBuffer(in, 0, size, System.nanoTime() / 1000, 0);
        }
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int out;
        while ((out = codec.dequeueOutputBuffer(info, 0)) != MediaCodec.INFO_TRY_AGAIN_LATER) {
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                play(codec.getOutputFormat());
            } else if (out >= 0) {
                if (track == null) play(codec.getOutputFormat());
                ByteBuffer pcm = codec.getOutputBuffer(out);
                pcm.position(info.offset).limit(info.offset + info.size);
                // Senza attesa: se si accumula ritardo e' meglio perdere un attimo di audio.
                track.write(pcm, info.size, AudioTrack.WRITE_NON_BLOCKING);
                codec.releaseOutputBuffer(out, false);
            }
        }
    }

    private void play(MediaFormat f) {
        if (track != null) track.release();
        int rate = f.getInteger(MediaFormat.KEY_SAMPLE_RATE);
        int mask = f.getInteger(MediaFormat.KEY_CHANNEL_COUNT) == 1
                ? AudioFormat.CHANNEL_OUT_MONO : AudioFormat.CHANNEL_OUT_STEREO;
        int min = AudioTrack.getMinBufferSize(rate, mask, AudioFormat.ENCODING_PCM_16BIT);
        track = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(new AudioFormat.Builder().setSampleRate(rate).setChannelMask(mask)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                .setBufferSizeInBytes(Math.max(min, rate)).build();
        track.play();
    }

    synchronized void release() {
        if (codec != null) codec.release();
        if (track != null) track.release();
        codec = null;
        track = null;
    }
}
