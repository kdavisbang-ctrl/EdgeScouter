# Self-hosted fonts

The PDF template references these files via `@font-face` in `report.css`:

- `Merriweather-Regular.ttf`
- `Merriweather-Bold.ttf`
- `Inter-Regular.ttf`
- `Inter-Medium.ttf`
- `Inter-Bold.ttf`

Both families are open-source. Download the TTFs from Google Fonts and drop them in this directory:

- Merriweather: https://fonts.google.com/specimen/Merriweather
- Inter: https://fonts.google.com/specimen/Inter

If the TTFs are missing, WeasyPrint falls back to the system font stack defined in `report.css` (Georgia for serif, system-ui for sans). The PDF will still render — the typography will just be less distinctive.
