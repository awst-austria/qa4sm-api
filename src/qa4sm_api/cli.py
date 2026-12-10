# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien & AWST
# SPDX-FileCopyrightText: For a full list of authors, see the AUTHORS file.

import os
import click
import requests
from importlib.metadata import version

from qa4sm_api.globals import (
    DEFAULT_INSTANCE, KNOWN_INSTANCES, QA4SM_DOTRC_PATH,
    _connect_with_credentials, _write_dotrc, _load_dotrc
)
from qa4sm_api.client_api import Connection, check_upload_name


def _http_error_message(error: requests.exceptions.HTTPError) -> str:
    """ Error message from the server's response, or the HTTP error. """
    try:
        return error.response.json()["error"]
    except Exception:
        return str(error)


def _echo_table(df) -> None:
    """ Print a DataFrame with left-aligned columns, similar to `column -t`. """
    df = df.astype(object).where(df.notna(), "-")
    widths = {col: max(len(str(col)), df[col].astype(str).str.len().max())
              for col in df.columns}
    click.echo("  ".join(
        str(col).ljust(widths[col]) for col in df.columns).rstrip())
    for _, row in df.iterrows():
        click.echo("  ".join(
            str(row[col]).ljust(widths[col]) for col in df.columns).rstrip())


def _upload_name_callback(ctx, param, value):
    try:
        kind = "dataset" if param.name == "name" else "version"
        return check_upload_name(value, kind, label=f"--{param.name}")
    except ValueError as exc:
        raise click.BadParameter(str(exc)) from exc


instance_option = click.option(
    "--instance", "-i",
    default=DEFAULT_INSTANCE,
    show_default=True,
    help=(
        "QA4SM instance to send trigger the validation run on. "
        f"Common values: {', '.join(KNOWN_INSTANCES)}"
    ),
)

@click.group(short_help="QA4SM API wrapper commands.")
@click.version_option(version=version("qa4sm_api"), prog_name="QA4SM Client API")
def cli():
    pass


@cli.group(short_help="API SETUP COMMANDS, see `qa4sm api --help`.")
def api():
    """
    API setup commands
    """
    pass


@cli.group(short_help="DOWNLOAD COMMANDS, see `qa4sm download --help`.")
def download():
    """
    Download data from QA4SM.
    """
    pass


@cli.group("list", short_help="LIST COMMANDS, see `qa4sm list --help`.")
def list_():
    """
    List information from QA4SM.
    """
    pass


@cli.group(short_help="DATA COMMANDS, see `qa4sm data --help`.")
def data():
    """
    Manage user data on QA4SM.
    """
    pass


def setup_api(instance=DEFAULT_INSTANCE):
    """
    Login to instance via username and password. Retrieve API token and store
    it in ~/.qa4smapirc for future use.
    """
    click.echo(f"Logging in to: {instance}")

    # Prompt for credentials (password input is hidden)
    username = click.prompt("Username")
    password = click.prompt("Password", hide_input=True)

    # Retrieve token from the remote instance
    try:
        cred_access = _connect_with_credentials(
            instance, username, password, False)
    except Exception as exc:
        raise click.ClickException(f"Login failed: {exc}") from exc

    if os.path.isfile(QA4SM_DOTRC_PATH):
        access = _load_dotrc(QA4SM_DOTRC_PATH)
        if instance not in access.keys():
            access[instance] = dict()
        access[instance]['token'] = cred_access[instance]['token']
        access[instance]['username'] = username
        action = "Added"
    else:
        access = dict()
        access[instance] = {'token': cred_access[instance]['token'],
                            'username': username}
        action = "Updated"

    _write_dotrc(access, QA4SM_DOTRC_PATH)

    click.echo(
        click.style(
            f"✓ {action} token for [{instance}] in {QA4SM_DOTRC_PATH}",
            fg="green",
        )
    )


@api.command("setup",
             short_help="Add token to `.qa4smapirc` file.")
@instance_option
def cli_setup(instance: str) -> None:
    """
    Authenticate with a QA4SM instance using your username and password
    to retrieve and store a token for the chosen instance )in ~/.qa4smapirc.
    """
    setup_api(instance)


@api.command("check",
             short_help="Check whether you can access an instance with "
                        "the stored token.")
@instance_option
def cli_check(instance: str) -> None:
    """
    Verify that your stored credentials allow access to a QA4SM instance.
    """
    qa4sm = Connection(instance, token='file', quiet_login=False)
    user = qa4sm.session.user
    if user is not None:
        click.echo(f"Success, you can now send API commands to {instance}!")
    else:
        click.echo("Failed! Please make sure you have configured your "
                   ".qa4smapirc file correctly.")

RUN_NAME_MAX_LEN = 30


def _shorten(text, max_len: int) -> str:
    """ Cut text to max_len characters, mark cut text with "…". """
    text = "" if text is None else str(text)
    return text if len(text) <= max_len else text[:max_len - 1] + "…"


@list_.command(
    "runs",
    short_help="List your validation runs."
)
@click.option(
    "--details", "-d",
    is_flag=True,
    help="Show the full run names and the datasets of each run."
)
@instance_option
def cli_runs(details: bool, instance: str) -> None:
    """
    List all validation runs of the user whose token is stored for the
    chosen instance. By default, long run names are shortened.
    Use the run ID to download results, e.g. `qa4sm download results ID`.

    \b
    Example:
      qa4sm list runs
      qa4sm list runs --details
    """
    qa4sm = Connection(instance, token='file')
    runs = qa4sm.my_validation_runs()

    if runs.empty:
        click.echo(f"No validation runs found on {instance}.")
        return

    runs['progress'] = runs['progress'].astype(str) + "%"
    if details:
        runs['datasets'] = runs['datasets'].str.join(", ")
        runs = runs[['name', 'progress', 'datasets']].copy()
    else:
        runs['name'] = runs['name'].map(
            lambda n: _shorten(n, RUN_NAME_MAX_LEN))
        runs = runs[['name', 'progress']].copy()
    runs['name'] = runs['name'].replace("", None)
    _echo_table(runs.reset_index())


@list_.command(
    "data",
    short_help="List available datasets, versions and variables."
)
@click.option(
    "--mine",
    is_flag=True,
    help="Only list the datasets that you uploaded."
)
@click.option(
    "--dataset",
    default=None,
    help="Only list this dataset (name or ID)."
)
@instance_option
def cli_list_data(mine: bool, dataset: str, instance: str) -> None:
    """
    List the datasets, versions and variables (names and IDs) that are
    available to you: public datasets and, if a token is stored for the
    instance, also your own and shared datasets. Use the IDs in a validation
    configuration.

    \b
    Example:
      qa4sm list data
      qa4sm list data --mine
      qa4sm list data --dataset C3S_combined
    """
    qa4sm = Connection(instance, token='auto')
    logged_in = "Authorization" in qa4sm.session.client.headers
    if mine and not logged_in:
        raise click.ClickException(
            f"--mine requires a stored token for {instance}, "
            f"run `qa4sm api setup` first.")
    if dataset is not None and dataset.isdigit():
        dataset = int(dataset)

    try:
        overview = qa4sm.data_overview(own_only=mine, dataset=dataset)
    except (ValueError, KeyError) as e:
        raise click.ClickException(f"Dataset {dataset} not found.") from e

    if overview.empty:
        click.echo(f"No datasets found on {instance}.")
        return

    if not logged_in:
        overview = overview.drop(columns="own")
    else:
        overview["own"] = overview["own"].map({True: "yes", False: ""})
    _echo_table(overview)


@cli.command(
    "validate",
    short_help="Start a new validation run."
)
@click.argument(
    "CONFIG_FILE",
    type=click.STRING,
)
@instance_option
def cli_validate(config_file: str, instance: str) -> None:
    """
    Start a validation run on QA4SM using the settings from the passed
    configuration.

    \b
    Arguments:
      CONFIG_FILE  Path to the validation configuration to send. Hint: use the
      `qa4sm download config` command to download a template from an existing
      run.
    """
    if not os.path.isfile(config_file):
        raise ValueError("Configuration file {} does not exist."
                         .format(config_file))
    # The above docstring is written to be displayed when calling --help
    qa4sm = Connection(instance, token='file')
    response = qa4sm.run_config_validation(config_file, override=None)

    if not response.empty:
        run_id = response.name
        click.echo(f"Validation run started. See "
                   f"{qa4sm.session.base_url}ui/validation-result/{run_id}.")
    else:
        click.echo("No response received. No validation run started")


@download.command(
    "config",
    short_help="Download validation run configuration file."
)
@click.argument(
    "RUN_ID",
    type=click.STRING,
)
@click.option(
    "--out_path", "-o",
    default=None,
    metavar="PATH",
    help=(
        "Path where the downloaded config file is stored. If not specified, "
        "the current working directory is used. "
        "[default: current directory]"
    ),
)
@instance_option
def cli_download_conf(run_id: str, out_path: str, instance: str) -> None:
    """
    Download the configuration file of an existing online validation run.

    \b
    Arguments:
      RUN_ID  Validation run ID (UUID) to download. The ID is indicated, "
        "e.g., in the validation run URL."
    """
    # The above docstring is written to be displayed when calling --help
    out_path = out_path or os.getcwd()
    qa4sm = Connection(instance, token='file')
    conf = qa4sm.download_configuration(run_id, out_path)

    if conf.empty:
        print(f"Could not download configuration for run {run_id} from "
              f"{instance}. Make sure the run exists.")
    else:
        print(f"Configuration stored at "
              f"{os.path.join(out_path, f"{run_id}.json")}")


@download.command(
    "results",
    short_help="Download validation run results file."
)
@click.argument(
    "RUN_ID",
    type=click.STRING,
)
@click.option(
    "--out_path", "-o",
    default=None,
    metavar="PATH",
    help=(
        "Path where the downloaded results are stored. If not specified, "
        "the current working directory is used. "
        "[default: current directory]"
    ),
)
@instance_option
def cli_download_results(run_id: str, out_path: str, instance: str) -> None:
    """
    Download the configuration file of an existing online validation run.

    \b
    Arguments:
      RUN_ID  Validation run ID (UUID) to download. The ID is indicated
              in the validation run URL.
    """
    # The above docstring is written to be displayed when calling --help
    out_path = out_path or os.getcwd()
    qa4sm = Connection(instance, token='file')
    qa4sm.download_results(run_id, out_path, force_download=True)


@data.command(
    "upload",
    short_help="Upload a user dataset."
)
@click.argument(
    "FILE_PATH",
    type=click.Path(exists=True, dir_okay=False)
)
@click.option(
    "--name",
    required=True,
    callback=_upload_name_callback,
    help="Name of the dataset."
)
@click.option(
    "--version",
    required=True,
    callback=_upload_name_callback,
    help='Name of the version, e.g. "v1.0".'
)
@click.option(
    "--variable",
    default=None,
    help="Variable in the file to validate, e.g. \"sm\". "
         "If not given, QA4SM picks one."
)
@instance_option
def cli_upload_dataset(file_path, name, version, variable, instance):
    """
    Upload a data file to QA4SM.

    \b
    Names must have at most 30 characters:
      --name     letters, digits, spaces and @ _ + -  (no "_and_",
                 "_between_", "_with_", "_for_")
      --version  letters, digits and @ _ + - .

    \b
    Arguments:
      FILE_PATH  Path to the data file (zip with CSV data or NetCDF file) to upload.

    With --variable, the command waits until QA4SM has processed the file
    (this can take long for large files), then selects the variable.

    \b
    Example:
      qa4sm data upload my_data.zip --name MY_DATASET --version v1.0
      qa4sm data upload my_data.nc --name MY_DATASET --version v1.0 --variable sm
    """
    qa4sm = Connection(instance, token='file')
    try:
        qa4sm.user_data.upload(file_path, dataset_name=name,
                               version_name=version, variable=variable)
    except requests.exceptions.HTTPError as e:
        raise click.ClickException(
            f"Upload failed: {_http_error_message(e)}") from e
    except (ValueError, TimeoutError) as e:
        # raised after the upload, while selecting the variable
        raise click.ClickException(
            f"Uploaded {file_path} as {name} {version}, but could not "
            f"select the variable: {e}") from e

    msg = f"Uploaded {file_path} as {name} {version}"
    if variable is not None:
        msg += f", variable: {variable}"
    click.echo(msg + ".")


@data.command(
    "delete",
    short_help="Delete a user dataset that you uploaded."
)
@click.argument("VERSION")
@click.option(
    "--dataset",
    default=None,
    help="Name or ID of the dataset. Required if VERSION is a name."
)
@click.option(
    "--keep-dataset",
    is_flag=True,
    help="Only delete the data file, keep the dataset and version entries."
)
@click.option(
    "--yes", "-y",
    is_flag=True,
    help="Don't ask for confirmation."
)
@instance_option
def cli_delete_dataset(version, dataset, keep_dataset, yes, instance):
    """
    Delete a dataset that you uploaded. This can't be undone.

    \b
    Arguments:
      VERSION  Version ID, or version name together with --dataset.
               See `qa4sm list data --mine`.

    \b
    Example:
      qa4sm data delete 795
      qa4sm data delete v1.0 --dataset MY_DATASET
    """
    qa4sm = Connection(instance, token='file')
    if version.isdigit():
        version = int(version)
    if dataset is not None and dataset.isdigit():
        dataset = int(dataset)

    try:
        file_uuid = qa4sm.user_data.file_uuid(version, dataset)
    except ValueError as e:
        raise click.ClickException(str(e)) from e

    # show what will be deleted
    file_info = qa4sm.user_data.files().loc[file_uuid]
    ds_id, vers_id = int(file_info["dataset"]), int(file_info["version"])
    ds_name = qa4sm.dataset_info(ds_id)["short_name"]
    vers_name = qa4sm.version_info(vers_id)["short_name"]
    what = "the data file of" if keep_dataset else "the dataset"
    description = (f"{what} {ds_name} (ID {ds_id}), version {vers_name} "
                   f"(ID {vers_id}), file {file_info['file_name']}")

    if not yes:
        click.confirm(f"Delete {description} on {instance}?", abort=True)

    try:
        qa4sm.user_data.delete(vers_id, keep_dataset=keep_dataset)
    except requests.exceptions.HTTPError as e:
        raise click.ClickException(
            f"Delete failed: {_http_error_message(e)}") from e
    click.echo(f"Deleted {description}.")
