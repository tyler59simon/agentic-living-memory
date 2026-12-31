# Choose the look of a document

`alm compose` draws every document in one house style. You choose the colors and the mode, and Agentic Living Memory (ALM) arranges the page. [Compose a document](compose.md) covers what a document says.

## Use your colors

Set three colors on the project, and every document it composes uses them:

```json title="brand.json"
{"slug": "payments", "brand": {"colors": {"primary": "#1b2a4a", "accent": "#e07a1f", "background": "#ffffff"}}}
```

```sh
alm project update --payload-file brand.json
```

`primary` is for headings and large fields, `accent` for highlights and `background` for the ground. ALM derives the other shades and keeps the text readable. It refuses a primary that is hard to read on the background. Without colors, documents are emerald.

## Choose light or dark

`--theme` sets the mode of a document. `light` is the default.

| `--theme` | HTML | PDF or PNG |
| --- | --- | --- |
| `light` | A light page | One light file |
| `dark` | A dark page | One dark file |
| `both` | One page that starts in the mode of the reader's system, with a button to change it | Two files: the light one, and a dark one that ends in `-dark` |

ALM makes the dark colors from your brand colors. `both` costs the same as one theme, because the model writes the text once. A picture from your sources keeps its own colors and gets a white ground in dark mode. For a free design, ask for a dark page in the request.

## How a page is arranged

A report, a design document and an architecture document use a page grid. Tables, callouts, code and text can stand beside each other in two or three columns.

ALM measures every block in a browser and compares many arrangements. It takes the one with even columns and full pages. The order of the blocks in a section can change, but the numbered figures and the sections keep theirs. On a phone, the blocks stand under each other. Without a browser, the page has one column.

## Next

- [Compose a document](compose.md) shows how to write one from your notes, repos and wiki pages.
- [Print PDFs](pdfs.md) covers the templates that need no model.
