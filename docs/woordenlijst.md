# Woordenlijst (Nederlands)

De documentatie, de issues op GitHub en de Engelse versie van het paneel gebruiken Engelse termen. Deze lijst zet ze
naast de woorden die het paneel in het Nederlands toont, met in één zin wat ze betekenen. De volledige Engelse
woordenlijst staat in [GLOSSARY.md](https://github.com/Heronimonimo/HeishaOpt/blob/dev/GLOSSARY.md).

*Model* met een hoofdletter is altijd de hardware (één buitendeelcode, zoals WH-MDC07J3E5); *model* met een kleine
letter is een berekening (het huismodel, het watercircuitmodel).

## Sturen

| Engels | In het paneel | Betekenis |
|---|---|---|
| Mode: off / shadow / on | Modus: off / shadow / on | *off* doet niets, *shadow* plant en laat zien wat HeishaOpt zou sturen zonder iets te schrijven, *on* stuurt de warmtepomp. |
| Direct mode | Direct mode | De instelling van de warmtepomp waarin hij een watertemperatuur volgt in plaats van zijn stooklijn; HeishaOpt stuurt alleen in direct mode. |
| Water target | Watertemperatuurdoel | De watertemperatuur die HeishaOpt aan de warmtepomp vraagt, in hele graden. |
| Heating curve | Stooklijn | Een watertemperatuur per buitentemperatuur; HeishaOpt stelt die in uit het huismodel, voor als het zelf niet stuurt. |
| Fallback rules | Terugvalregels (alleen in de documentatie) | Regels op HeishaMon die de warmtepomp terugzetten op de stooklijn als HeishaOpt te lang niets stuurt. |
| Defrost guard | Ontdooibewaking | Een regel op HeishaMon die tijdens het ontdooien voorkomt dat de warmtepomp onnodig stopt. |
| Pump duty | Pompsturing | De stand van de circulatiepomp; HeishaOpt kan die sturen na een pompkalibratie. |
| Power limit | Vermogenslimiet | Een bovengrens aan het elektrisch vermogen, eventueel per tijdvak. |

## Plannen

| Engels | In het paneel | Betekenis |
|---|---|---|
| Plan | Plan | Wat de warmtepomp per kwartier de komende uren doet, opnieuw berekend bij nieuwe prijzen of weersverwachting. |
| Comfort target | Comfortdoel | De kamertemperatuur waar het plan omheen werkt. |
| Comfort style | Comfortstijl | Hoe stevig het plan het comfortdoel vasthoudt: Comfort, Gebalanceerd of Flexibel. |
| Comfort hours | Comforturen | De uren waarin het comfortdoel telt; daarbuiten kiest het plan zelf. |
| Lowest room temperature | Laagste kamertemperatuur | Kouder dan dit laat het plan de kamer nooit worden. |
| Minimum run time | Minimale runtijd | Hoe lang de compressor minstens draait als hij eenmaal aan gaat. |
| Stored heat | Opgeslagen warmte | De warmte die het huis zelf vasthoudt (vloer, muren); het plan stookt vooruit in goedkope uren en teert daarop in dure. |
| Tank run | Boilerrun | Een geplande periode waarin de warmtepomp de warmwaterboiler opwarmt. |
| Tank target / Normal tank target / Maximum tank target | Boilerdoel / Normaal boilerdoel / Maximaal boilerdoel | De temperatuur waar een boilerrun naartoe stookt; het maximum wordt alleen gebruikt als vooruitstoken loont. |
| Tank floor | Boilerondergrens | De laagste boilertemperatuur die het plan toelaat. |
| Tank preloading | Boiler vooruit laden (alleen in de documentatie) | De boiler warmer maken in goedkope uren, zodat er in dure uren geen boilerrun nodig is. |
| Other heat source | Andere warmtebron | Warmte in huis die HeishaOpt niet stuurt, zoals een houtkachel, airco of elektrische kachel; het plan telt hun warmte mee. Een bron die alleen zijn eigen kamer verwarmt (kachel met de deuren dicht) telt niet mee zolang hij aan staat. |

## Tweede warmtebron

| Engels | In het paneel | Betekenis |
|---|---|---|
| Second heat source | Tweede warmtebron | Een bron die HeishaOpt mee kan plannen: hybride ketel, elektrisch element, pelletkachel of airco. |
| Hybrid boiler | Hybride ketel | Een (gas)ketel in hetzelfde watercircuit als de warmtepomp. |
| Electric element | Elektrisch element | Een elektrisch verwarmingselement in het watercircuit. |
| Pellet stove | Pelletkachel | Een kachel die de kamer zelf verwarmt. |
| Airco | Airco | Een lucht-luchtwarmtepomp die de kamer zelf verwarmt. |
| Backup heater | Elektrisch bijverwarmingselement | Het element in de warmtepomp zelf, dat bijspringt als die het niet redt. |

## Modellen en metingen

| Engels | In het paneel | Betekenis |
|---|---|---|
| House model | Huismodel | Hoe snel je huis warmte verliest en opneemt, lokaal geleerd uit je eigen metingen. |
| Water loop model | Watercircuitmodel | Hoe de watertemperatuur reageert op het vermogen van de warmtepomp en de afgifte. |
| Emitters | Afgifte | Radiatoren of vloerverwarming. |
| Heat gain (sun, internal) | Zonnewarmte, interne warmtewinst | Warmte die het huis gratis krijgt van de zon, van mensen en van apparaten. |
| Room sensor | Ruimtesensor | De thermometer in huis waar HeishaOpt de kamertemperatuur van leest. |
| Heat delivered (to house, to hot water) | Warmte geleverd (aan huis, aan warm tapwater) | De gemeten warmte die de warmtepomp afgaf, uit debiet en temperatuurverschil. |
| Defrost | Ontdooien | De warmtepomp draait kort om om ijs van het buitendeel te smelten. |
| COP | COP | Geleverde warmte gedeeld door verbruikte elektriciteit. |
| Energy flows | Energiestromen | De tekening op *Nu & plan* van warmte en elektriciteit door warmtepomp, watercircuit en huis. |

## Hardware en Models

| Engels | In het paneel | Betekenis |
|---|---|---|
| Series | Serie | Een generatie warmtepompen, zoals J, K, L of H. |
| Model | Model | Eén buitendeelcode met zijn vermogen, zoals de J 7 kW. |
| Supported Model | Ondersteund Model | HeishaOpt kent dit Model en kan ervoor plannen (in modus *shadow*). |
| Steerable Model | Stuurbaar Model (alleen in de documentatie) | Ook de frequentiegrenzen zijn bekend, dus HeishaOpt mag het Model sturen (modus *on*). |
| Fitted model | Warmtepompmodel | Vermogen en verbruik van het Model per buitentemperatuur, watertemperatuur en frequentie. |
| Frequency limits | Frequentiegrenzen | De laagste en hoogste compressorfrequentie die het Model gebruikt, per buitentemperatuur. |
| Frequency report | Frequentierapport (alleen in de documentatie) | Een rapport dat je vanuit het paneel deelt (*Bijdragen*), zodat de grenzen van jouw Model bekend worden. |

## Prijzen en besparing

| Engels | In het paneel | Betekenis |
|---|---|---|
| Tariff | Tarief | Je stroomtarief: vast, dag/nacht of dynamisch. |
| All-in price | All-in prijs | De prijs per kWh inclusief belasting, opslag en btw. |
| Plan saving | Besparing plan | Wat het plan naar verwachting bespaart tegenover een gewone thermostaat. |
| Measured saving | Gemeten besparing | Wat je volgens de metingen werkelijk bespaarde. |

## Het paneel

| Engels | In het paneel |
|---|---|
| Now & plan | Nu & plan |
| Heat pump | Warmtepomp |
| Costs | Kosten |
| Weather | Weer |
| What it learned | Wat het leerde |
| Explore | Verkennen |
| Settings | Instellingen |
| Contribute | Bijdragen |
