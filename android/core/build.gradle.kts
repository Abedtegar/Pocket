// Logika jaringan tanpa Android: pemilih jalur, terowongan, klien alarm.
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins { id("org.jetbrains.kotlin.jvm") }

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}
kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }

dependencies {
    api("com.squareup.okhttp3:okhttp:4.12.0")
    compileOnly("org.json:json:20240303") // di Android sudah ada di sistem
    compileOnly("com.microsoft.onnxruntime:onnxruntime:1.23.2") // aplikasi memakai onnxruntime-android dengan versi yang sama
    testImplementation("com.microsoft.onnxruntime:onnxruntime:1.23.2")
    testImplementation("org.json:json:20240303")
    testImplementation("junit:junit:4.13.2")
}
tasks.test {
    // uji terhadap program vest asli; dilewati bila tidak diisi (lihat android/README.md)
    environment("GUARDIAN_PY", System.getenv("GUARDIAN_PY") ?: "")
    testLogging { events("failed", "skipped"); exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL }
}
