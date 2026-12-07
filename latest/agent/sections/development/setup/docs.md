## Docs

Install Node.js 20 or newer for the documentation site. Check the page descriptions, install the locked Node dependencies, and build the site.

```bash
uv run python scripts/check_docs_frontmatter.py --check
npm ci
npm run build
```

The site is written to `build/`. To preview your changes in a browser, run `npm run start` and open <http://localhost:3000/>.

The build also writes `llms.txt`, `llms-full.txt`, a JSON page catalog, raw Markdown pages, and section-level Markdown under `build/agent/`. These static resources mirror `rb docs` for networked agents; the CLI remains the offline, installed-version interface.

`npm run build:all` also rebuilds every published major from that major's latest stable Git tag. CI runs it on pull requests and for stable release deployment after the new tag exists. Release deployment builds `dev/` from `origin/main`, numbered directories from their tags, and `latest/` from the highest stable major's tag. The root sitemap and `llms.txt` point into `latest/`. Numbered builds and the development preview are excluded from search indexing.

For CLI help changes, regenerate the reference before building:

```bash
uv run python scripts/gen_cli_reference.py
```

Do not edit `docs/reference/cli.md` by hand. See [Documentation Guidelines](https://rtl-buddy.github.io/rtl_buddy/latest/development/docs/).
