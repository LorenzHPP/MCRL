# MCRL
An open-source reinforcement learning framework for Minecraft, inspired by TMRL. Training autonomous AI agents to master iceboat racing, parkour, and beyond through trial and error.

## Iceboat auf Blue Ice

MCRL startet mit einem PPO-Agenten in einer eigenen lokalen Minecraft-Java-Welt. Die erste Abnahme verfolgt ein bereits gleitendes Boot während einer Trainerpause. Erst nach geprüfter Ticksteuerung, Steuerwirkung und Rennwertung startet der Pilot mit 8.192 Entscheidungen.

Technische Entscheidungen und Prüfergebnisse stehen im [Entwicklungsprotokoll](docs/development.md). Spielwelten, Laufzeiten, private Konfiguration und Trainingsartefakte liegen außerhalb der Versionsverwaltung.

Die [Live-Abnahme im echten Minecraft-Client](docs/iceboat-validation.md) ist bestanden. Sie enthält die gemessene Wirkung aller neun Aktionen sowie den Vergleich einer ununterbrochenen Fahrt mit einer Fahrt mit Trainerpause.

### Minecraft unter Windows starten

Ein JDK 21 installieren oder entpacken und in PowerShell `$env:JAVA_HOME` auf dessen Hauptverzeichnis setzen. Im Projektordner zunächst `.\gradlew.bat build`, danach `.\gradlew.bat runClient` ausführen. Der Wrapper lädt Gradle 8.13. Fabric Loom bezieht Minecraft Java 1.21.1. Beim ersten Start gegebenenfalls den Minecraft-Barrierefreiheitsdialog bestätigen. Im Titelbildschirm öffnet der Entwicklungsclient seine eigene flache Welt `MCRL-Iceboat-v1` unter `run/saves`. Die Brücke lauscht auf `127.0.0.1:47181`.

Der Mod wird durch die JVM-Option `-Dmcrl.enabled=true` aktiviert, die der Entwicklungsstart bereits setzt. Für Rennen akzeptiert er ausschließlich die vorgesehene lokale Einzelspielerwelt. Die erste Strecke verläuft 48 Blöcke nach Süden, die separate Validierungsstrecke 56 Blöcke nach Osten.

### Trainer und Tests

Im Projektordner eine Python-3.10-Umgebung anlegen und die Befehle in einem zweiten PowerShell-Fenster ausführen.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m mcrl.validate
.\.venv\Scripts\python -m mcrl.train --config configs/pilot.json --run runs/pilot
```

Der Trainer wiederholt die Live-Abnahme vor dem ersten Rollout. `--resume` lädt den letzten vollständig optimierten Checkpoint und beginnt eine neue Episode. Der Pilot verwendet Seed 47181, 512 Entscheidungen je Rollout und standardmäßig die CPU. Die Experimentdatei enthält Ticks je Entscheidung, Zeitlimit, Wahrnehmungsmodus und sämtliche Reward-Gewichte. Für CUDA ein kompatibles PyTorch mit CUDA installieren und `device` in einer Konfigurationskopie auf `cuda` setzen.

Im Laufordner stehen Manifest, Abnahmemessungen, TensorBoard-Protokolle, Episoden, erfolgreiche Fahrspuren, Modellpakete und die Evaluation je Agent. Bei fünf Validierungsversuchen pro Agent ist die Erfolgsquote eine Pilotmessung. `export.zip` ist mit `PPO.load` nutzbar. Es erwartet die Beobachtungsversion aus dem Manifest.

Der Testlauf mit pytest enthält einen kurzen synthetischen Test für Speichern und Wiederaufnahme nach einem vollständigen PPO-Update. Die Minecraft-Abnahme wird separat mit laufendem Spiel ausgeführt.

**Beobachtungsversion 1.** Der 17-dimensionale Telemetrievektor enthält Vorwärts-, Rechts- und Vertikalgeschwindigkeit, Gesamtgeschwindigkeit, drei Beschleunigungen, Gierrate, Wandkontakt und die letzten zwei Vier-Tasten-Eingaben. Skalierung je Tick mit 4 Blöcken für Geschwindigkeiten, 0,25 für Geschwindigkeitsänderungen und 30 Grad für Gierrate, anschließend Begrenzung auf [−1, 1]. LIDAR liefert zusätzlich 19 normierte Entfernungen von −90° bis +90° mit 32 Blöcken Reichweite. Zwischen zwei Trainerbeobachtungen werden alle Physikticks für Torüberquerungen und Kollisionen ausgewertet.
