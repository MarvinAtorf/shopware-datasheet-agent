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
```

- `siemens_eq500_tp553g07.pdf` — Siemens EQ500 iAroma TP553G07 spec sheet
- `philips_ep2230.pdf` — Philips Series 2200 EP2230/10 leaflet
- `yunio_x90.pdf` — Yunio X90 factsheet
