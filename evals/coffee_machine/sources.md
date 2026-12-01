# Coffee machine sample datasheets

These manufacturer PDFs are publicly available. Their licenses do not allow
storing the files in this repository. Download them before
`scripts/m2_verify.py`.

```bash
mkdir -p evals/coffee_machine/pdfs
curl -L -o evals/coffee_machine/pdfs/siemens_eq500_tp553g07.pdf \
  https://media3.bsh-group.com/Documents/specsheet/en-GB/TP553G07.pdf
curl -L -o evals/coffee_machine/pdfs/philips_ep2230.pdf \
  https://www.documents.philips.com/assets/20231113/eda4b51991d04ec295f0b0b90110c91f.pdf
curl -L -o evals/coffee_machine/pdfs/yunio_x90.pdf \
  https://yunio.eu/cdn/shop/files/YUNIO_X90_EN_FACTSHEET_1.pdf
curl -L -o evals/coffee_machine/pdfs/bosch_tie20301.pdf \
  https://media3.bsh-group.com/Documents/specsheet/de-LU/TIE20301.pdf
curl -L -o evals/coffee_machine/pdfs/siemens_tk60001.pdf \
  https://media3.bsh-group.com/Documents/specsheet/de-DE/TK60001.pdf
curl -L -o evals/coffee_machine/pdfs/melitta_avanza_f270-100.pdf \
  https://d.otto.de/files/37308612.pdf
curl -L -o evals/coffee_machine/pdfs/jura_e8_e80.pdf \
  https://de.jura.com/-/media/global/pdf/manuals-global/home/E8-E80/download_manual_e8_e80.pdf
curl -L -o evals/coffee_machine/pdfs/jura_a9_a900.pdf \
  https://de.jura.com/-/media/global/pdf/manuals-global/home/A9-A900/A9-A900.pdf
curl -L -o evals/coffee_machine/pdfs/delonghi_ecam29x.pdf \
  https://dls.delonghigroup.com/files/docs/5/DE-57132C9283.pdf
curl -L -o evals/coffee_machine/pdfs/delonghi_esam3000b.pdf \
  https://www.zajadacz.de/documents/AZ_DB_ES_ESAM_3000.pdf
```

- `siemens_eq500_tp553g07.pdf` — Siemens EQ500 iAroma TP553G07 spec sheet
- `philips_ep2230.pdf` — Philips Series 2200 EP2230/10 leaflet
- `yunio_x90.pdf` — Yunio X90 factsheet
- `bosch_tie20301.pdf` — Bosch Serie 2 VeroCafe TIE20301 spec sheet (German). Target: TIE20301
- `siemens_tk60001.pdf` — Siemens TK60001 spec sheet (German, brand only in the logo). Target: TK60001
- `melitta_avanza_f270-100.pdf` — Melitta Avanza product sheet, hosted by the retailer Otto. Target: F27/0-100
- `jura_e8_e80.pdf` — JURA E8/E80/E800 operating manual. Target: E8
- `jura_a9_a900.pdf` — JURA A9/A900 operating manual (multilingual). Target: A9
- `delonghi_ecam29x.pdf` — De'Longhi ECAM29X.6Y–29X.8Y operating manual (model range). Target: ECAM29X.6Y

## Few-shot example (not part of the gold set)

- `delonghi_esam3000b.pdf` — De'Longhi ESAM 3000.B product sheet, hosted by a retailer. Used only as the worked example for the `haiku-fewshot` arm. It must never appear in `gold/`.

Documents not hosted by the manufacturer (Otto, zajadacz) are linked only, never committed.
