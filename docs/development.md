# Entwicklungsprotokoll

## Projektstart

Ausgangspunkt ist der MIT-lizenzierte GitHub-Commit `1fc2f68`. Der Mod läuft in einer eigenen lokalen Entwicklungswelt. Der Trainer übergibt Tasten und zählt Physikticks. Das erlaubt einen Test mit absichtlich verzögerten Python-Anfragen. Minecraft nimmt besetzte Fahrzeuge von `/tick freeze` aus.

| Referenz | Verwendung |
|---|---|
| [TMRL](https://github.com/trackmania-rl/tmrl) | Fortschritt entlang einer Strecke, 19 Entfernungssensoren und Aktionshistorie. |
| [CraftGround](https://github.com/yhs0602/CraftGround) | Vorbild für gemeinsame Client- und Servertaktsynchronisation. Für Fahrzeugzustand und Streckenereignisse verwenden wir einen eigenen Fabric-Mod. |
| [Minecraft RL Environment](https://github.com/K3YB04RD-w4rri0r/Minecraft-RL-env) | Regelagent als Vergleich. Der Versuch benötigt den Minecraft-Client und tickgenaue Eingaben. |
| [Minecraft Diamond RL](https://github.com/parzivalchik/minecraft-diamond-rl) | Lokales TCP und getrennte Spielereignisse und Rewards. Weiterlaufende Spieler- oder Fahrzeugphysik muss der Praxistest erkennen. |
| [Stable-Baselines3](https://github.com/DLR-RM/stable-baselines3) | PPO mit diskreten Aktionen. DQN kann denselben Aktionsraum verwenden. SB3-SAC braucht ein separates kontinuierliches Interface. |

Die NVIDIA-Abfrage ergab eine RTX 4060 mit 8.188 MiB. Das System-Python ist 3.10.3. Das Standard-Java im Suchpfad ist Java 8. Der Build benötigt ein JDK 21. Hier wurden noch keine Fahrzeiten oder Trainingsergebnisse gemessen.

## Fabric-Build und TCP

Auf Basis von `02d0006` baute `gradlew.bat build` den Mod mit Corretto 21.0.13, Gradle 8.13, Loom 1.10.5, Fabric Loader 0.16.14 und Yarn 1.21.1+build.3 in 42 s. Der SHA-256 des Wrapper-JAR stimmt mit Gradles Veröffentlichung überein. Es gab in diesem Build noch keine Java-Testklassen. Die Shell durfte unter Dokumente keinen Laufzeitordner anlegen. Ein temporäres Bauverzeichnis mit identischen Projektquellen, eigenem Spielverzeichnis und Cache ermöglichte den Build.

Der Client setzt vier Vanilla-Tasten vor dem nächsten Spieltick. Erst nach dem Clienttick erhält der integrierte Server die Freigabe für seinen Tick. Ein weiterer Clienttick wartet auf die Bestätigung. Rendern und Abfragen bleiben während einer Trainerpause aktiv. Der Transport verwendet längenpräfixiertes UTF-8-JSON, eine Sitzung pro Verbindung und monoton steigende Anfrage-IDs. Ein identisches direkt wiederholtes Paket erhält die vorherige Antwort. Nach Verbindungsabbruch beginnt der nächste Versuch mit RESET.

## Environment und Pilotprogramm

Auf Basis von `d904886` bestanden sechs isolierte Python-Testfälle mit `python -m pytest -q -p no:cacheprovider` in 1,26 s auf dem Ryzen-5-5600X-PC. Sie prüfen Drehinvarianz in beiden Modi, Wertebereiche, Rückwärtsfahrten, Torreihenfolge, Verlassen der Strecke, Kollisionsbeginn und Zeitbewertung. Diese Tests verwenden synthetische Zustände. Für reale Fahrdaten ist eine separate Abnahme implementiert.

Beim ersten Start des Entwicklungsclients meldete Loom beim Herunterladen der Ressourcen eine `AccessDeniedException` auf einer temporären Asset-Sperrdatei. Die Wiederherstellung vergleicht die lokalen Ressourcen mit dem offiziellen Assetindex und bezieht fehlende Objekte unter ihrem Inhalts-Hash.

Alle 3.890 eindeutigen Asset-Objekte wurden verifiziert. 3.786 lagen im Loom-Cache, 104 wurden aus vorhandenen lokalen Spielressourcen übernommen. Der anschließende Start mit `runClient -x downloadAssets` öffnete die Einzelspielerwelt. Die [Abnahme auf der Geraden](iceboat-validation.md) bestand einschließlich des Verzögerungstests. Der PPO-Pilot verwendet denselben Implementierungsstand.

Der erste Trainingsstart auf `04b0657` erreichte das erste Episodenende. SB3 ergänzte dort eine NumPy-Terminalbeobachtung im Info-Dictionary. Das Schreiben des Live-JSON schlug vor dem ersten Optimiererupdate fehl. Der Logger übernimmt jetzt die expliziten Anzeigefelder. Ein Regressionstest verwendet kurze synthetische Episoden und prüft das Loggen, zwei echte PPO-Updates sowie Speichern und Weitertrainieren.
