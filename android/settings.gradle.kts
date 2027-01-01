pluginManagement {
    repositories {
        google { content { includeGroupByRegex("com\\.android.*|com\\.google.*|androidx.*") } }
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google { content { includeGroupByRegex("com\\.android.*|com\\.google.*|androidx.*") } }
        mavenCentral()
    }
}
rootProject.name = "guideo"
include(":core")
// core bisa diuji tanpa Android SDK: ./gradlew -PtanpaAndroid :core:test
if (!providers.gradleProperty("tanpaAndroid").isPresent) include(":app")
