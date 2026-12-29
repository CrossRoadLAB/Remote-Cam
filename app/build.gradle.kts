import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

// L'unico numero da cambiare per pubblicare un aggiornamento (due parti: 2.1, 2.2 ...).
val appVersion = "2.2"

// Chiave di firma, mai dentro il progetto: variabili d'ambiente su GitHub, un file nella
// cartella dell'utente sul PC. Senza chiave si compila con quella di prova.
val signing = Properties().apply {
    val local = File(System.getProperty("user.home"), "RemoteCam-firma/firma.properties")
    if (local.exists()) local.inputStream().use { load(it) }
    for ((env, key) in listOf("KEYSTORE_FILE" to "storeFile", "KEYSTORE_PASSWORD" to "password")) {
        System.getenv(env)?.takeIf { it.isNotEmpty() }?.let { setProperty(key, it) }
    }
}
val canSign = signing.getProperty("storeFile") != null && signing.getProperty("password") != null

android {
    namespace = "lab.remote.cam"
    compileSdk = 36

    defaultConfig {
        applicationId = "lab.remote.cam"
        minSdk = 26
        targetSdk = 34
        versionName = appVersion
        versionCode = appVersion.split(".").let { it[0].toInt() * 100 + it[1].toInt() }
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
    }
    signingConfigs {
        if (canSign) create("remotecam") {
            storeFile = file(signing.getProperty("storeFile"))
            storePassword = signing.getProperty("password")
            keyAlias = "remotecam"
            keyPassword = signing.getProperty("password")
        }
    }
    buildTypes {
        for (type in listOf("debug", "release")) getByName(type) {
            if (canSign) signingConfig = signingConfigs.getByName("remotecam")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    // App distribuita fuori dal Play Store: targetSdk 34 e' voluto.
    lint {
        disable += "ExpiredTargetSdkVersion"
        checkReleaseBuilds = false
    }
}

chaquopy {
    defaultConfig {
        // I sorgenti restano .py: cosi' non serve la stessa versione di Python sul PC.
        pyc { src = false }
    }
}
