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
