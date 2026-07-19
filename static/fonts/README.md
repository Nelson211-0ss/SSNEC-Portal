# Bundled fonts

## inter-latin.woff2

- **Family:** Inter (variable, weights 400–700)
- **Subset:** latin only — `U+0000-00FF` plus common punctuation and symbols
- **Size:** ~48 KB
- **Source:** Google Fonts (`fonts.gstatic.com`), Inter v20
- **Licence:** SIL Open Font License 1.1 — https://openfontlicense.org
- **Upstream:** https://github.com/rsms/inter

The OFL permits bundling and redistribution provided the font is not sold on
its own and the licence travels with it.

### Why it is vendored rather than linked

Two reasons, both deliberate:

1. **No third-party request.** A government portal should not tell Google who
   loaded a page, on every page load.
2. **Weight.** The latin-ext subset (a further ~85 KB) was dropped. Schools
   open this over metered connections, and the portal's content — English and
   South Sudanese names — is latin-basic. `font-display: swap` means text is
   readable before the font arrives.

### Replacing or extending it

Grab the subset URLs from the Google Fonts CSS API and drop the `.woff2` in
here, then update the `@font-face` block at the top of `static/css/portal.css`.
If you add a subset, add its `unicode-range` too, or the browser will download
a file it never needs.
