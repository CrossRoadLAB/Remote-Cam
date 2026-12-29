# Remote Cam

**App Android libera per le telecamere YI Home: avvisi salvati sul telefono, diretta, niente pubblicità.**

[English](README.en.md) · [Scarica l'APK](../../releases/latest)

<p>
<img src="docs/avvisi.png" width="24%" alt="Elenco degli avvisi">
<img src="docs/diretta.png" width="24%" alt="Sezione In diretta">
<img src="docs/avviso.png" width="24%" alt="Un avviso con il video">
<img src="docs/impostazioni.png" width="24%" alt="Impostazioni">
</p>

*Le immagini delle schermate sono dimostrative.*

## Perché è nata

Ho delle telecamere YI Home e volevo una cosa semplice: rivedere gli avvisi. Con l'app ufficiale, tra pubblicità e malfunzionamenti, era diventato difficile proprio questo.

Remote Cam è nata per rimettere al centro la funzione che serve davvero. Lavora in background, scarica foto e video degli avvisi e li **salva sul telefono**, così restano tuoi e si guardano anche senza rete. Il resto (diretta, notifiche, lingue) è arrivato di conseguenza.

## Prima di iniziare: serve YI Home

Remote Cam **non sostituisce del tutto l'app ufficiale** [YI Home](https://play.google.com/store/apps/details?id=com.ants360.yicamera.international), che resta necessaria per:

1. **creare l'account** YI, con email e password;
2. **registrare le telecamere**: collegarle al Wi-Fi e associarle all'account;
3. **vedere la diretta**: Remote Cam usa la libreria di collegamento contenuta in YI Home, che quindi va installata sullo stesso telefono almeno la prima volta.

Poi entri in Remote Cam con la **stessa email e password** e trovi le tue telecamere. Funziona con qualsiasi account YI, non solo con quello di chi l'ha scritta. L'accesso con Google, Apple o altri servizi non è supportato.

## Cosa fa

- **Avvisi:** controlla ogni 1, 5, 15 o 30 minuti e salva foto e video. Filtri per giorno, telecamera e tipo; preferiti; riproduzione di seguito dei nuovi.
- **In diretta:** video HD o SD, con audio, a schermo intero.
- **Notifiche:** con la foto, attivabili telecamera per telecamera.
- **Galleria:** i video vanno in `Movies/Remote Cam`, in copia unica. La cancellazione automatica è spenta finché non la attivi.
- **18 lingue:** segue quella del telefono.
- **Aggiornamenti:** quando esce una nuova versione l'app lo segnala e la installa con un tocco.

## Installare

1. Scarica l'APK dall'[ultima release](../../releases/latest) e aprilo sul telefono (Android 8 o successivo).
2. Consenti l'installazione da questa fonte, se Android lo chiede.
3. Entra con l'account YI Home e consenti notifiche e attività in background.

Su Xiaomi, Redmi e Poco accendi anche **Avvio automatico** e togli le restrizioni della batteria, altrimenti il sistema può fermare il salvataggio.

## Privacy

L'app parla solo con i server di YI, con le tue telecamere e con GitHub per cercare gli aggiornamenti. Nessuna statistica, nessun server intermedio. Le credenziali restano sul telefono, cifrate con una chiave protetta da Android.

## Limiti

- Provata con telecamere **YI Home 2K Pro**. Altri modelli dello stesso account possono funzionare, ma non sono verificati.
- Per ogni avviso si salva il video che YI mette a disposizione: la durata dipende dalla telecamera e dall'eventuale abbonamento.
- Le telecamere con PIN non si vedono in diretta.
- Usa il servizio di YI, che può cambiare o smettere di accettare altre app in qualsiasi momento.

## Per chi sviluppa

La logica è in Python e gira nell'app grazie a [Chaquopy](https://chaquo.com/chaquopy/); il guscio Android è in Java.

| Dove | Cosa fa |
|---|---|
| `app/src/main/python/yi_api.py` | Accesso, telecamere, avvisi, download |
| `app/src/main/python/sync.py`, `store.py` | Sincronizzazione e archivio locale |
| `app/src/main/python/live.py` | Protocollo della diretta |
| `app/src/main/python/updater.py` | Aggiornamenti dalle release |
| `app/src/main/python/web/index.html` | Interfaccia |
| `app/src/main/python/lang/` | Traduzioni: la riga N corrisponde alla riga N di `it.txt` |
| `app/src/main/java/` | Servizio, notifiche, decoder, installazione |

Prove, senza telefono né telecamere:

    pip install cryptography pytest
    python -m pytest tests

Per compilare apri la cartella in Android Studio. Correzioni alle traduzioni e segnalazioni su altri modelli sono benvenute.

**Pubblicare un aggiornamento:** cambia `appVersion` in `app/build.gradle.kts`, scrivi le novità in `NOVITA.md` e fai push su `main`. GitHub Actions compila, firma e pubblica l'APK. Servono i segreti `KEYSTORE_BASE64` e `KEYSTORE_PASSWORD` (alias `remotecam`); chi fa un fork usa una chiave propria e cambia `REPO` in `updater.py`.

## Note legali

Progetto indipendente e senza scopo di lucro: non è affiliato, approvato o sostenuto da YI Technology, Kami Vision o Xiaomi. I marchi appartengono ai rispettivi proprietari e sono citati solo per indicare la compatibilità.

Il codice è scritto da zero per l'interoperabilità con telecamere di proprietà dell'utente. La repository e gli APK non contengono librerie, grafica o parti di programma copiate dall'app ufficiale: ci sono solo i nomi delle funzioni e i parametri del protocollo necessari a parlare con il servizio e con le telecamere. Usala solo con il tuo account e le tue telecamere, e valuta tu le condizioni d'uso del servizio YI.

Se rappresenti il titolare dei diritti e qualcosa non va, apri una issue: rispondo volentieri.

## Licenza

[MIT](LICENSE) · **CrossRoad LAB**
