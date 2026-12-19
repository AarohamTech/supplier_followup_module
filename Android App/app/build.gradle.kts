import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

// Release signing key. Phones only accept an update signed with the SAME key, so back up
// keystore/ and keystore.properties: losing them means every phone must uninstall to update.
val keystoreProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.harmony.callsync"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.harmony.callsync"
        minSdk = 26
        targetSdk = 36
        // Bump versionCode for every release you publish; phones update only to a higher number.
        versionCode = 21
        versionName = "1.7.7"

        // H-Connect server (sign-in API under /api/auth/...). Can be changed on the login screen
        // under "H-Connect server", e.g. for a test server.
        buildConfigField("String", "HCONNECT_BASE_URL", "\"https://h-connect.harmonytech.in\"")
        // Upload server, built in and not shown anywhere in the app. An address saved by an older
        // version is kept only as a silent fallback.
        buildConfigField("String", "UPLOAD_URL", "\"https://callsync.aaroham.cloud/upload\"")
    }

    signingConfigs {
        create("release") {
            if (!keystoreProps.isEmpty) {
                storeFile = rootProject.file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material.icons.core)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.work.runtime.ktx)
    implementation(libs.okhttp)
    implementation(libs.play.services.auth)   // Phone Number Hint (one tap, no typing)
}
