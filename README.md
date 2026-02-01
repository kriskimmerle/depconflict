# depconflict

**Pre-install dependency conflict predictor for Python packages.**

Predict whether adding a new Python package will cause version conflicts with your existing dependencies — **BEFORE** you install anything.

## Why?

Ever run `pip install something` only to have it break your entire environment by upgrading/downgrading incompatible dependencies? `depconflict` checks for conflicts before installation, saving you time and headaches.

## Features

- ✅ **Zero dependencies** — Pure Python stdlib only
- ✅ **Pre-install checking** — Know before you break your environment
- ✅ **Transitive dependency analysis** — Checks dependencies of dependencies (configurable depth)
- ✅ **Multiple formats** — Supports requirements.txt and pyproject.toml
- ✅ **CI-friendly** — Exit codes and JSON output for automation
- ✅ **Fast** — Caches PyPI API responses during analysis

## Installation

Just download and run — no pip install needed!

```bash
curl -O https://raw.githubusercontent.com/kriskimmerle/depconflict/main/depconflict.py
chmod +x depconflict.py
```

Or clone the repo:

```bash
git clone https://github.com/kriskimmerle/depconflict.git
cd depconflict
```

## Usage

### Basic check

```bash
python3 depconflict.py flask==3.0.0
```

This checks if `flask==3.0.0` is compatible with your `requirements.txt`.

### Specify a requirements file

```bash
python3 depconflict.py flask==3.0.0 -r myproject/requirements.txt
```

### Check against pyproject.toml

```bash
python3 depconflict.py numpy==1.24.0 -r pyproject.toml
```

### CI mode (exit 1 on conflict)

```bash
python3 depconflict.py flask==3.0.0 --check
```

### JSON output

```bash
python3 depconflict.py flask==3.0.0 --format json
```

### Quiet mode (only show conflicts)

```bash
python3 depconflict.py flask==3.0.0 --quiet
```

### Control dependency depth

```bash
python3 depconflict.py flask==3.0.0 --depth 5
```

## Example Output

```
$ python3 depconflict.py flask==3.0.0 -r examples/requirements_conflict.txt

Checking: flask==3.0.0 against examples/requirements_conflict.txt (3 packages)

Fetching flask==3.0.0 dependencies from PyPI...
  flask==3.0.0 requires:
    Werkzeug>=3.0.0
    Jinja2>=3.1.2
    itsdangerous>=2.1.2
    click>=8.1.3
    blinker>=1.6.2

Resolving transitive dependencies (depth 3)...

✓ blinker: no conflict (new dependency)
⚠ CONFLICT FOUND:
  click:
    existing: click>=7.0,<8.0
    flask==3.0.0 requires: click>=8.1.3
    These constraints are incompatible!

✓ itsdangerous: no conflict (new dependency)
✓ jinja2: compatible
✓ requests: compatible
✓ werkzeug: no conflict (new dependency)

Result: 1 conflict(s), 2 compatible, 3 new
```

## CLI Options

```
depconflict [OPTIONS] PACKAGE[==VERSION]

Options:
  -r, --requirements FILE   Requirements file (default: requirements.txt)
  --depth N                 Transitive dependency depth (default: 3)
  --format text|json        Output format (default: text)
  --check                   Exit 1 if conflicts found (CI mode)
  --show-tree               Show full dependency tree
  --timeout N               HTTP timeout in seconds (default: 10)
  -q, --quiet               Only show conflicts
  -h, --help                Show help message
```

## How It Works

1. **Parse** your existing requirements (requirements.txt or pyproject.toml)
2. **Fetch** the new package's dependencies from PyPI JSON API
3. **Resolve** transitive dependencies recursively (with configurable depth)
4. **Check** all version constraints for compatibility
5. **Report** conflicts, compatible packages, and new dependencies

## Version Constraint Support

Supports PEP 440 version specifiers:

- `==1.2.3` (exact)
- `>=1.2.0` (minimum)
- `<=2.0.0` (maximum)
- `!=1.5.0` (exclusion)
- `~=1.2.0` (compatible release: >=1.2.0,<1.3.0)
- `>=1.0,<2.0` (compound)

## Limitations

- Environment markers (e.g., `; python_version >= "3.8"`) are ignored
- Package extras (e.g., `requests[security]`) are parsed but not resolved
- URL dependencies are skipped
- Does not access your actual installed packages (reads requirements files only)

## Use Cases

### Before installing a new package
```bash
depconflict django==5.0 && pip install django==5.0
```

### In CI pipelines
```bash
depconflict new-package==1.0.0 --check --quiet
```

### Checking multiple packages
```bash
for pkg in flask django fastapi; do
    echo "Checking $pkg..."
    depconflict $pkg --quiet
done
```

## Contributing

This is a single-file tool with zero dependencies by design. Contributions welcome!

## License

MIT License - see LICENSE file.

## Author

Built by [@kriskimmerle](https://github.com/kriskimmerle)
