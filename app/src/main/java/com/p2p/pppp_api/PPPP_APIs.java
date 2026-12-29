package com.p2p.pppp_api;

/**
 * Dichiarazioni dei comandi della libreria P2P (libPPPP_API.so).
 * Nome del pacchetto e dei metodi sono obbligati: e' cosi' che Android li collega.
 */
public class PPPP_APIs {
    public static native int PPPP_Initialize(byte[] server, int maxSessions);

    public static native int PPPP_Connect(String did, byte flags, int udpPort, String server, String key);

    public static native int PPPP_Read(int handle, byte channel, byte[] buffer, int[] size, int timeoutMs);

    public static native int PPPP_Write(int handle, byte channel, byte[] data, int size);

    public static native int PPPP_ForceClose(int handle);

    // La libreria puo' chiamare questi due.
    public void onIncomingConnectionCallback() {
    }

    public void onR2PMPCallback(int value) {
    }
}
