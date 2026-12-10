import os
import json
import uuid

import tempfile
import unittest
from pathlib import Path
import pandas as pd
import pytest
from unittest.mock import Mock, patch
import requests
from qa4sm_api.client_api import Connection, Session, Response, ValidationConfiguration, ValidationInstanceError
from qa4sm_api.globals import ValidationRunNotFoundError, AuthenticationError, _write_dotrc, _load_dotrc
from qa4sm_api.client_api import Access
from qa4sm_api.globals import check_upload_name

try:
    QA4SM_ACCESS = Access.from_available().access
except:
    QA4SM_ACCESS = None


class TestResponse(unittest.TestCase):
    re = [{'username': 'testuser', 'email': 'test.user@test.com',
           'first_name': 'Test', 'last_name': 'User',
           'organisation': 'asd', 'last_login': '2026-03-10T17:28:22.995415Z',
           'date_joined': '2020-07-17T13:11:25Z',
           'country': 'AT', 'orcid': '', 'id': 999, 'copied_runs': [],
           'space_limit': 'unlimited', 'space_limit_value': None,
           'space_left': None, 'is_staff': True, 'is_superuser': True,
           'auth_token': 'ab123'}]

    def setUp(self):
        self.re = Response(self.re, serialize=False)

    def test_data(self):
        data = self.re.data
        assert len(data) == 1
        data = data[0]
        assert data['space_left'] is None
        assert data['username'] == 'testuser'
        assert data['is_staff'] == True

    def test_pandas(self):
        data = self.re.pandas
        assert data['space_left'] is None
        assert data['username'] == 'testuser'
        assert data['is_staff'] == True

    def test_data_when_response_is_none(self):
        response = Response(None, serialize=False)
        with pytest.raises(ValueError, match="No response data"):
            _ = response.data


class TestSession(unittest.TestCase):

    def setUp(self) -> None:
        self.session = Session(instance="test.qa4sm.eu", token="none")

    def test_login_fails(self):
        with pytest.raises(AuthenticationError):
            self.session.login_with_credentials(
                "asd", "asd")

    def test_url_pretty(self):
        url = self.session.url("asd", "jkl/")
        assert url == "https://test.qa4sm.eu/api/asd/jkl/"

        url = self.session.url("asd", "jkl")
        assert url == "https://test.qa4sm.eu/api/asd/jkl"

    @pytest.mark.skipif(QA4SM_ACCESS is None, reason="No credentials found.")
    def test_login(self):
        token = QA4SM_ACCESS[self.session.instance]['token']
        status_code = self.session.login_with_token(token)
        assert status_code == 200

    def test_token_auto_missing_dotrc(self):
        with patch.object(Access, 'from_available') as mock:
            mock.side_effect = FileNotFoundError("No dotrc")
            with pytest.warns(UserWarning, match="Continue as ANONYMOUS"):
                session = Session(instance="test.qa4sm.eu", token="auto")
            assert session.user == "ANONYMOUS"


class TestValidationConfiguration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # fetch once for all tests to limit requests to the server
        cls.config = ValidationConfiguration.from_remote(
            "9aeb663b-e24e-4541-8331-6ec3e0318d1f",
            instance="qa4sm.eu", token="none")

    def test_data_access(self):
        assert self.config['name_tag'] == "Test Case  QA4SM_VA_metrics - Test scaling_no_scaling_DEFAULT"
        assert self.config['interval_to'] == "2024-12-31"
        assert self.config['max_lon'] == 48.3
        assert self.config['min_lat'] == self.config.data['min_lat']

    def test_dump_and_load(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)
            self.config.dump(tmpdir / "config.json")
            also_config = ValidationConfiguration.from_file(
                tmpdir / "config.json")
            assert self.config == also_config

    def test_setitem_key_not_exists(self):
        config = ValidationConfiguration([{'key': 'value'}])
        with pytest.raises(KeyError, match="badkey"):
            config['badkey'] = 'new'


class TestConnectionTestInstance(unittest.TestCase):

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")

    def test_token_is_None(self):
        assert self.con.session.user == "ANONYMOUS"

    def test_get_datasets(self):
        ds = self.con.datasets()
        assert ds.loc[1, "short_name"] == 'C3S_combined'
        assert ds.columns.size > 2

    def test_get_dataset_id(self):
        id = self.con.dataset_id("C3S_combined")
        assert id == 1

    def test_get_versions(self):
        vers = self.con.versions("C3S_combined")
        alsovers = self.con.versions(1)
        assert vers.equals(alsovers)

    def test_get_version_info(self):
        vers = self.con.version_info(70)
        assert vers["short_name"] == "C3S_V202505"
        assert vers["id"] == 70

    def test_get_variable_info(self):
        var = self.con.variable_info("ESA_CCI_RZSM_V09_2", "ESA_CCI_RZSM")
        also_var = self.con.variable_info(68)
        assert isinstance(var, pd.DataFrame)
        assert var.equals(also_var)
        assert var.index.tolist() == [20, 21, 22, 23]
        assert var.iloc[0]["short_name"] == "rzsm_1"
        assert var.loc[20, "short_name"] == "rzsm_1"

    def test_get_variable_info_keeps_service_order(self):
        # GLDAS has several variables, the service lists them by depth
        var = self.con.variable_info(7)
        assert var.index.tolist() == [5, 6, 7, 8]
        assert var.loc[5, "short_name"] == "SoilMoi0_10cm_inst"

    def test_get_filter_info(self):
        id = 1
        fil = self.con.filter_info(id)
        assert fil["name"] == "FIL_ALL_VALID_RANGE"
        assert fil["parameterised"] == False
        assert fil["id"] == id

    def test_get_param_filter_info(self):
        id = 18
        fil = self.con.filter_info(id)
        assert fil["name"] == "FIL_ISMN_NETWORKS"
        assert fil["parameterised"] == True
        assert fil["id"] == id

    def test_get_period(self):
        start, end = self.con.get_period(70)
        assert pd.to_datetime(start) < pd.to_datetime(end)

    def test_download_results(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            val_id = "d9cf81c7-5c1c-4341-8a0c-4d6fcfb91677"
            self.con.download_results(val_id, out_dir=tmpdir,
                                      force_download=True)
            assert f"{val_id}.nc" in os.listdir(tmpdir)
            assert "summary_stats.csv" in os.listdir(tmpdir)
            assert "qa4sm_graphics" in os.listdir(tmpdir)
            assert len(os.listdir(Path(tmpdir) / "qa4sm_graphics")) > 0

    def test_find_multiple_matches(self):
        df = pd.DataFrame({'col': ['a', 'a']}, index=[1, 2])
        with pytest.raises(ValueError, match="Multiple"):
            self.con._find(df, 'a')



@pytest.mark.skipif(QA4SM_ACCESS is None,
                    reason="No Access credentials available.")
class TestConnectionWithToken(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # log in once for all tests to limit requests to the server
        instance = "test.qa4sm.eu"
        token = QA4SM_ACCESS[instance]['token']
        cls.con = Connection(instance=instance, token=token)

    @classmethod
    def tearDownClass(cls):
        cls.con.session.close()

    def test_url(self):
        assert (self.con.url("asd", "jkl/") ==
                "https://test.qa4sm.eu/api/asd/jkl/")

        assert (self.con.url("asd", "jkl") ==
                "https://test.qa4sm.eu/api/asd/jkl")

    def test_user(self):
        user = self.con.user()
        assert user['auth_token'] == QA4SM_ACCESS[self.con.session.instance]['token']
        assert user['username'] == self.con.session.user

    def test_my_validation_runs(self):
        runs = self.con.my_validation_runs()
        assert isinstance(runs, pd.DataFrame)
        assert runs.index.name == "id"
        assert list(runs.columns) == ["name", "datasets", "progress"]

    def test_delete_validation(self):
        # dry run, dummy respone, validation doesn't actually exist
        response = self.con.delete("xx99999999999-9999-9999",
                                   dry_run=True)
        assert isinstance(response, Response)
        assert response.response.status_code == 200

    def test_run_config_validation_with_override(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, 'config.json')
            with open(config_path, 'w') as f:
                f.write('[{"name": "test", "value": 1}]')
            
            with patch.object(self.con, 'run_validation') as mock:
                mock.return_value = pd.Series({'id': 'run123'})
                self.con.run_config_validation(config_path, override={'value': 2})
                assert mock.called
    
    def test_run_config_validation_invalid_override(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, 'config.json')
            with open(config_path, 'w') as f:
                f.write('[{"name": "test"}]')
            
            with pytest.raises(KeyError, match="badkey"):
                self.con.run_config_validation(config_path, override={'badkey': 2})


class TestValidationMonitoring(unittest.TestCase):

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        self.run_id = "9aeb663b-e24e-4541-8331-6ec3e0318d1f"

    def test_validation_status_done_state(self):
        """Test validation status for DONE state"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_response = Mock()
            mock_response.data = [{'status': 'DONE', 'progress': 100}]
            self.con.session.get = lambda url, headers=None: mock_response
            
            status, progress = self.con.validation_status(self.run_id)
            assert status == 'DONE'
            assert progress == 100

    def test_validation_status_running_state(self):
        """Test validation status for RUNNING state"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_response = Mock()
            mock_response.data = [{'status': 'RUNNING', 'progress': 50}]
            self.con.session.get = lambda url, headers=None: mock_response
            
            status, progress = self.con.validation_status(self.run_id)
            assert status == 'RUNNING'
            assert progress == 50

    def test_validation_status_not_found(self):
        """Test validation status when run doesn't exist"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_get.side_effect = requests.exceptions.HTTPError(response=Mock(status_code=404))
            
            status, progress = self.con.validation_status(self.run_id)
            assert status == 'NOT FOUND'
            assert progress == 0

    def test_validation_time(self):
        """Test validation timing retrieval"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_response = Mock()
            mock_response.data = [{
                'start_time': '2024-03-24T10:00:00Z',
                'end_time': '2024-03-24T10:30:00Z'
            }]
            self.con.session.get = lambda url, headers=None: mock_response
            
            start_time, end_time = self.con.validation_time(self.run_id)
            assert start_time is not None
            assert end_time is not None
            assert end_time > start_time

    def test_validation_duration(self):
        """Test validation duration calculation"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_response = Mock()
            mock_response.data = [{
                'duration_seconds': 3600,
                'duration_format': '1h 0m 0s'
            }]
            self.con.session.get = lambda url, headers=None: mock_response
            
            seconds, formatted = self.con.validation_duration(self.run_id)
            assert seconds == 3600
            assert formatted == '1h 0m 0s'


class TestDownloadFunctionality(unittest.TestCase):

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        self.run_id = "9aeb663b-e24e-4541-8331-6ec3e0318d1f"
        self.test_config = {
            'name_tag': 'test',
            'interval_from': '2024-01-01',
            'interval_to': '2024-12-31'
        }

    def test_download_configuration(self):
        """Test downloading and saving validation configuration"""
        with patch.object(self.con.session, 'get') as mock_get:
            mock_response = Mock()
            mock_response.data = [self.test_config.copy()]
            self.con.session.get = lambda url, headers=None: mock_response
            
            config = self.con.download_configuration(self.run_id)
            assert config['name_tag'] == 'test'
            assert config['interval_from'] == '2024-01-01'


class TestErrorCases(unittest.TestCase):

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        self.run_id = "9aeb663b-e24e-4541-8331-6ec3e0318d1f"

    @patch('qa4sm_api.client_api.Connection.validation_exists',
           return_value=False)
    def test_validation_not_found_error(self, mock_exists):
        """Test ValidationRunNotFoundError is raised for invalid run ID"""
        with self.assertRaises(ValidationRunNotFoundError):
            self.con.validation_time(self.run_id)

    def test_validation_run_not_found_error(self):
        error = ValidationRunNotFoundError("run123")
        assert "run123" in str(error)

    def test_validation_instance_error(self):
        error = ValidationInstanceError("msg")
        assert "msg" in str(error)


TEST_UPLOAD_ZIP = Path(__file__).parent / "test_data_csv.zip"


class TestDataOverview(unittest.TestCase):
    """ Connection.data_overview, API calls are mocked. """

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        self.con.session.client.headers["Authorization"] = "Token abc"
        self.datasets = pd.DataFrame(
            {"short_name": ["C3S", "MY DATA"], "versions": [[10, 11], [534]]},
            index=[1, 234])
        variables = {10: [{"id": 1, "short_name": "sm"}],
                     11: [{"id": 1, "short_name": "sm"}],
                     534: [{"id": 600, "short_name": "also_sm"}]}

        def get(url, **kwargs):
            if url.endswith("/dataset-version"):  # bulk list, no 534
                data = [{"id": 10, "short_name": "v10"},
                        {"id": 11, "short_name": "v11"}]
            elif url.endswith("/dataset-version/534"):
                data = [{"id": 534, "short_name": "v1"}]
            else:
                data = variables[int(url.rsplit("/", 1)[1])]
            return Response(data, serialize=False)
        self.get = get

    def _overview(self, **kwargs):
        files = pd.DataFrame({"dataset_id": [234], "version_id": [534]},
                             index=pd.Index(["uuid-1"], name="id"))
        with patch.object(self.con, "datasets", return_value=self.datasets), \
                patch.object(self.con.user_data, "files", return_value=files), \
                patch.object(self.con.session, "get", side_effect=self.get):
            return self.con.data_overview(**kwargs)

    def test_all(self):
        df = self._overview()
        assert list(df.columns) == ["dataset_id", "dataset", "version_id",
                                    "version", "variable_id", "variable",
                                    "own"]
        assert df.values.tolist() == [
            [1, "C3S", 10, "v10", 1, "sm", False],
            [1, "C3S", 11, "v11", 1, "sm", False],
            [234, "MY DATA", 534, "v1", 600, "also_sm", True]]

    def test_own_only(self):
        df = self._overview(own_only=True)
        assert df["dataset_id"].tolist() == [234]

    def test_one_dataset(self):
        df = self._overview(dataset=1)
        assert df["version_id"].tolist() == [10, 11]



class TestUserDataMocked(unittest.TestCase):
    """ Upload / delete of user data, API calls are mocked. """

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        self.con.session.headers = {"Authorization": "Token abc",
                                    "Content-Type": "application/json"}
        self.files = pd.DataFrame(
            {"dataset_id": [234, 235], "version_id": [534, 535]},
            index=pd.Index(["uuid-534", "uuid-535"], name="id"))

    def test_upload_request(self):
        with patch.object(self.con.session, "_request") as mock:
            mock.return_value = "ok"
            re = self.con.user_data.upload(TEST_UPLOAD_ZIP, "MY DATA", "v1.0")
        assert re == "ok"
        args, kwargs = mock.call_args
        assert args == ("POST", "https://test.qa4sm.eu/api/"
                        "upload-user-data-with-token/test_data_csv.zip")
        assert kwargs["headers"] == {"Authorization": "Token abc"}
        assert kwargs["files"]["file"][0] == "test_data_csv.zip"
        assert json.loads(kwargs["data"]["metadata"]) == {
            "dataset_name": "MY DATA", "version_name": "v1.0"}
        # large uploads: connect timeout, but no read timeout
        assert kwargs["timeout"] == (self.con.session._timeout[0], None)

    def test_upload_invalid(self):
        with patch.object(self.con.session, "_request") as mock:
            with pytest.raises(FileNotFoundError):
                self.con.user_data.upload("/nonexistent.zip", "a", "b")
            with pytest.raises(ValueError):
                self.con.user_data.upload(TEST_UPLOAD_ZIP, "a_and_b", "v1")
            with pytest.raises(ValueError):
                self.con.user_data.upload(TEST_UPLOAD_ZIP, "a", "v 1")
        mock.assert_not_called()

    def _upload_with_variable(self, variable, statuses):
        """ Mock upload, followed by preprocessing with the given status
        sequence. Returns the mock for the session's _request. """
        infos = [pd.Series({
            "status": st, "error_message": "bad file",
            "all_variables": [{"name": "sm"}, {"name": "also_sm"}]})
            for st in statuses]
        upload_response = Mock()
        upload_response.response.json.return_value = {"id": "uuid-1"}
        with patch.object(self.con.session, "_request",
                          return_value=upload_response) as mock, \
                patch.object(self.con.user_data, "file",
                             side_effect=infos), \
                patch("qa4sm_api.client_api.time.sleep"):
            self.con.user_data.upload(TEST_UPLOAD_ZIP, "MY DATA", "v1.0",
                                      variable=variable)
        return mock

    def test_upload_select_variable(self):
        mock = self._upload_with_variable(
            "also_sm", ["preprocessing", "preprocessing", "success"])
        assert mock.call_count == 2  # upload, then select variable
        args, kwargs = mock.call_args
        assert args == ("PUT", "https://test.qa4sm.eu/api/"
                        "update-metadata/uuid-1/")
        assert kwargs["json"] == {"field_name": "variable_name",
                                  "field_value": "also_sm"}

    def test_upload_no_variable(self):
        # service picks the variable, no waiting, no extra request
        mock = self._upload_with_variable(None, [])
        assert mock.call_count == 1

    def test_upload_variable_not_in_file(self):
        with pytest.raises(ValueError, match="Available variables"):
            self._upload_with_variable("nope", ["success"])

    def test_wait_for_preprocessing_timeout(self):
        info = pd.Series({"status": "preprocessing"})
        with patch.object(self.con.user_data, "file", return_value=info), \
                patch("qa4sm_api.client_api.time.sleep"), \
                patch("qa4sm_api.client_api.time.time",
                      side_effect=[0, 5, 11]):
            with pytest.raises(TimeoutError):
                self.con.user_data._wait_for_preprocessing("uuid-1", timeout=10)

    def test_upload_preprocessing_failed(self):
        with pytest.raises(ValueError, match="bad file"):
            self._upload_with_variable("sm", ["preprocessing", "failed"])

    def test_files_empty(self):
        # no uploads: empty table, but with the usual columns
        with patch.object(self.con.session, "_request",
                          return_value=Response([], serialize=False)):
            files = self.con.user_data.files()
        assert files.empty
        assert files.index.name == "id"
        _ = files[["dataset_id", "dataset", "version_id", "version",
                   "variable_id", "variable", "upload_date", "status"]]

    def test_files_keeps_unknown_columns(self):
        data = [{"id": "uuid-1", "dataset": 1, "version": 2,
                 "new_field": "x"}]
        with patch.object(self.con.session, "_request",
                          return_value=Response(data, serialize=False)):
            files = self.con.user_data.files(names=False)
        assert files.loc["uuid-1", "new_field"] == "x"
        assert files.loc["uuid-1", "version_id"] == 2
        assert pd.isna(files.loc["uuid-1", "version"])
        assert "upload_date" in files.columns

    def test_files_names(self):
        data = [{"id": "uuid-1", "dataset": 234, "version": 534,
                 "variable": 600},
                {"id": "uuid-2", "dataset": 235, "version": 535,
                 "variable": None}]
        names = {"dataset-version/534": "v1", "dataset-version/535": "v2",
                 "dataset-variable/600": "also_sm"}

        def request(method, url, **kwargs):
            if url.endswith("get-list-of-user-data-files"):
                return Response(data, serialize=False)
            name = names[url.split("/api/")[1]]
            return Response([{"short_name": name}], serialize=False)

        datasets = pd.DataFrame({"short_name": ["MY DATA", "OTHER"]},
                                index=[234, 235])
        with patch.object(self.con.session, "_request",
                          side_effect=request) as mock, \
                patch.object(self.con, "datasets",
                             return_value=datasets) as mock_ds:
            files = self.con.user_data.files()
        mock_ds.assert_called_once_with(exclude_no_files=False)
        assert mock.call_count == 4  # list + 2 versions + 1 variable
        assert list(files.columns[:6]) == [
            "dataset_id", "dataset", "version_id", "version",
            "variable_id", "variable"]
        assert files.loc["uuid-1", ["dataset", "version", "variable"]] \
            .tolist() == ["MY DATA", "v1", "also_sm"]
        assert files.loc["uuid-2", ["dataset", "version"]].tolist() == \
            ["OTHER", "v2"]
        assert pd.isna(files.loc["uuid-2", "variable"])

    def test_files_names_deleted_meanwhile(self):
        # the version was deleted between listing the files and looking up
        # its name (e.g. by another script): no error, the name stays empty
        data = [{"id": "uuid-1", "dataset": 234, "version": 534,
                 "variable": None}]

        def request(method, url, **kwargs):
            if url.endswith("get-list-of-user-data-files"):
                return Response(data, serialize=False)
            response = requests.models.Response()
            response.status_code = 404
            raise requests.exceptions.HTTPError("404", response=response)

        with patch.object(self.con.session, "_request", side_effect=request), \
                patch.object(self.con, "datasets", return_value=pd.DataFrame(
                    {"short_name": []}, dtype=object)):
            files = self.con.user_data.files()
        assert files.loc["uuid-1", "version_id"] == 534
        assert pd.isna(files.loc["uuid-1", "version"])
        assert pd.isna(files.loc["uuid-1", "dataset"])

    def test_files_names_other_http_error(self):
        data = [{"id": "uuid-1", "dataset": 234, "version": 534,
                 "variable": None}]

        def request(method, url, **kwargs):
            if url.endswith("get-list-of-user-data-files"):
                return Response(data, serialize=False)
            response = requests.models.Response()
            response.status_code = 500
            raise requests.exceptions.HTTPError("500", response=response)

        with patch.object(self.con.session, "_request", side_effect=request), \
                patch.object(self.con, "datasets", return_value=pd.DataFrame(
                    {"short_name": []}, dtype=object)):
            with pytest.raises(requests.exceptions.HTTPError):
                self.con.user_data.files()

    def test_select_variable_by_name(self):
        info = pd.Series({"status": "success",
                          "all_variables": [{"name": "sm"},
                                            {"name": "also_sm"}]})
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con, "version_id", return_value=535), \
                patch.object(self.con.user_data, "file", return_value=info), \
                patch.object(self.con.session, "_request") as mock:
            self.con.user_data.select_variable("also_sm", "v1.0", "MY DATA")
        args, kwargs = mock.call_args
        assert args == ("PUT", "https://test.qa4sm.eu/api/"
                        "update-metadata/uuid-535/")
        assert kwargs["json"]["field_value"] == "also_sm"

    def test_delete_by_id(self):
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con.session, "_request") as mock:
            self.con.user_data.delete(535)
            mock.assert_called_once()
            args, _ = mock.call_args
            assert args == ("DELETE", "https://test.qa4sm.eu/api/"
                            "delete-entire-dataset/uuid-535/")

            self.con.user_data.delete(534, keep_dataset=True)
            args, _ = mock.call_args
            assert args == ("DELETE", "https://test.qa4sm.eu/api/"
                            "delete-only-datafile/uuid-534/")

    def test_delete_by_name(self):
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con, "version_id",
                             return_value=534) as mock_vid, \
                patch.object(self.con.session, "_request") as mock:
            self.con.user_data.delete("v1.0", "MY DATA")
            mock_vid.assert_called_once_with("v1.0", "MY DATA")
            args, _ = mock.call_args
            assert args[1].endswith("delete-entire-dataset/uuid-534/")

    def test_delete_dry_run(self):
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con.session, "_request") as mock:
            re = self.con.user_data.delete(534, dry_run=True)
        mock.assert_not_called()
        assert re.response.status_code == 200

    def test_delete_errors(self):
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con.session, "_request") as mock:
            # version name without dataset
            with pytest.raises(ValueError, match="dataset"):
                self.con.user_data.delete("v1.0")
            # not owned by the user / no file
            with pytest.raises(ValueError, match="No uploaded data file"):
                self.con.user_data.delete(999)
        mock.assert_not_called()

        # more than one file for the same version
        files = pd.DataFrame({"dataset_id": [234, 234],
                              "version_id": [534, 534]},
                             index=pd.Index(["uuid-a", "uuid-b"], name="id"))
        with patch.object(self.con.user_data, "files", return_value=files), \
                patch.object(self.con.session, "_request") as mock:
            with pytest.raises(ValueError, match="Multiple data files"):
                self.con.user_data.delete(534)
        mock.assert_not_called()

        # version name is ambiguous
        versions = pd.DataFrame({"short_name": ["v1", "v1"],
                                 "pretty_name": ["a", "b"]}, index=[1, 2])
        with patch.object(self.con, "versions", return_value=versions):
            with pytest.raises(ValueError, match="Multiple"):
                self.con.user_data.delete("v1", "MY DATA")


# All datasets that the tests upload get a name
#   qa4smapi-pytest-<run id>-<random>
# so that leftovers from failed or aborted test runs can be found and deleted.
# Several test runs (e.g. the CI jobs for different Python versions) can use
# the same account at the same time, so a test run only deletes its own
# uploads, and uploads of other runs only when they are old (i.e. that run
# must have ended without cleaning up).
TEST_DATASET_PREFIX = "qa4smapi-pytest-"
TEST_RUN_PREFIX = f"{TEST_DATASET_PREFIX}{uuid.uuid4().hex[:6]}-"
# GitHub stops jobs after 6 hours, any run that uploaded data before this
# is over
STALE_UPLOAD_AGE = pd.Timedelta(hours=24)


def make_test_dataset_name() -> str:
    """ Unique name for a test upload of this test run (27 characters). """
    return f"{TEST_RUN_PREFIX}{uuid.uuid4().hex[:4]}"


def cleanup_test_uploads(con: Connection, prefix: str = TEST_RUN_PREFIX,
                         older_than: pd.Timedelta = None) -> list:
    """
    Delete the uploads of the logged-in user whose dataset name starts with
    prefix (by default: the uploads of this test run). Raises an error if
    any of them is still there afterwards.

    Parameters
    ----------
    con: Connection
        Logged-in connection.
    prefix: str, optional
        Dataset name prefix of the uploads to delete.
    older_than: pd.Timedelta, optional
        Only delete uploads that are older than this.

    Returns
    -------
    deleted: list
        Version IDs of the deleted test uploads.
    """
    def _test_versions():
        files = con.user_data.files()
        selected = files["dataset"].astype(str).str.startswith(prefix)
        if older_than is not None:
            # e.g. "2023-02-16T10:42:16Z" or "2026-12-10T15:18:35.595511Z",
            # uploads without a date are not deleted
            cutoff = pd.Timestamp.now(tz="UTC") - older_than
            is_old = files["upload_date"].map(
                lambda d: isinstance(d, str) and pd.Timestamp(d) < cutoff)
            selected &= is_old.astype(bool)
        return files.loc[selected, "version_id"].astype(int).tolist()

    deleted, errors = [], []
    for vers_id in _test_versions():
        try:
            con.user_data.delete(vers_id)
            deleted.append(vers_id)
        except Exception as e:
            # e.g. another test run deleted it at the same time
            errors.append(f"version {vers_id}: {e}")

    remaining = _test_versions()
    if remaining:
        raise RuntimeError(
            f"Could not delete test uploads {remaining} on "
            f"{con.session.instance}: {errors}")
    return deleted


class TestCleanupTestUploads(unittest.TestCase):
    """ The cleanup only deletes this run's uploads, or old leftovers. """

    def setUp(self):
        self.con = Connection(instance="test.qa4sm.eu", token="None")
        now = pd.Timestamp.now(tz="UTC")
        old = (now - pd.Timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        new = (now - pd.Timedelta(minutes=5)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        other_run = f"{TEST_DATASET_PREFIX}ffffff-0001"
        self.files = pd.DataFrame({
            "dataset": [make_test_dataset_name(), other_run,
                        f"{TEST_DATASET_PREFIX}ffffff-0002", "MY DATA",
                        "MY OLD DATA"],
            "version_id": [1, 2, 3, 4, 5],
            "upload_date": [new, new, old, new, old]},
            index=pd.Index(["a", "b", "c", "d", "e"], name="id"))
        self.deleted = []

    def _cleanup(self, *args, **kwargs):
        def files(*_, **__):
            return self.files[~self.files["version_id"].isin(self.deleted)]

        with patch.object(self.con.user_data, "files", side_effect=files), \
                patch.object(self.con.user_data, "delete",
                             side_effect=self.deleted.append):
            return cleanup_test_uploads(self.con, *args, **kwargs)

    def test_only_this_run(self):
        assert self._cleanup() == [1]

    def test_old_leftovers_of_other_runs(self):
        # the other run's recent upload (2) is kept, user data is never
        # touched
        assert self._cleanup(TEST_DATASET_PREFIX,
                             older_than=STALE_UPLOAD_AGE) == [3]

    def test_delete_fails_but_gone(self):
        # e.g. another run deleted the upload at the same time: no error
        def delete(vers_id):
            self.deleted.append(vers_id)
            raise requests.exceptions.HTTPError("404 Not Found")

        with patch.object(self.con.user_data, "files", side_effect=lambda *a,
                          **k: self.files[~self.files["version_id"].isin(
                              self.deleted)]), \
                patch.object(self.con.user_data, "delete",
                             side_effect=delete):
            assert cleanup_test_uploads(self.con) == []

    def test_delete_fails_still_there(self):
        with patch.object(self.con.user_data, "files",
                          return_value=self.files), \
                patch.object(self.con.user_data, "delete",
                             side_effect=ValueError("server error")):
            with pytest.raises(RuntimeError, match="server error"):
                cleanup_test_uploads(self.con)

    def test_names(self):
        name = make_test_dataset_name()
        assert name.startswith(TEST_RUN_PREFIX)
        assert len(name) <= 30
        check_upload_name(name)


# QA4SM allows 20 uploads per hour and user. Set QA4SM_SKIP_UPLOAD_TESTS=1
# to skip the tests that upload data, e.g. in all but one CI job.
SKIP_UPLOAD_TESTS = os.environ.get(
    "QA4SM_SKIP_UPLOAD_TESTS", "").strip().lower() in ("1", "true", "yes")


@pytest.mark.skipif(QA4SM_ACCESS is None or
                    "test.qa4sm.eu" not in QA4SM_ACCESS,
                    reason="No Access credentials available.")
@pytest.mark.skipif(SKIP_UPLOAD_TESTS,
                    reason="Upload tests disabled (QA4SM_SKIP_UPLOAD_TESTS).")
class TestUserDataRoundTrip(unittest.TestCase):
    """
    Upload test data to test.qa4sm.eu, then delete it again.

    Uploads of this test run are removed after the tests, whether they pass
    or fail. Before the tests, old leftovers of earlier test runs are removed
    (but not the uploads of other test runs that are running at the same
    time).
    """

    @classmethod
    def setUpClass(cls):
        instance = "test.qa4sm.eu"
        token = QA4SM_ACCESS[instance]['token']
        cls.con = Connection(instance=instance, token=token)
        # class cleanups run in reverse order: first delete the test
        # uploads, then close the session. They also run if a test fails.
        cls.addClassCleanup(cls.con.session.close)
        cls.addClassCleanup(cleanup_test_uploads, cls.con, TEST_RUN_PREFIX)
        cleanup_test_uploads(cls.con, TEST_DATASET_PREFIX,
                             older_than=STALE_UPLOAD_AGE)

    def test_upload_and_delete(self):
        # the test data contains 2 variables: "soil_moisture" and
        # "also_soil_moisture", select the second one
        ds_name = make_test_dataset_name()
        self.con.user_data.upload(TEST_UPLOAD_ZIP, ds_name, "v1",
                                  variable="also_soil_moisture",
                                  timeout=600)

        files_before = self.con.user_data.files()
        vers_id = self.con.version_id("v1", ds_name)
        assert vers_id in files_before["version_id"].values

        file_uuid = self.con.user_data.file_uuid(vers_id)
        assert files_before.loc[file_uuid, "version_id"] == vers_id
        assert files_before.loc[file_uuid, "dataset"] == ds_name
        assert files_before.loc[file_uuid, "version"] == "v1"
        assert files_before.loc[file_uuid, "variable"] == \
            "also_soil_moisture"
        available = [v["name"] for v in
                     self.con.user_data.file(file_uuid)["all_variables"]]
        assert sorted(available) == ["also_soil_moisture",
                                     "soil_moisture"]

        variables = self.con.variable_info(vers_id)
        assert list(variables["short_name"]) == ["also_soil_moisture"]

        # switch to the other variable
        self.con.user_data.select_variable("soil_moisture", "v1", ds_name)
        variables = self.con.variable_info(vers_id)
        assert list(variables["short_name"]) == ["soil_moisture"]

        self.con.user_data.delete("v1", ds_name)

        files_after = self.con.user_data.files()
        assert vers_id not in files_after["version_id"].values


class TestGlobalsDotrc(unittest.TestCase):
    """Test _write_dotrc and _load_dotrc"""

    def test_write_dotrc(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, '.qa4smapirc')
            _write_dotrc({"qa4sm.eu": {"token": "t1"}}, path)
            with open(path) as f:
                content = f.read()
            assert "qa4sm.eu" in content
            assert "t1" in content

    def test_load_dotrc_file_not_found(self):
        with pytest.raises(FileNotFoundError, match="credentials file not found"):
            _load_dotrc("/nonexistent/.qa4smapirc")


class TestAccessEnv(unittest.TestCase):
    """Test Access.from_env"""

    def test_from_env_success(self):
        with patch.dict(os.environ, {
            "QA4SM_INSTANCE": "test.qa4sm.eu",
            "QA4SM_TOKEN": "test_token"
        }):
            access = Access.from_env()
            assert access.access["test.qa4sm.eu"] == {"token": "test_token"}


def test_unknown_instance():
    # no backoff between retries, the host will never be reachable
    with pytest.warns(UserWarning), \
            patch.object(Session, '_backoff_factor', 0):
        conn = Connection("unknown_instance.com", token="none")
    with pytest.raises(requests.exceptions.ConnectionError):
        conn.datasets()

if __name__ == '__main__':
    test_unknown_instance()
    #connection = TestConnectionWithToken()
    #connection.setUp()
    #connection.test_url()
