# Machine libraries

A machine library is one `.json` file with machines, G-code formats, or both. It adds them to an installed BasiCAM CNC 1.8.1 or
newer without a new version of the program. Versions before 1.8.1 cannot read it.

## Adding a library

Open the machine presets and use **Add machine library...**. The file is checked, then copied to the library folder:

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\BasiCAM CNC\machine library` |
| Linux | `$XDG_DATA_HOME/BasiCAM CNC/machine library`, or `~/.local/share/BasiCAM CNC/machine library` |

- You can also put the file there yourself; it is read the next time the program starts. To remove a library, delete its file.
- Files are read in the order of their names, over the program's own machines. An entry with the same brand, model and version,
  or the same format id, replaces the earlier one.
- A file with a mistake is left out as a whole. **Add machine library...** says which entry is wrong.
- Machines you have already set up keep their values. Only their G-code format is looked up again at every export.

The program's own machines are available as a library with each release: `BasiCAM-CNC-machine-library-<date>.json`.

## The file

```json
{
 "kind": "basicam-machine-library",
 "schema": 1,
 "date": "2026-12-11",
 "name": "Example library",
 "formats": {
  "example_mill": {
   "label": "Example control",
   "header": ["{units} G17 G40 G49 G80 G90 G94"],
   "footer": ["M9", "M5", "M30"],
   "start": ["%", "O{number:4}"],
   "end": ["%"],
   "comments": "parentheses",
   "ascii": true,
   "upper": true,
   "retract": ["G91 G28 Z0", "G90"],
   "tool_change": ["T{tool} M6"],
   "length_offset": "next_z",
   "dwell": "G4 P{ms}",
   "extension": "nc",
   "source": "Example control programming manual, pages 12 to 40"
  }
 },
 "upgrades": {},
 "brands": {
  "Example brand": {
   "Example mill": [
    {
     "version": "500",
     "travel": [500, 400, 400],
     "rapid": 20000,
     "feed": [10000, 10000, 10000],
     "rpm": [0, 8000],
     "controller": "Export only (LinuxCNC style)",
     "post": "example_mill",
     "frame": "column",
     "holder": "CAT40",
     "changer": 20,
     "aux": ["flood"],
     "upgrades": ["Touch probe / tool setter"],
     "check": ["rapid"],
     "source": "Example brand brochure, 2024"
    }
   ]
  }
 }
}
```

`kind` and `schema` are required, and at least one machine or one format. An unknown key is an error, so a misspelled one is found.

## Machines

`brands` goes brand > model > list of versions. `version` and `travel` are required. Lengths are in mm, speeds in mm/min.

| Key | Meaning |
|---|---|
| `travel`, `feed` | X, Y and Z |
| `rapid` | The slowest axis |
| `rpm` | Lowest and highest spindle speed |
| `controller` | `GRBL`, `grblHAL` and `FluidNC` are run over USB; use `Export only (LinuxCNC style)` for a control that loads files |
| `post` | Id of the G-code format, from this file or the program |
| `process`, `layout`, `frame` | Kind of machine, for example `"frame": "gantry"` or `"column"` |
| `holder`, `changer` | Tool holder; number of tools in the changer (0: changed by hand) |
| `homing`, `home`, `probe`, `reverse`, `spindle_controlled` | `home` is `min` or `max`, the others are true or false |
| `aux` | Switched extras, such as `flood` |
| `upgrades` | Packages the owner may have: a shared one by its name, or an object with `name`, `sets`, `adds`, `group` and `axes` |
| `check` | Values that are typical, not published: `travel`, `feed`, `rapid`, `rpm`. They are marked "typical, check" |
| `enter` | Values nobody but the owner knows, from the same list. Write them as 0 |
| `note`, `source` | Shown with the machine. Write where the values come from |

Wrong travel or speed can damage a machine. Take values from the maker's data sheet, and put everything else in `check` or `enter`.

## G-code formats

BasiCAM makes, shows and checks its own plain program, and writes it in the machine's format when you export. Before the file is
saved it is checked against the format; a program the control cannot run is not saved, and the reason is shown.

A format needs `label`, `header`, `footer` and `source`. The footer must stop the spindle (`M5`) and end the program (`M2` or
`M30`, unless `open_end` is true).

| Key | Meaning | When left out |
|---|---|---|
| `header`, `footer` | Lines after the start and before the end. The owner can change them per machine | |
| `start`, `end` | Lines before and after everything: file mark, program number or name | none |
| `open_end` | The program has no end code | false |
| `comments` | `semicolon`, `parentheses`, `text_event` (Dynapath `(T)` lines) or `none` | `semicolon` |
| `ascii`, `upper` | Only plain characters; only capitals | false |
| `units` | The control's words for `G20` and `G21` | the same |
| `work_offsets` | The control's words for `G54` to `G59`; leave out those it does not have | the same |
| `offset_on_move` | The work offset goes on the first move after a tool change | false |
| `before_change`, `retract` | Lines before a tool change | none; `G53 G0 Z0` |
| `tool_change` | Lines of a tool change; `null` when the control has none | `T{tool} M6` |
| `pause` | Stop for a tool change by hand | `M0` |
| `length_offset` | `next_z`: with the next Z move; `own_line`; `none` | `none` |
| `length_word` | The length offset | `G43 H{tool}` |
| `first_move_xyz` | The first move after a tool change names X, Y and Z | false |
| `dwell` | Must contain `{s}`, `{whole_s}`, `{ms}` or `{cs}` | `G4 P{s}` |
| `spindle` | Must contain `{rpm}` or `{percent}` | `{m} S{rpm}` |
| `one_code_per_block`, `spaces` | One G or M code per line; spaces between words | false; true |
| `decimals` | Decimal places for mm and for inches, such as `[3, 4]` | BasiCAM's own |
| `drop` | Codes left out of the file because the control does without | none |
| `unknown` | Codes the control does not have: a program that needs one is not exported | none |
| `codes` | The only codes the control has, when the full list is known | any |
| `keywords` | Words of several letters the control knows | none |
| `lathe` | The same for turning: `header`, `footer`, `css`, `rpm`, `feed_min`, `feed_rev`, and if needed `retract` and `tool`. `{"native": true}`: BasiCAM's own turning program fits | no lathe words |
| `as_is` | The file is BasiCAM's own program, unchanged | false |
| `extension` | File extension | `nc` |
| `note` | Shown with the machine | none |

### Values in braces

| Value | Meaning |
|---|---|
| `{units}`, `{offset}` | The unit word and the work offset of the job |
| `{number}`, `{name}` | Program number and file name. `{number:4}` fills with zeros to four digits, `{name:8}` cuts to eight characters |
| `{tool}` | Tool number |
| `{s}`, `{whole_s}`, `{ms}`, `{cs}` | Dwell in seconds, whole seconds, milliseconds, hundredths of a second |
| `{m}`, `{rpm}`, `{percent}` | Spindle word (`M3` or `M4`), speed, and speed in percent |
| `{css}`, `{max}` | Turning: cutting speed and highest spindle speed |

`basicam/data/gcode_formats.json` and `basicam/data/machine_presets.json` in the source hold all formats and machines of the program
and are good examples.

Take every code from the control's programming manual and name it in `source`. Try a new format first with a short program, single
block, with the tool well above the part.
