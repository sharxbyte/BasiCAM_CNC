# Languages

BasiCAM CNC is written in American English (`en-US`). **Options > Language / Localization** lists the languages that are
installed; a change applies the next time the program starts.

| Language | Where it comes from |
|---|---|
| English (US) | Built in, the default |
| English (UK / International) | `locales/en-GB.json`, ships with the program |
| Deutsch, Español, Français, Italiano, Português (Brasil), 日本語 | `locales/*.json`, ship with the program: menus, commands and common controls |
| Any other | A language pack you install |

## Installing a pack

Use **Options > Language / Localization > Install language pack...** and pick a `.json` or `.qm` file. The file is checked and
copied to `%LOCALAPPDATA%\BasiCAM CNC\locales`. You can also put it there, or in the `locales` folder beside the program, yourself.
A pack that cannot be read is left out of the list.

The six packs above are partial and have not been checked by native speakers. They are made from `tools/locale_table.tsv` with
`python tools/build_locales.py`; corrections go into that table. Safety warnings are left out on purpose and stay in English until a
native speaker has checked them.

A text that a pack does not translate is shown in American English.

## Writing a pack

```json
{
 "locale": "de-DE",
 "name": "Deutsch",
 "rtl": false,
 "strings": {
  "Options": "Optionen",
  "Step {0} of {1}": "Schritt {0} von {1}"
 },
 "words": {}
}
```

- `strings`: the exact American English text and its translation. `{0}`, `{1}` stand for parts that change, such as a number or a name;
  the translation may use them in another order.
- `words`: single words replaced everywhere, keeping their capitals. Meant for spelling variants; `en-GB.json` is made only of these.
- `rtl`: `true` for languages written from right to left.

`python tools/locale_template.py de-DE` writes a `de-DE.json` with every text of the program and empty translations to fill in. Empty
ones count as missing.

A `.qm` file is made with Qt Linguist. Its texts go in the context `BasiCAM` (or none), and its name ends in the language code, for
example `basicam_de-DE.qm`.

## What stays in English

G-code, controller messages, file contents, names you typed, and the log.
