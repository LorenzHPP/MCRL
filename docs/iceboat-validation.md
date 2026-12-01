# Fahrtest auf Blue Ice

Code `04b0657`, Minecraft Java 1.21.1, JDK 21, Ryzen 5 5600X und RTX 4060. Befehl: `python -m mcrl.validate`. Der Mod lief in der eigenen Welt `MCRL-Iceboat-v1`. Strecke `straight`, Reset-Seed 47181, 20 nominelle Ticks/s, LIDAR mit 32 Blöcken Reichweite.

Nach 14 Vorwärtsticks wartete der Trainer 0,8 Sekunden. Position, Geschwindigkeit, Bootswinkel, Physiktick und gemeldete Weltzeit blieben konstant. Die maximale absolute Differenz zwischen den zwei 24-Tick-Spuren betrug **0,0** über alle Positions-, Geschwindigkeits- und Gierwinkelkomponenten. Jeder angeforderte Zweitickschritt hatte die erwartete Anzahl bestätigter Serverticks. Ein Wandkontakt wurde beim Schritt mit Endtick 24 erkannt.

| Eingabe über 12 Ticks | Weg entlang der Strecke (Blöcke) | Gierwinkeländerung (Grad) |
|---|---:|---:|
| Leerlauf | 0,00000 | 0,00000 |
| W | 2,54249 | 0,00000 |
| A | 0,29290 | −63,63886 |
| D | 0,30063 | +63,63886 |
| S | −0,31781 | 0,00000 |
| W+A | 2,34324 | −63,63886 |
| W+D | 2,40505 | +63,63886 |
| S+A | −0,29290 | −63,63886 |
| S+D | −0,30063 | +63,63886 |

Alle Zeilen starteten nach einem separaten Reset mit demselben Seed. Bereits das Drücken einer einzelnen Lenktaste erzeugte eine kleine Vorwärtsbewegung. Die gemessenen Unterschiede zwischen links und rechts beziehen sich auf die Streckenachse bei leicht schräg ausgerichtetem Startboot.

Die Abnahme prüfte zusätzlich die Seitenstrahlen, identische Wiederholungen eines STEP-Pakets, Ablehnung der vorherigen Episode nach Verbindungsabbruch und den SB3-Environment-Check an der realen Brücke. Sie misst die anvisierte kurze Gerade und diesen Seed.
