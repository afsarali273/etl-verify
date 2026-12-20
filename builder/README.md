# Builder page

`etl-verify-builder.html` is one page that builds etl-verify test files in a form. Open it in any browser by double-clicking it. It needs no server and no internet, and nothing you type leaves your computer. Your current file is kept in the browser until you start a new one.

## What it does

| Tab | Use it to |
| --- | --- |
| Builder | Fill in the server, tables and key, then add checks. Every setting of every check is there: add the ones you need with the **+** buttons, remove them with **×**. The file appears on the right as YAML or JSON. You can type there too, and the form follows |
| Templates | Open, copy or download each file from [templates](../templates/README.md), or add its checks to your file |
| Checks | Read what each check answers, every setting with its default, and what its results mean |
| Examples | Search all the examples from the agent skill. Open one in the builder or add its checks to your file |

Under the editor, **Problems** lists what the tool would refuse, such as a missing setting or a table that is not in the file. **Run it** gives the commands for the file, including snapshot commands when the file uses one.

The form builds checklist files, which most tests use. Full suites (`version: 1`) and test data plans open as text in the editor.

## Check the file before you run it

The page checks the common mistakes. The tool itself is the final word:

```console
etl-verify validate customer-load.yaml --list
```

## Rebuild the page

The page is built from the tool's own models, `USAGE.md`, `templates/` and the agent skill, so it lists the same checks and settings as the code in this repository. After any of these changes, rebuild it:

```console
python builder/build.py
```

`python builder/build.py --check` fails if the page is out of date, and `tests/test_builder.py` runs that check.

| File | Holds |
| --- | --- |
| `build.py` | Collects the checks, settings, help, templates and examples, and writes the page |
| `src/page.html` | The page layout |
| `src/style.css` | The look |
| `src/app.js` | The form, the editor and the library tabs |
| `src/yaml.js` | Reads and writes YAML the way the tool does: no dates, `yes` and `no` are true and false, and repeated keys are refused |

The editor highlights YAML and JSON itself. A full code editor such as Monaco is several megabytes and cannot be put in one small page.
