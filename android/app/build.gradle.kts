import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// kunci tanda tangan tidak pernah di git: dari GitHub Secrets (lihat android/README.md)
val keystore = System.getenv("GUIDEO_KEYSTORE")?.takeIf { it.isNotBlank() }?.let(::file)

android {
    namespace = "id.guideo.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "id.guideo.app"
        minSdk = 26
        targetSdk = 35
        versionCode = System.getenv("GITHUB_RUN_NUMBER")?.toIntOrNull() ?: 1
        versionName = "1.0.$versionCode"
        // pustaka YOLO ±20 MB per jenis prosesor; x86_64 hanya untuk emulator: gradle -Pemulator
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") + if (project.hasProperty("emulator")) listOf("x86_64") else emptyList() }
    }
    signingConfigs {
        if (keystore != null) create("tetap") {
            storeFile = keystore
            storePassword = System.getenv("GUIDEO_KEYSTORE_PASSWORD")
            keyAlias = "guideo"
            keyPassword = System.getenv("GUIDEO_KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("tetap") ?: signingConfigs.getByName("debug")
        }
    }
    buildFeatures { buildConfig = true }
    packaging { jniLibs { useLegacyPackaging = true } } // dimampatkan, supaya APK lebih cepat diunduh
    androidResources { noCompress += "onnx" }
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/web"))
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }

// dashboard ikut di dalam APK, supaya semua halaman terbuka walau vest mati
val copyWeb by tasks.registering(Sync::class) {
    from("../../sbc/web") { exclude("lama/**") }
    into(layout.buildDirectory.dir("generated/web/web"))
}
tasks.named("preBuild") { dependsOn(copyWeb) }

dependencies {
    implementation(project(":core"))
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.23.2") // versi = core/build.gradle.kts
}
