# MCRL
An open-source reinforcement learning framework for Minecraft, inspired by TMRL. Training autonomous AI agents to master iceboat racing, parkour, and beyond through trial and error.

## Iceboat auf Blue Ice

MCRL startet mit einem PPO-Agenten in einer eigenen lokalen Minecraft-Java-Welt. Die erste Abnahme verfolgt ein bereits gleitendes Boot während einer Trainerpause. Erst nach geprüfter Ticksteuerung, Steuerwirkung und Rennwertung startet der Pilot mit 8.192 Entscheidungen.

Technische Entscheidungen und Prüfergebnisse stehen im [Entwicklungsprotokoll](docs/development.md). Spielwelten, Laufzeiten, private Konfiguration und Trainingsartefakte liegen außerhalb der Versionsverwaltung.

### Minecraft unter Windows starten

Ein JDK 21 installieren oder entpacken und in PowerShell `$env:JAVA_HOME` auf dessen Hauptverzeichnis setzen. Im Projektordner zunächst `.\gradlew.bat build`, danach `.\gradlew.bat runClient` ausführen. Der Wrapper lädt Gradle 8.13. Fabric Loom bezieht Minecraft Java 1.21.1. Beim ersten Start gegebenenfalls den Minecraft-Barrierefreiheitsdialog bestätigen. Im Titelbildschirm öffnet der Entwicklungsclient seine eigene flache Welt `MCRL-Iceboat-v1` unter `run/saves`. Die Brücke lauscht auf `127.0.0.1:47181`.

Der Mod wird durch die JVM-Option `-Dmcrl.enabled=true` aktiviert, die der Entwicklungsstart bereits setzt. Für Rennen akzeptiert er ausschließlich die vorgesehene lokale Einzelspielerwelt. Die erste Strecke verläuft 48 Blöcke nach Süden, die separate Validierungsstrecke 56 Blöcke nach Osten.
