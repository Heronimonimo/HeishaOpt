# Supported Models and unit maps

HeishaOpt takes the heat pump's heat and electricity (over outdoor air, humidity, return water, pump flow and compressor frequency) only from the Model's **unit map**: built off your machine from public data (Panasonic's tables, HP KEYMARK), checked on public metered units, downloaded once per version and used as it is: nothing about the heat pump is refitted locally ([ADR-0009](adr/0009-unit-maps-built-per-model.md)). The Model catalogue ([`custom_components/wp_optimizer/maps/manifest.json`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/custom_components/wp_optimizer/maps/manifest.json)) lists the supported Models with their maps, frequency limits, operating range and defrost condition. Today that is the J monobloc and the L Series, 5, 7 and 9 kW each.

A Model without a unit map is **not supported: no plan and no steering**.

HeishaOpt steers (mode *on*) only a **Steerable** Model: one whose minimum and maximum compressor frequency are verified, today all six. A Model added with limits not verified yet is Supported but runs in shadow mode until they are; mode *on* then shows a repair issue asking for a frequency report. HeishaOpt does not learn the limits from your own history: they come from the table it ships with, so a frequency report is the way to get your Model steered ([ADR-0011](adr/0011-fit-rounds-verified-limits-and-dashboard.md); the limits and their origins: [How it works](how-it-works.md)).

Your Model is not there yet? The panel's *Contribute* tab shares the frequency data that a new Model needs; see:

- **[Supported Models](supported-models.md):** every Model HeishaMon supports, with a checkmark for HeishaOpt support, steering (Steerable), Panasonic data, KEYMARK data, frequency limits, OEM validation and user validation.
- **[Model reports: how to help](model-reports.md)** with a Model report or a Frequency report.
- **[Units of the model build](units.md):** the public metered systems looked at for the fit, and whether each is used.
- How the maps are built: the [model build](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/README.md).
