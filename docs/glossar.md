# Glossar (Deutsch)

Die Dokumentation, die Issues auf GitHub und die englische Fassung des Panels verwenden englische Begriffe. Diese Liste
stellt sie neben die Wörter, die das Panel auf Deutsch zeigt, mit einem Satz zu ihrer Bedeutung. Das vollständige
englische Glossar steht in [GLOSSARY.md](https://github.com/Heronimonimo/HeishaOpt/blob/dev/GLOSSARY.md).

*Model* mit großem M ist immer die Hardware (ein Außengerätecode, etwa WH-MDC07J3E5); *model* klein geschrieben ist eine
Berechnung (das Hausmodell, das Wasserkreismodell).

## Steuern

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| Mode: off / shadow / on | Modus: off / shadow / on | *off* tut nichts, *shadow* plant und zeigt, was HeishaOpt senden würde, ohne etwas zu schreiben, *on* steuert die Wärmepumpe. |
| Direct mode | Direct mode | Die Einstellung der Wärmepumpe, in der sie einer Wassertemperatur folgt statt ihrer Heizkurve; HeishaOpt steuert nur im Direct mode. |
| Water target | Wasser-Sollwert | Die Wassertemperatur, die HeishaOpt bei der Wärmepumpe anfragt, in ganzen Grad. |
| Heating curve | Heizkurve | Eine Wassertemperatur je Außentemperatur; HeishaOpt stellt sie aus dem Hausmodell ein, für die Zeit, in der es selbst nicht steuert. |
| Fallback rules | Rückfallregeln (nur in der Dokumentation) | Regeln auf HeishaMon, die die Wärmepumpe auf die Heizkurve zurückstellen, wenn HeishaOpt zu lange nichts sendet. |
| Defrost guard | Abtauschutz | Eine Regel auf HeishaMon, die verhindert, dass die Wärmepumpe beim Abtauen unnötig stoppt. |
| Pump duty | Pumpenleistung | Die Stufe der Umwälzpumpe; HeishaOpt kann sie nach einer Pumpenkalibrierung steuern. |
| Power limit | Leistungsbegrenzung | Eine Obergrenze der elektrischen Leistung, auf Wunsch je Zeitraum. |

## Planen

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| Plan | Plan | Was die Wärmepumpe in den nächsten Stunden je Viertelstunde tut, neu berechnet bei neuen Preisen oder einer neuen Wettervorhersage. |
| Comfort target | Komfort-Sollwert | Die Raumtemperatur, um die herum der Plan arbeitet. |
| Comfort style | Komfortstil | Wie fest der Plan den Komfort-Sollwert hält: Komfort, Ausgewogen oder Flexibel. |
| Comfort hours | Komfortstunden | Die Stunden, in denen der Sollwert zählt; außerhalb entscheidet der Plan selbst. |
| Lowest room temperature | Niedrigste Raumtemperatur | Kälter lässt der Plan den Raum nie werden. |
| Minimum run time | Mindestlaufzeit | Wie lange der Verdichter mindestens läuft, wenn er einmal anläuft. |
| Stored heat | Gespeicherte Wärme | Die Wärme, die das Haus selbst hält (Boden, Wände); der Plan heizt in günstigen Stunden vor und zehrt in teuren davon. |
| Tank run | Speicherladung | Ein geplanter Zeitraum, in dem die Wärmepumpe den Warmwasserspeicher aufheizt. |
| Tank target / Normal tank target / Maximum tank target | Speicherziel / Normales Speicherziel / Maximales Speicherziel | Die Temperatur, auf die eine Speicherladung heizt; das Maximum nur, wenn Vorladen sich lohnt. |
| Tank floor | Speicheruntergrenze | Die niedrigste Speichertemperatur, die der Plan zulässt. |
| Tank preloading | Speicher vorladen (nur in der Dokumentation) | Den Speicher in günstigen Stunden wärmer machen, damit in teuren Stunden keine Speicherladung nötig ist. |
| Other heat source | Andere Wärmequelle | Wärme im Haus, die HeishaOpt nicht steuert, etwa ein Holzofen, ein Klimagerät oder ein Elektroheizer; der Plan rechnet ihre Wärme mit. Eine Quelle, die nur ihren eigenen Raum heizt (Ofen bei geschlossenen Türen), zählt nicht, solange sie an ist. |

## Zweite Wärmequelle

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| Second heat source | Zweite Wärmequelle | Eine Quelle, die HeishaOpt mit einplanen kann: Hybridkessel, Elektroheizstab, Pelletofen oder Klimagerät. |
| Hybrid boiler | Hybridkessel | Ein (Gas-)Kessel im selben Wasserkreis wie die Wärmepumpe. |
| Electric element | Elektroheizstab | Ein elektrisches Heizelement im Wasserkreis. |
| Pellet stove | Pelletofen | Ein Ofen, der den Raum selbst heizt. |
| Airco | Klimagerät | Eine Luft-Luft-Wärmepumpe, die den Raum selbst heizt. |
| Backup heater | Heizstab | Das Heizelement in der Wärmepumpe selbst, das einspringt, wenn sie es nicht schafft. |

## Modelle und Messungen

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| House model | Hausmodell | Wie schnell dein Haus Wärme verliert und aufnimmt, lokal aus deinen eigenen Messungen gelernt. |
| Water loop model | Wasserkreismodell | Wie die Wassertemperatur auf die Leistung der Wärmepumpe und die Heizflächen reagiert. |
| Emitters | Heizflächen | Heizkörper oder Fußbodenheizung. |
| Heat gain (sun, internal) | Solarer Wärmegewinn, interner Wärmegewinn | Wärme, die das Haus kostenlos von der Sonne, von Personen und von Geräten bekommt. |
| Room sensor | Raumsensor | Das Thermometer im Haus, von dem HeishaOpt die Raumtemperatur liest. |
| Heat delivered (to house, to hot water) | An das Haus / an das Warmwasser abgegebene Wärme | Die gemessene Wärme, die die Wärmepumpe abgab, aus Durchfluss und Temperaturdifferenz. |
| Defrost | Abtauen | Die Wärmepumpe läuft kurz umgekehrt, um Eis vom Außengerät zu schmelzen. |
| COP | COP | Abgegebene Wärme geteilt durch verbrauchten Strom. |
| Energy flows | Energieflüsse | Die Zeichnung auf *Jetzt & Plan* mit Wärme und Strom durch Wärmepumpe, Wasserkreis und Haus. |

## Hardware und Models

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| Series | Serie | Eine Generation von Wärmepumpen, etwa J, K, L oder H. |
| Model | Modell | Ein Außengerätecode mit seiner Leistung, etwa die J 7 kW. |
| Supported Model | Unterstütztes Modell | HeishaOpt hat ein Gerätekennfeld für dieses Modell und kann planen (Modus *shadow*). |
| Steerable Model | Steuerbares Modell (nur in der Dokumentation) | Auch die Frequenzgrenzen sind bekannt, also darf HeishaOpt das Modell steuern (Modus *on*). |
| Fitted model | Wärmepumpenmodell | Leistung und Verbrauch des Modells je Außentemperatur, Wassertemperatur und Frequenz. |
| Frequency limits | Frequenzgrenzen | Die niedrigste und höchste Verdichterfrequenz, die das Modell nutzt, je Außentemperatur. |
| Frequency report | Frequenzbericht (nur in der Dokumentation) | Ein Bericht, den du aus dem Panel teilst (*Beitragen*), damit die Grenzen deines Modells bekannt werden. |

## Preise und Einsparung

| Englisch | Im Panel | Bedeutung |
|---|---|---|
| Tariff | Tarif | Dein Stromtarif: fest, Tag/Nacht oder dynamisch. |
| All-in price | Endpreis | Der Preis je kWh einschließlich Steuern, Aufschlag und Mehrwertsteuer. |
| Plan saving | Einsparung des Plans | Was der Plan voraussichtlich gegenüber einem normalen Thermostat spart. |
| Measured saving | Gemessene Einsparung | Was du laut den Messungen tatsächlich gespart hast. |

## Das Panel

| Englisch | Im Panel |
|---|---|
| Now & plan | Jetzt & Plan |
| Heat pump | Wärmepumpe |
| Costs | Kosten |
| Weather | Wetter |
| What it learned | Was es gelernt hat |
| Explore | Erkunden |
| Settings | Einstellungen |
| Contribute | Beitragen |
