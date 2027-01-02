# Reptile Genomics

Curated non-avian reptile genomics and genetics literature, plus sibling hubs for amphibians and sex chromosome evolution.

## Live Hubs & Feeds

- **Reptile Genomics**: https://hgleitao.github.io/reptile-genomics/ ([RSS](https://hgleitao.github.io/reptile-genomics/feed.xml))
- **Amphibian Genomics**: https://hgleitao.github.io/reptile-genomics/amphibians/ ([RSS](https://hgleitao.github.io/reptile-genomics/amphibians/feed.xml))
- **Sex Chromosome Evolution**: https://hgleitao.github.io/reptile-genomics/sex-chromosomes/ ([RSS](https://hgleitao.github.io/reptile-genomics/sex-chromosomes/feed.xml))

## Reports

- [Coverage Report](COVERAGE_REPORT.md)
- [Weekly Digest](WEEKLY_DIGEST.md)

## Site QA

Automated integrity checks for all three hubs (embedded JSON data, stat consistency, interactive filters, cross-hub links, SEO/accessibility metadata, and RSS 2.0 feeds) run via GitHub Actions on every push and pull request:

```bash
python3 scripts/qa_site.py
```
