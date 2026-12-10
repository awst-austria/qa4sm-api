# Command Line Programs

This package includes a `qa4sm` command-line interface that provides convenient access to common QA4SM API operations.

## Quick Start

All CLI commands have the `-i, --instance` option to specify the QA4SM instance, after the command:
```bash
qa4sm <command> --instance qa4sm.eu
```

The default instance is `qa4sm.eu`.

**Note:** Only `qa4sm.eu` is relevant for most users.

## Available Commands

### Authentication Commands

#### `qa4sm api setup`

Authenticate and store your API token for the QA4SM instance.

```bash
qa4sm api setup
```

This command will:
- Prompt you for your QA4SM username and password
- Retrieve your API token from the QA4SM service
- Store the token in `~/.qa4smapirc` for future use

**Options:**
- `-i, --instance TEXT`: QA4SM instance to authenticate with [default: qa4sm.eu]

#### `qa4sm api check`

Verify that your stored credentials allow access to a QA4SM instance.

```bash
qa4sm api check
```

This command will:
- Read your stored token from `~/.qa4smapirc`
- Attempt to login to the specified instance
- Display a success or failure message

**Options:**
- `-i, --instance TEXT`: QA4SM instance to check [default: qa4sm.eu]

**Example output:**
```
Success, you can now send API commands to qa4sm.eu!
```

### Validation Commands

#### `qa4sm validate`

Start a new validation run using a configuration file.

```bash
qa4sm validate CONFIG_FILE
```

This command submits a validation job to the QA4SM service for processing.

**Arguments:**
- `CONFIG_FILE`: Path to the validation configuration JSON file

**Options:**
- `-i, --instance TEXT`: QA4SM instance to submit validation to [default: qa4sm.eu]

**Example:**
```bash
qa4sm validate my_validation_config.json
```

### Download Commands

#### `qa4sm download config`

Download the configuration JSON file from an existing validation run.

```bash
qa4sm download config RUN_ID
```

**Arguments:**
- `RUN_ID`: Validation run ID (UUID) to download configuration for

**Options:**
- `-o, --out_path PATH`: Path where the config file is stored [default: current directory]
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

**Example:**
```bash
qa4sm download config 9aeb663b-e24e-4541-8331-6ec3e0318d1f -o configs/
```

#### `qa4sm download results`

Download all results (NetCDF, graphics, statistics) from a validation run.

```bash
qa4sm download results RUN_ID
```

This command downloads:
- NetCDF data file (`<run_id>.nc`)
- Graphics (extracted to `qa4sm_graphics/` directory)
- Summary statistics CSV (`summary_stats.csv`)

**Arguments:**
- `RUN_ID`: Validation run ID (UUID) to download results for

**Options:**
- `-o, --out_path PATH`: Path where results are stored [default: current directory]
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

**Example:**
```bash
qa4sm download results 9aeb663b-e24e-4541-8331-6ec3e0318d1f -o results/
```

### List Commands

#### `qa4sm list data`

List the datasets, versions and variables, with their names and IDs, that are available to you.
Use the IDs in a validation configuration.

```bash
qa4sm list data [--mine] [--dataset DATASET]
```

**Options:**
- `--mine`: Only list the datasets that you uploaded (requires a stored token)
- `--dataset TEXT`: Only list this dataset (name or ID)
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

Without a stored token, only public datasets are listed. With a token, your own and shared
datasets are listed too, and the column `own` marks the ones you uploaded.

**Example:**
```bash
qa4sm list data --dataset C3S_combined
```
```
dataset_id  dataset       version_id  version      variable_id  variable  own
1           C3S_combined  1           C3S_V201706  1            sm
1           C3S_combined  10          C3S_V201812  1            sm
...
```

#### `qa4sm list runs`

List your validation runs (requires a stored token). Use the run ID e.g. to download the results.

```bash
qa4sm list runs [--details]
```

**Options:**
- `-d, --details`: Show the full run names and the datasets of each run
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

By default, run names longer than 30 characters are shortened:
```
id                                    name                            progress
4c24e65c-5883-45ea-bc1a-f521b81faca1  SMOS L2 vs C3S SM               100%
7a38e557-fdcd-418c-8319-55c5be2960bd  SMOSL2_202203-Report_C3S_abso…  100%
```

### Data Commands

#### `qa4sm data upload`

Upload your own soil moisture data to QA4SM, so that it can be used in validations.

```bash
qa4sm data upload FILE_PATH --name NAME --version VERSION [--variable VARIABLE]
```

**Arguments:**
- `FILE_PATH`: Data file to upload, either a `.zip` file containing CSV files or a NetCDF (`.nc`/`.nc4`) file

**Options:**
- `--name TEXT`: Name of the dataset [required]
- `--version TEXT`: Name of the version, e.g. `v1.0` [required]
- `--variable TEXT`: Variable in the file to validate, e.g. `sm`. If not given, QA4SM picks one.
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

Both names must have at most **30 characters**:
- `--name` may only contain letters, digits, blank spaces and `@ _ + -` (quote names with spaces), and must not contain `_and_`, `_between_`,
  `_with_` or `_for_` (QA4SM uses these in the results to separate dataset names).
- `--version` may only contain letters, digits and `@ _ + - .`

Invalid names are rejected before anything is uploaded.

**Example:**
```bash
qa4sm data upload my_data.zip --name MY_DATASET --version v1.0

# file with more than one variable: choose the one to validate
qa4sm data upload my_data.nc --name MY_DATASET --version v1.0 --variable sm
```

After the upload, QA4SM processes the file in the background. When this is done, the dataset
can be used in validations. With `--variable`, the command waits for this (which can take long
for large files) and then selects the variable. If the variable is not in the file, the data stays
uploaded and the error lists the available variables. See the Python API documentation for
more details.

#### `qa4sm data delete`

Delete a dataset that you uploaded. This can't be undone.

```bash
qa4sm data delete VERSION [--dataset DATASET] [--keep-dataset] [--yes]
```

**Arguments:**
- `VERSION`: Version ID, or version name together with `--dataset` (see `qa4sm list data --mine`)

**Options:**
- `--dataset TEXT`: Name or ID of the dataset, required if `VERSION` is a name
- `--keep-dataset`: Only delete the data file, but keep the dataset and version entries
- `-y, --yes`: Don't ask for confirmation
- `-i, --instance TEXT`: QA4SM instance [default: qa4sm.eu]

The command shows the dataset, version and file it is about to delete and asks for
confirmation. Only data that you uploaded can be deleted.

**Example:**
```bash
qa4sm data delete v1.0 --dataset MY_DATASET
qa4sm data delete 795 --yes
```

## Common Workflow

A typical workflow using the CLI:

```bash
# 1. Set up authentication (first time only)
qa4sm api setup

# 2. Check that authentication works
qa4sm api check

# 3. Find the IDs of the datasets, versions and variables to validate
qa4sm list data

# 4. Download a configuration template from an existing run
qa4sm download config 9aeb663b-e24e-4541-8331-6ec3e0318d1f -o templates/

# 5. Edit the configuration template
vim templates/9aeb663b-e24e-4541-8331-6ec3e0318d1f.json

# 6. Submit a new validation with your configuration
qa4sm validate my_config.json

# 7. Download the results when the validation is complete
qa4sm download results <new_run_id> -o results/
```

## Getting Help

Get help for any command:

```bash
# General help
qa4sm --help

# Help for a group of commands or a specific command
qa4sm api --help
qa4sm list --help
qa4sm download --help
qa4sm data --help
qa4sm validate --help
qa4sm data upload --help
```

## Notes

- The CLI uses the same authentication mechanism (`~/.qa4smapirc`) as the Python API
- All commands output helpful messages about their progress
- The download commands will create directories if they don't exist
- Run IDs are UUIDs; list them with `qa4sm list runs`, or find them in the validation URLs on the QA4SM web interface
- Only `qa4sm.eu` is relevant for most users; other instances (test.qa4sm.eu, etc.) are for development purposes only