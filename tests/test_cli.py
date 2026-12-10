from pathlib import Path
from unittest.mock import patch, Mock

import pandas as pd
import requests
from click.testing import CliRunner

from qa4sm_api.cli import cli

TEST_UPLOAD_ZIP = str(Path(__file__).parent / "test_data_csv.zip")


def test_cli_upload():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        mock_con.return_value.user_data.upload.return_value.response.ok = True
        result = CliRunner().invoke(cli, [
            "data", "upload", TEST_UPLOAD_ZIP, "--name", "MY DATA",
            "--version", "v1.0", "--instance", "test.qa4sm.eu"])

    assert result.exit_code == 0, result.output
    assert "Uploaded" in result.output
    mock_con.assert_called_once_with("test.qa4sm.eu", token="file")
    mock_con.return_value.user_data.upload.assert_called_once_with(
        TEST_UPLOAD_ZIP, dataset_name="MY DATA", version_name="v1.0",
        variable=None)


def _invoke_upload(*extra_args, upload_side_effect=None):
    with patch("qa4sm_api.cli.Connection") as mock_con:
        mock_con.return_value.user_data.upload.side_effect = \
            upload_side_effect
        result = CliRunner().invoke(cli, [
            "data", "upload", TEST_UPLOAD_ZIP, "--name", "MY DATA",
            "--version", "v1.0", *extra_args])
    return result, mock_con


def test_cli_upload_variable():
    result, mock_con = _invoke_upload("--variable", "also_soil_moisture")
    assert result.exit_code == 0, result.output
    assert "variable: also_soil_moisture" in result.output
    _, kwargs = mock_con.return_value.user_data.upload.call_args
    assert kwargs["variable"] == "also_soil_moisture"


def test_cli_upload_http_error():
    # the server's error message is shown, not a traceback
    response = Mock()
    response.json.return_value = {"success": False,
                                  "error": "File format not supported."}
    error = requests.exceptions.HTTPError("400 Client Error",
                                          response=response)
    result, _ = _invoke_upload(upload_side_effect=error)
    assert result.exit_code == 1
    assert "Upload failed: File format not supported." in result.output
    assert "Traceback" not in result.output


def test_cli_upload_http_error_no_json():
    response = Mock()
    response.json.side_effect = ValueError("no json")
    error = requests.exceptions.HTTPError("502 Bad Gateway",
                                          response=response)
    result, _ = _invoke_upload(upload_side_effect=error)
    assert result.exit_code == 1
    assert "Upload failed: 502 Bad Gateway" in result.output


def test_cli_upload_variable_not_found():
    error = ValueError("Variable 'x' not found in uploaded file. "
                       "Available variables: ['sm']")
    result, _ = _invoke_upload("--variable", "x", upload_side_effect=error)
    assert result.exit_code == 1
    assert "could not select the variable" in result.output
    assert "Available variables: ['sm']" in result.output


def test_cli_upload_invalid_name():
    # invalid names are rejected before connecting to QA4SM
    with patch("qa4sm_api.cli.Connection") as mock_con:
        result = CliRunner().invoke(cli, [
            "data", "upload", TEST_UPLOAD_ZIP, "--name", "soil_and_water",
            "--version", "v1"])

    assert result.exit_code != 0
    assert "_and_" in result.output
    mock_con.assert_not_called()


def test_cli_upload_missing_file():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        result = CliRunner().invoke(cli, [
            "data", "upload", "/nonexistent.zip", "--name", "MY DATA",
            "--version", "v1"])

    assert result.exit_code != 0
    mock_con.assert_not_called()


OVERVIEW = pd.DataFrame(
    [[1, "C3S_combined", 10, "v201812", 1, "sm", False],
     [234, "MY DATA", 534, "v1", 600, None, True]],
    columns=["dataset_id", "dataset", "version_id", "version",
             "variable_id", "variable", "own"])


def _mock_connection(mock_con, logged_in=True):
    con = mock_con.return_value
    con.session.client.headers = {"Authorization": "Token x"} \
        if logged_in else {}
    con.data_overview.return_value = OVERVIEW
    return con


def test_cli_list_data():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_connection(mock_con)
        result = CliRunner().invoke(cli, ["list", "data"])
    assert result.exit_code == 0, result.output
    con.data_overview.assert_called_once_with(own_only=False, dataset=None)
    lines = result.output.splitlines()
    assert lines[0].split() == ["dataset_id", "dataset", "version_id",
                                "version", "variable_id", "variable", "own"]
    assert lines[1].split() == ["1", "C3S_combined", "10", "v201812", "1",
                                "sm"]
    # missing variable is shown as "-"
    assert lines[2].split() == ["234", "MY", "DATA", "534", "v1", "600",
                                "-", "yes"]


def test_cli_list_data_options():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_connection(mock_con)
        result = CliRunner().invoke(cli, ["list", "data", "--mine",
                                          "--dataset", "234"])
    assert result.exit_code == 0, result.output
    con.data_overview.assert_called_once_with(own_only=True, dataset=234)


def test_cli_list_data_anonymous():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        _mock_connection(mock_con, logged_in=False)
        result = CliRunner().invoke(cli, ["list", "data"])
        assert result.exit_code == 0, result.output
        assert "own" not in result.output.splitlines()[0].split()

        result = CliRunner().invoke(cli, ["list", "data", "--mine"])
        assert result.exit_code == 1
        assert "qa4sm api setup" in result.output


def test_cli_list_data_empty():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_connection(mock_con)
        con.data_overview.return_value = OVERVIEW.iloc[:0]
        result = CliRunner().invoke(cli, ["list", "data", "--mine"])
    assert result.exit_code == 0
    assert "No datasets found" in result.output


def _mock_delete_connection(mock_con):
    con = mock_con.return_value
    con.user_data.file_uuid.return_value = "uuid-1"
    con.user_data.files.return_value = pd.DataFrame(
        {"dataset": [234], "version": [534], "file_name": ["data.zip"]},
        index=pd.Index(["uuid-1"], name="id"))
    con.dataset_info.return_value = pd.Series({"short_name": "MY DATA"})
    con.version_info.return_value = pd.Series({"short_name": "v1"})
    return con


def test_cli_delete_confirm():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_delete_connection(mock_con)
        result = CliRunner().invoke(
            cli, ["data", "delete", "v1", "--dataset", "MY DATA"], input="y\n")
    assert result.exit_code == 0, result.output
    con.user_data.file_uuid.assert_called_once_with("v1", "MY DATA")
    con.user_data.delete.assert_called_once_with(534, keep_dataset=False)
    assert "MY DATA (ID 234), version v1 (ID 534)" in result.output
    assert "Deleted" in result.output


def test_cli_delete_abort():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_delete_connection(mock_con)
        result = CliRunner().invoke(cli, ["data", "delete", "534"],
                                    input="n\n")
    assert result.exit_code == 1
    con.user_data.file_uuid.assert_called_once_with(534, None)
    con.user_data.delete.assert_not_called()


def test_cli_delete_yes_keep_dataset():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_delete_connection(mock_con)
        result = CliRunner().invoke(
            cli, ["data", "delete", "534", "--keep-dataset", "--yes"])
    assert result.exit_code == 0, result.output
    con.user_data.delete.assert_called_once_with(534, keep_dataset=True)
    assert "data file of" in result.output


def test_cli_delete_not_found():
    with patch("qa4sm_api.cli.Connection") as mock_con:
        con = _mock_delete_connection(mock_con)
        con.user_data.file_uuid.side_effect = ValueError(
            "No uploaded data file owned by user x found for version 9.")
        result = CliRunner().invoke(cli, ["data", "delete", "9", "--yes"])
    assert result.exit_code == 1
    assert "No uploaded data file" in result.output
    con.user_data.delete.assert_not_called()


RUNS = pd.DataFrame(
    {"name": ["short", "a very long validation run name that goes on", ""],
     "datasets": [["C3S", "SMOS"], ["ERA5"], []],
     "progress": [100, 45, 0]},
    index=pd.Index(["id-1", "id-2", "id-3"], name="id"))


def _invoke_runs(*args, runs=RUNS):
    with patch("qa4sm_api.cli.Connection") as mock_con:
        mock_con.return_value.my_validation_runs.return_value = runs.copy()
        return CliRunner().invoke(cli, ["list", "runs", *args])


def test_cli_list_runs_compact():
    result = _invoke_runs()
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == ["id", "name", "progress"]
    assert lines[1].split() == ["id-1", "short", "100%"]
    # long name is shortened to 30 characters
    assert "a very long validation run na…" in lines[2]
    assert "goes on" not in result.output
    assert lines[3].split() == ["id-3", "-", "0%"]
    assert "C3S" not in result.output
    # no trailing blanks
    assert all(line == line.rstrip() for line in lines)


def test_cli_list_runs_details():
    result = _invoke_runs("--details")
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == ["id", "name", "progress", "datasets"]
    assert "a very long validation run name that goes on" in lines[2]
    assert lines[1].endswith("C3S, SMOS")


def test_cli_list_runs_empty():
    result = _invoke_runs(runs=RUNS.iloc[:0])
    assert result.exit_code == 0
    assert "No validation runs found" in result.output
