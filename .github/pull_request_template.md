## What changes

<!-- one or two lines -->

## Sources (hardware files)

<!-- Changing anything under tools/modelbuild/hw/hardware? Every value needs a source: name the document
(service manual, data book, Keymark certificate: edition and page) or describe the measurement. Unknown values stay
null with a note. Do not hand-edit models/catalogue.json or models/fitted_model.json: tools/modelbuild writes them. -->

- [ ] every new or changed value has a `source` (or is `null` with a `note`)
- [ ] `python3 tests/test_hardware_config.py` passes
- [ ] no personal data (location, addresses, serial numbers, account names)
