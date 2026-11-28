# Test data

Everything in this folder is synthetic and was written for the tests. The articles, companies, products, people,
advisory numbers and figures are invented, and every link points to `example.com`. Any resemblance to real
organizations or events is coincidental.

| Path | Used by | What it is |
|------|---------|------------|
| `rss_valido.xml`, `atom_valido.xml`, `rss_quebrado.xml` | `test_coleta.py` | Minimal feeds for the parser |
| `feeds-tecnologia-2026-11-27.json` | `test_coleta.py` | A small feed capture, keyed by outlet name, for the per-outlet cap |
| `pauta-v7/*.json` | `test_pauta.py` | Four articles for the sensitive-story word net |
| `fidelidade-2026-11-24/` | `test_fidelidade_real.py` (integration) | One article and the script derived from it |
