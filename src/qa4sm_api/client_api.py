# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien & AWST
# SPDX-FileCopyrightText: For a full list of authors, see the AUTHORS file.

import json
import warnings
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import pandas as pd
from typing import Union, Optional, List
import os
import time
import zipfile
from pathlib import Path
from datetime import datetime
import pprint as pprint

from qa4sm_api.globals import (
    QA4SM_DOTRC_PATH,
    ValidationRunNotFoundError,
    AuthenticationError,
    ValidationInstanceError,
    _load_dotrc,
    make_dummy_ok_response,
    Qa4smEnvironmentError,
    check_upload_name
)


class Response:

    def __init__(self, response, serialize=True):
        self.response = response
        if serialize:
            self.response = self.response.json()

    @property
    def data(self) -> List[dict]:
        if self.response is None:
            raise ValueError("No response data is available")
        elif isinstance(self.response, dict):
            response = [self.response]
        else:
            response = self.response

        return response

    @property
    def pandas(self) -> Union[pd.DataFrame, pd.Series]:
        """ Get all request return data as a DataFrame """
        df = pd.DataFrame.from_dict(self.data, orient='columns') \
                           .set_index('id') \
                           .sort_index()
        if len(df.index) == 1:
            return df.iloc[0, :]  # dtype: pd.Series
        else:
            return df  # dtype: pd.DataFrame


class Access:

    def __init__(self, access):
        """
        Initialize the Access class with credentials to the API.
        """
        self.access = access

    def __repr__(self):
        try:
            instances = list(self.access.keys())
            n = len(instances)
        except TypeError:
            instances = []
            n = 0
        return f"{n} QA4SM Instances: {instances}"

    def __getitem__(self, item):
        return self.access[item]

    @classmethod
    def from_available(cls):
        # Try first if the environment variables are set
        try:
            return cls.from_env()
        except Qa4smEnvironmentError:
            return cls.from_dotrcfile()

    @classmethod
    def from_env(cls):
        try:
            instance = os.environ["QA4SM_INSTANCE"]
        except KeyError:
            raise Qa4smEnvironmentError(
                "QA4SM_INSTANCE not found in environment variables.")
        try:
            token = os.environ["QA4SM_TOKEN"]
        except KeyError:
            raise Qa4smEnvironmentError(
                "QA4SM_TOKEN not found in environment variables.")
        access = {instance: {"token": token}}

        return cls(access)

    @classmethod
    def from_dotrcfile(cls, path=QA4SM_DOTRC_PATH):
        """
        Load access from dotrc file.

        Parameters
        ----------
        path: str
            Path to the dotrc file
        """
        config = _load_dotrc(path)
        return cls(config)

    @classmethod
    def with_token(cls, instance, token):
        """
        Load access with token for a specific instance.

        Parameters
        ----------
        instance: str
            QA4SM instance name
        token: str
            API token for the instance

        Returns
        -------
        Access
            Access object with token
        """
        return cls({instance: {'token': token}})

    @classmethod
    def without_token(cls, instance):
        """
        Create access for instance without token (limited access).

        Parameters
        ----------
        instance: str
            QA4SM instance name

        Returns
        -------
        Access
            Access object with None token (limited access)
        """
        warnings.warn(f"No token was found for {instance}, "
                      f"continue as anonymous "
                      f"user (with limited access)")
        return cls({instance: {'token': None}})


class Session:
    """
    Wrapper to send API request to QA4SM after authentication.
    """
    # Retry policy for all requests. Connection errors are retried with
    # exponential backoff (1, 2, 4, 8, ... s) so that a temporarily
    # unreachable or rate-limiting server is not hammered with requests.
    # Read errors and status-code retries only apply to idempotent methods
    # (urllib3 default), so a POST that reached the server is never re-sent.
    _max_retries = 5
    _backoff_factor = 1.0
    _retry_status = (429, 500, 502, 503, 504)
    # (connect, read) timeout in seconds
    _timeout = (10, 60)

    def __init__(self,
                 instance="qa4sm.eu",
                 token="auto",
                 protocol="https",
                 quiet_login=True):
        """
        Session to send requests to QA4SM via API.

        Parameters
        ----------
        instance: str, optional (default: 'qa4sm.eu')
            Base URL to send API requests to
        token: str, optional (default: None)
            To authenticate with QA4SM API pass your token.
            While some request work without authentication, all
            user-specific request need you to log in first.
            - "auto" (default) will try "file" first and continue with "none" otherwise.
            - "file" uses the token from the ~/.qa4smapirc file (error if not found).
            - "none" to force not setting a token even if .qa4smapirc is found.
            - "<token>" pass a valid token to use it directly (without checking .qa4smapirc)
        protocol: Literal['http', 'https'], optional (default: 'https')
            Developer setting. Use https for the public instances (test, prod)
            or http for local instances.
            e.g., 127.0.0.1:8000
        quiet_login: bool, optional
            Don't print welcome message on login.
        """
        self.headers = {"Content-Type": "application/json"}
        self.instance = instance
        self.base_url = f"{protocol}://{self.instance}/"
        self.api_url = self.base_url + "api/"
        self.quiet_login = quiet_login

        self.client = self._make_client()
        self.response = None

        if token == "auto":
            try:
                self.access = Access.from_available()
            except FileNotFoundError as e:
                warnings.warn(f"{str(e)}. Continue as ANONYMOUS user.")
                self.access = Access.without_token(self.instance)
        elif token == "file":
            self.access = Access.from_dotrcfile()
        elif token is None or token.lower() == "none":
            self.access = Access.without_token(self.instance)
        elif isinstance(token, str):
            self.access = Access.with_token(self.instance, token)
        else:
            raise NotImplementedError("token must be one of "
                                      "['auto', 'file', 'none', or <TOKEN>]")

        self.user = "ANONYMOUS"
        if instance not in list(self.access.access.keys()):
            raise ValidationInstanceError(
                f"Unknown instance {instance}. "
                f"Please add it to your .qa4smapirc file.")
        else:
            token = self.access[instance]['token']
        if token is not None:
            _ = self.login_with_token(token)
        else:
            warnings.warn("No token was passed, limited API access. "
                          "Only public API calls are possible.")

    def __repr__(self):
        return f"{self.user}@{self.instance}"

    @classmethod
    def _make_client(cls) -> requests.Session:
        """
        HTTP client that reuses connections and retries transient errors.
        """
        retry = Retry(
            total=cls._max_retries,
            connect=cls._max_retries,
            read=cls._max_retries,
            status=cls._max_retries,
            backoff_factor=cls._backoff_factor,
            status_forcelist=cls._retry_status,
            respect_retry_after_header=True,
            raise_on_status=False,  # return last response -> HTTPError below
        )
        client = requests.Session()
        adapter = HTTPAdapter(max_retries=retry)
        client.mount("https://", adapter)
        client.mount("http://", adapter)
        return client

    def close(self):
        """ Close all pooled connections. """
        self.client.close()

    def _request(self, method, url, serialize=True, **kwargs) -> Response:
        kwargs.setdefault("timeout", self._timeout)
        response = self.client.request(method, url, **kwargs)
        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError:
            response.close()
            raise
        response = Response(response, serialize=serialize)
        self.response = response
        return response

    def url(self, *args) -> str:
        # Join URL parts
        args = [str(a) for a in args]
        url = '/'.join(args).replace('//', '/')

        return self.api_url + url

    def login_with_token(self, token) -> int:
        """
        status_code
        200: OK, login successful
        """
        self.headers["Authorization"] = f"Token {token}"
        re = self.get(self.url("auth/login"), headers=self.headers)
        self.client.headers["Authorization"] = f"Token {token}"
        username = re.pandas['username']
        if not self.quiet_login:
            print(f"Hi, {username}! You're successfully logged "
                  f"in at {self.api_url}!")
        self.user = username
        self.access = Access(
            {self.instance: {
                'token': token,
                'username': self.user
            }})
        return 200

    def login_with_credentials(self, username=None, password=None):
        """
        Authenticate with username and password to receive a token for
        subsequent requests.

        Parameters
        ----------
        username: str
            Username for the chosen QA4SM instance.
        password: str
            Password for the chosen QA4SM instance.
        quiet: bool, optional (default: False)
            Suppress welcome message.

        Returns
        -------
        token: str
            user login token
        """
        data = {'username': username, 'password': password}
        try:
            response = self.post(self.url("auth/login"), data=data)
        except requests.exceptions.HTTPError as _:
            raise AuthenticationError(
                f"Login failed for {username} with the passed "
                f"credentials. Please make sure that the chosen "
                f"username/password combination is valid for "
                f"{self.instance}.")
        token = response.pandas['auth_token']
        if token is None:
            raise AuthenticationError(
                f"User does not have a "
                f"token yet. Please request one first at "
                f"https://qa4sm.eu/ui/user-profile.")
        self.login_with_token(token)
        return token

    def delete(self, url, serialize=True, dry_run=False, **kwargs):
        """
        Send a DELETE request to the API. Transient errors are retried.

        Parameters
        ----------
        url: str
            URL to send the request to
        serialize: bool, optional
            Whether the response should be json serialized
        dry_run: bool, optional
            Don't perform the actual deletion. Return dummy response.
        kwargs:
            Additional kwargs are passed to requests.delete

        Returns
        -------
        Response
            Response from the API
        """
        if self.headers is None:
            raise ValueError("No headers found to post request.")

        if dry_run:
            response = Response(make_dummy_ok_response(), serialize=serialize)
            self.response = response
            return response

        return self._request("DELETE", url, serialize=serialize,
                             headers=self.headers, **kwargs)

    def post(self, url, data, serialize=True, **kwargs) -> Response:
        """
        Send a POST request to the API.

        Parameters
        ----------
        url: str
            URL to send the request to
        data: dict
            Data to include in the request body
        serialize: bool, optional
            Whether the response should be json serialized
        kwargs:
            Additional kwargs are passed to requests.post

        Returns
        -------
        Response
            Response from the API
        """
        if self.headers is None:
            raise ValueError("No headers found to post request.")

        return self._request("POST", url, serialize=serialize,
                             headers=self.headers, json=data, **kwargs)

    def put(self, url, data, serialize=True, **kwargs) -> Response:
        """
        Send a PUT request to the API.

        Parameters
        ----------
        url: str
            URL to send the request to
        data: dict
            Data to include in the request body
        serialize: bool, optional
            Whether the response should be json serialized
        kwargs:
            Additional kwargs are passed to requests.put

        Returns
        -------
        Response
            Response from the API
        """
        if self.headers is None:
            raise ValueError("No headers found to put request.")

        return self._request("PUT", url, serialize=serialize,
                             headers=self.headers, json=data, **kwargs)

    def get(self, url, serialize=True, **kwargs) -> Response:
        """
        Send a GET request to the API.

        Parameters
        ----------
        url: str
            URL to send the request to
        serialize: bool, optional
            Whether the response should be json serialized
        kwargs:
            Additional kwargs are passed to requests.get

        Returns
        -------
        Response
            Response from the API
        """
        return self._request("GET", url, serialize=serialize, **kwargs)


class ValidationConfiguration:

    def __init__(self, config_data: dict):
        self.data = config_data[0] if len(config_data) == 1 else config_data

    def __repr__(self):
        return f"{self.__class__.__name__}(data={pprint.pformat(self.data)})"

    def __getitem__(self, item):
        return self.data[item]

    def __setitem__(self, key, value):
        if key not in self.data.keys():
            raise KeyError(f"{key} is not in the configuration.")
        self.data[key] = value

    def __eq__(self, other):
        return self.data == other.data

    @property
    def empty(self):
        return len(self.data) == 0

    def dump(self, path):
        """
        Dump the configuration to a new json file.

        Parameters
        ----------
        path: str or Path
            Path to json file to create
        """
        with open(Path(path), 'w') as jfile:
            json.dump(self.data, jfile, indent=2)

    @classmethod
    def from_remote(cls, run_id, **connection_kwargs):
        """
        Load a configuration from an existing remote run. Configs are
        public, so it's not necessary to authenticate.

        Parameters
        ----------
        run_id: str
            UID of the validation run at the chosen instance
            (see connection_kwargs).
        instance: str, optional (default: "qa4sm.eu")
            see qa4sm_api.client_api.Connection
        token: str, optional
            see qa4sm_api.client_api.Connection
        protocol: str, optional
            see qa4sm_api.client_api.Connection
        """
        connection = Connection(**connection_kwargs)
        config = connection.download_configuration(run_id=run_id)
        return cls(config_data=config.data)

    @classmethod
    def from_file(cls, path):
        """
        Load a configuration from a json file.

        Parameters
        ----------
        path: str or Path
            Path to the json file to load
        """
        with open(Path(path), 'r', encoding='utf-8') as file:
            data = json.load(file)

        return cls(data)


class Connection:
    """
    Communication with QA4SM.
    """

    def __init__(self,
                 instance: str = "qa4sm.eu",
                 token="auto",
                 protocol="https",
                 quiet_login=True):
        """
        Parameters
        ----------
        instance: str, optional (default: "qa4sm.eu")
            service URL or IP:PORT, e.g
            - qa4sm.eu [productive]
            - test.qa4sm.eu [test]
            - test2.qa4sm.eu [test2]
            - 0.0.0.0:8000 [develop]
        token: str, optional
            Authentication user token (required to POST)
            - "auto" (default) will try "file" first and continue with "none"
              otherwise.
            - "file" will search for a token in a .qa4smapirc file
            - "none" will force not using a token (only public commands)
            - "<token>" will use the passed token directly
        protocol: str, optional
            Developer setting. Use https for the public instances (test, prod)
            or http for local instances.
            e.g., 127.0.0.1:8000
        quiet_login: bool, optional
            Don't print welcome message on login.
        """
        self.session = Session(instance, token, protocol, quiet_login)
        # upload and manage the user's own datasets
        self.user_data = UserData(self)

    def __repr__(self):
        s = f"{type(self).__module__}.{type(self).__qualname__}"
        return f"{s}(session={self.session})"

    def _verify_connection(self):
        self.user()

    def url(self, *args, **kwargs) -> str:
        return self.session.url(*args, **kwargs)

    def login(self, username, password):
        self.session.login_with_credentials(username, password)

    def user(self) -> pd.Series:
        re = self.session.get(
            self.url("auth/login"), headers=self.session.headers)
        return re.pandas

    def _find(self, df, val):
        """
        In the passed dataframe, find the rows (ids) that contain val.
        Will throw an error if the value is not found or if multiple
        are found.

        Parameters
        ----------
        df: pd.DataFrame
            Pandas Dataframe to search
        val: Any
            Value to find

        Returns
        -------
        id: int
        """
        idx = df[df.eq(val).any(axis=1)].index.tolist()
        if len(idx) == 0:
            raise ValueError(f"{val} was not found. "
                             f"Please pass a valid name or ID.")
        elif len(idx) > 1:
            raise ValueError(f"Multiple instances for {val} found. "
                             f"Please pass a unique name or ID.")
        else:
            idx = idx[0]

        return int(idx)

    def dataset_id(self, dataset: str) -> int:
        """
        Get dataset ID from short name.

        Parameters
        ----------
        dataset: str
            Dataset short name

        Returns
        -------
        id: int
            Dataset ID
        """
        datasets = self.datasets()[['short_name', 'pretty_name']]
        return self._find(datasets, dataset)

    def version_id(self, version, dataset):
        """
        Get the version ID for a passed version name

        Parameters
        ----------
        version: str
            Version name
        dataset: str or int
            Dataset id or short name

        Returns
        -------
        version_id: int
            Version ID
        """
        versions = self.versions(dataset)[['short_name', 'pretty_name']]
        return self._find(versions, version)

    def datasets(self, exclude_no_files: bool = True) -> pd.DataFrame:
        """
        Get a list of available datasets.
        When logged in, this includes the user's own datasets and
        datasets shared with the user, otherwise only public datasets.

        Parameters
        ----------
        exclude_no_files: bool, optional (default: True)
            Skip user datasets for which no data file was uploaded yet.
        """
        logged_in = "Authorization" in self.session.client.headers
        params = {
            "userData": "true" if logged_in else "false",
            "excludeNoFiles": "true" if exclude_no_files else "false",
        }
        r = self.session.get(self.url("dataset"), params=params)
        df = r.pandas
        return df

    def versions(self, ds) -> pd.DataFrame:
        """
        Get the version information for a dataset.

        Parameters
        ----------
        ds: int or str
            The dataset index or short name to get versions for

        Returns
        -------
        df: pd.DataFrame
            Version information for the chosen dataset
        """
        ds_id = self.dataset_id(ds) if isinstance(ds, str) else ds

        datasets = self.datasets()
        version_ids = datasets.loc[ds_id, 'versions']

        dfs = []
        for vid in version_ids:
            r = self.session.get(self.url("dataset-version", vid))
            row = r.pandas.T.to_frame().T
            dfs.append(row)

        return pd.concat(dfs, axis=0).sort_index()

    def dataset_info(self, dataset: Union[str, int]) -> pd.Series:
        """
        Get dataset metadata

        Parameters
        ----------
        dataset: str or int
            Dataset name or ID

        Returns
        -------
        ser: pd.Series
        """
        if isinstance(dataset, str):
            ds_id = self.dataset_id(dataset)
        else:
            ds_id = dataset
        ser = self.datasets().loc[ds_id]
        ser['id'] = ds_id
        return ser

    def version_info(self,
                     version: Union[str, int],
                     dataset: Optional[Union[str, int]] = None) -> pd.Series:
        """
        Get version metadata

        Parameters
        ----------
        version: str or int
            Version name or ID.
        dataset: str or int
            Dataset name or ID that the version belongs to.
            Only required when version is a string

        Returns
        -------
        ser: pd.Series
        """
        if isinstance(version, str):
            vers_id = self.version_id(version, dataset)
        else:
            vers_id = version
        re = self.session.get(self.url("dataset-version", vers_id))
        ser = re.pandas
        ser['id'] = vers_id
        return ser

    def variable_info(self,
                      version: Union[str, int],
                      dataset: Optional[Union[str, int]] = None) -> pd.DataFrame:
        """
        Get the variables of a dataset version.

        Parameters
        ----------
        version: str or int
            Version name or ID.
        dataset: str or int, optional
            Dataset name or ID that the version belongs to.
            Only required when version is a string.

        Returns
        -------
        df: pd.DataFrame
            One row per variable, indexed by the variable ID. Columns are
            e.g. 'short_name', 'pretty_name', 'unit', 'min_value',
            'max_value', 'depth_from', 'depth_to'.
        """
        if isinstance(version, str):
            vers_id = self.version_id(version, dataset)
        else:
            vers_id = version

        r = self.session.get(self.url("dataset-variable-by-version", vers_id))
        df = pd.DataFrame(r.data)
        if df.empty:
            return pd.DataFrame(index=pd.Index([], name='id'))

        return df.set_index('id')

    def filter_info(self, filter_id):
        """
        Get information about a data filter.

        Parameters
        ----------
        filter_id: int
            The ID of the data filter to get information for

        Returns
        -------
        ds: pd.Series
            Information about the data filter
        """
        re = self.session.get(self.url("data-filter"))
        ds = re.pandas
        ds = ds.loc[filter_id, :]
        ds['id'] = filter_id
        return ds

    def get_period(self, vers_id: int) -> (str, str):
        """
        Get start and end date of selected dataset directly from the service
        """
        ds = self.version_info(vers_id)
        return ds["time_range_start"], ds["time_range_end"]

    def check_errors(self, validation_id):
        """Check if the passed validation run has ended with an error"""
        # TODO: Should be implemented in API
        raise NotImplementedError()

    def _remote_val_status(self, validation_id):
        url = self.url(f"validation-runs-status/{validation_id}")
        response = self.session.get(url, headers=self.session.headers).data[0]
        return response

    def _remote_timing(self, validation_id):
        url = self.url(f"validation-runs-timing/{validation_id}")
        response = self.session.get(url, headers=self.session.headers).data[0]
        return response

    def validation_exists(self, validation_id: str) -> bool:
        """
        Check if a validation run exists online (running or finished, not
        deleted).
        """
        try:
            _ = self._remote_val_status(validation_id)
        except requests.exceptions.HTTPError:
            return False
        return True

    def validation_time(self, validation_id: str) -> \
            (Union[datetime, None], Union[datetime, None]):
        """
        Get start and end time when a validation run was processing.
        This works for finished OR running validations.

        Returns
        -------
        start_time: datetime or None
            None means that the validation was not started
        """
        if not self.validation_exists(validation_id):
            raise ValidationRunNotFoundError(validation_id)
        else:
            response = self._remote_timing(validation_id)
            start_time = pd.to_datetime(response["start_time"]).to_pydatetime()
            end_time = response["end_time"]
            if end_time is not None:
                end_time = pd.to_datetime(end_time).to_pydatetime()

            return start_time, end_time

    def validation_duration(self, validation_id: str) -> (int, str):
        """
        Get the duration of a validation run in seconds and formatted string.
        This works for finished OR running validations
        """
        if not self.validation_exists(validation_id):
            raise ValidationRunNotFoundError(validation_id)
        else:
            url = self.url(f"validation-runs-timing/{validation_id}")
            response = self.session.get(
                url, headers=self.session.headers).data[0]

            duration_seconds = response["duration_seconds"]
            duration_format = response["duration_format"]

            return duration_seconds, duration_format

    def validation_status(self, validation_id):
        """
        Check if the passed validation run is still running, completed or
        is not found.

        Parameters
        ----------
        validation_id: str
            Hash of the remote validation run to check.

        Returns
        -------
        status: str
           Status of the validation run. Can be one of:
            - 'NOT FOUND': The validation id was not found
            - 'SCHEDULED': The validation is queued
            - 'RUNNING': The validation is still running
            - 'DONE': The validation is completed
            - 'CANCELLED': The validation was cancelled
            - 'ERROR': The validation failed with an error
        progress: int
            Progress of the validation run in percent (0-100).
        """
        exists = self.validation_exists(validation_id)

        if not exists:
            return "NOT FOUND", 0
        else:
            response = self._remote_val_status(validation_id)
            status = response['status']
            progress = response['progress']
            return status, progress

    def my_validation_runs(self) -> pd.DataFrame:
        """
        List all validation runs of the logged-in user.

        Returns
        -------
        runs: pd.DataFrame
            One row per validation run, indexed by run id, with the
            columns 'name', 'datasets' (list of dataset names) and
            'progress' (in percent, 0-100).
        """
        url = self.url("my-validation-runs-with-token")
        response = self.session.get(url, headers=self.session.headers)
        runs = response.data[0]["validation_runs"]
        return pd.DataFrame(
            runs, columns=["id", "name", "datasets", "progress"]) \
            .set_index("id")

    def run_validation(self, config):
        """
        Trigger validation run based on the passed config.

        Parameters
        ----------
        config: ValidationConfiguration
            Validation configuration to send to the service

        Returns
        -------
        response: pd.Series
            Response from validation run
        """
        re = self.session.post(self.url("start-validation"), data=config.data)

        return re.pandas

    def download_configuration(self, run_id, out_dir=None):
        """
        Download validation configuration used for a specific run.

        Parameters
        ----------
        run_id: str
            UID of remote run to download configuration for
        out_dir: str, optional
            To save the config as a .json file, pass the storage path

        Returns
        -------
        config: ValidationConfiguration
            Downloaded Configuration object
        """
        url = self.url(f"validation-configuration/{run_id}")
        response = self.session.get(url)
        config = ValidationConfiguration(response.data)
        if out_dir is not None:
            config.dump(os.path.join(out_dir, f"{run_id}.json"))
        return config

    def delete(self, run_id, dry_run=False):
        """
        Completely delete an online validation run. This means that the results
        cannot be accessed anymore afterwards.

        Parameters
        ----------
        run_id: str
            UID of remote run to download results for
        dry_run: bool, optional
            Don't perform the actual deletion. Return dummy response.

        Returns
        -------
        response: Response
            Response from server. Dummy OK response for dry_run=True.
        """
        url = self.url(f"delete-validation/{run_id}/")
        response = self.session.delete(url, serialize=False, dry_run=dry_run)
        return response

    def _download_file(self, url, params, file_out):
        """ Stream a file to disk and release the connection afterwards. """
        re = self.session.get(url, serialize=False, params=params,
                              stream=True)
        with re.response as response, open(file_out, "wb") as file:
            for chunk in response.iter_content(chunk_size=8192):
                file.write(chunk)

    def download_results(self, run_id, out_dir, force_download=False):
        """
        Download all results for a run

        Parameters
        ----------
        run_id: str
            UID of remote run to download results for
        out_dir: str or Path
            Where the results are stored, will be created if it doesn't exist
            yet.
        force_download: bool, optional
            Always download, replace any existing local files.
            If False, only downloads results that don't exist locally.
        """
        out_dir = Path(out_dir)

        params = {
            "validationId": run_id,
            "fileType": "graphics",
        }

        os.makedirs(out_dir, exist_ok=True)

        graphx_dir = os.path.join(out_dir, "qa4sm_graphics")
        if force_download or (not os.path.exists(graphx_dir)):
            file_out = os.path.join(out_dir, "graphics.zip")
            self._download_file(self.url("download-result"), params, file_out)

            with zipfile.ZipFile(file_out, 'r') as zip_ref:
                zip_ref.extractall(graphx_dir)
            # Remove .zip after extraction
            os.remove(file_out)

        params["fileType"] = "netCDF"
        file_out = os.path.join(out_dir, f"{run_id}.nc")
        if force_download or (not os.path.exists(file_out)):
            self._download_file(self.url("download-result"), params, file_out)

        _ = params.pop("fileType")
        file_out = os.path.join(out_dir, f"summary_stats.csv")
        if force_download or (not os.path.exists(file_out)):
            self._download_file(
                self.url("download-statistics-csv"), params, file_out)

    def data_overview(self, own_only: bool = False,
                      dataset: Optional[Union[str, int]] = None
                      ) -> pd.DataFrame:
        """
        Overview of the datasets, versions and variables available to the
        user (public datasets, and when logged in also the user's own and
        shared datasets).

        Parameters
        ----------
        own_only: bool, optional (default: False)
            Only list the datasets that the logged-in user uploaded.
        dataset: str or int, optional
            Only list this dataset (name or ID).

        Returns
        -------
        df: pd.DataFrame
            One row per dataset, version and variable, with the columns
            'dataset_id', 'dataset', 'version_id', 'version', 'variable_id',
            'variable', 'own' (True for data uploaded by the user).
        """
        columns = ["dataset_id", "dataset", "version_id", "version",
                   "variable_id", "variable", "own"]
        datasets = self.datasets()

        logged_in = "Authorization" in self.session.client.headers
        own_ids = set(
            self.user_data.files(names=False)["dataset_id"].astype(int)) \
            if logged_in else set()

        if dataset is not None:
            ds_id = self.dataset_id(dataset) if isinstance(dataset, str) \
                else int(dataset)
            datasets = datasets.loc[[ds_id]]
        if own_only:
            datasets = datasets[datasets.index.isin(own_ids)]

        # all version names in one request, fetch others one by one
        version_names = {v["id"]: v["short_name"] for v in self.session.get(
            self.url("dataset-version")).data}

        rows = []
        for ds_id, ds in datasets.sort_index().iterrows():
            for vers_id in sorted(ds["versions"]):
                if vers_id not in version_names:
                    version_names[vers_id] = self.session.get(
                        self.url("dataset-version", vers_id)).data[0][
                        "short_name"]
                variables = self.session.get(
                    self.url("dataset-variable-by-version", vers_id)).data
                for var in variables or [{"id": None, "short_name": None}]:
                    rows.append([ds_id, ds["short_name"], vers_id,
                                 version_names[vers_id], var["id"],
                                 var["short_name"], ds_id in own_ids])

        return pd.DataFrame(rows, columns=columns)

    def run_config_validation(self, config_path, override=None):
        """
        Trigger validation run based on the passed config.

        Parameters
        ----------
        config_path: str
            Path to the config json to post.
        override: dict, optional (default: None)
            keys and values to override settings in the configuration.

        Returns
        -------
        response: dict
            Response from validation run (or config if dry_run is True)
        """
        config = ValidationConfiguration.from_file(config_path)

        if override is not None:
            for k, v in override.items():
                if k not in config.data:
                    raise KeyError(f"{k} does not exist in config.")
                else:
                    config.data[k] = v

        response = self.run_validation(config)

        return response


class UserData:
    """
    Upload and manage the logged-in user's own datasets ("user data") on
    QA4SM: upload files, list them, choose the variable to validate, and
    delete them again. Use it via :attr:`Connection.user_data`, e.g.

    >>> qa4sm = Connection()
    >>> qa4sm.user_data.upload("my_data.zip", "MY DATA", "v1", variable="sm")
    >>> qa4sm.user_data.files()
    >>> qa4sm.user_data.delete("v1", "MY DATA")
    """

    # columns of files(): IDs and names first, then the other columns
    # returned by the API for each uploaded file ('dataset', 'version' and
    # 'variable' are IDs in the API, they are renamed to '..._id')
    _FILE_COLUMNS = [
        "id", "dataset_id", "dataset", "version_id", "version",
        "variable_id", "variable", "file", "original_file_size",
        "file_name", "owner", "all_variables", "upload_date", "status",
        "error_message", "log_info", "metadata_submitted", "pk",
        "get_raw_file_path", "user_groups", "file_size",
        "owner_validation_list", "is_used_in_validation",
        "number_of_other_users_validations",
    ]

    def __init__(self, connection: "Connection"):
        self.connection = connection

    def __repr__(self):
        return f"{type(self).__qualname__}({self.connection})"

    @property
    def session(self) -> Session:
        return self.connection.session

    def url(self, *args) -> str:
        return self.connection.url(*args)

    def files(self, names: bool = True) -> pd.DataFrame:
        """
        List the data files that the logged-in user has uploaded.

        Parameters
        ----------
        names: bool, optional (default: True)
            Look up the names of the datasets, versions and variables. This
            needs a few extra requests. If False, the name columns are empty.

        Returns
        -------
        df: pd.DataFrame
            One row per uploaded file, indexed by the file UUID. Columns are
            'dataset_id', 'dataset', 'version_id', 'version', 'variable_id',
            'variable' (IDs and names; the variable is the one used in
            validations), and e.g. 'file_name', 'upload_date', 'status',
            'file_size', 'is_used_in_validation'.
        """
        r = self.session.get(self.url("get-list-of-user-data-files"),
                             headers=self.session.headers)
        df = pd.DataFrame(r.data).rename(columns={
            "dataset": "dataset_id", "version": "version_id",
            "variable": "variable_id"})
        # an empty list still gets all columns, so that selecting columns
        # works the same whether the user has uploads or not
        columns = list(dict.fromkeys(self._FILE_COLUMNS + list(df.columns)))
        df = df.reindex(columns=columns).set_index("id")

        if names and not df.empty:
            df["dataset"] = df["dataset_id"].map(self._dataset_names())
            df["version"] = df["version_id"].map(
                self._names_by_id("dataset-version", df["version_id"]))
            df["variable"] = df["variable_id"].map(
                self._names_by_id("dataset-variable", df["variable_id"]))
        return df

    def _dataset_names(self) -> dict:
        """ Short names of all datasets the user can access, by ID. """
        return self.connection.datasets(exclude_no_files=False)[
            "short_name"].to_dict()

    def _names_by_id(self, endpoint: str, ids) -> dict:
        """
        Short names of the entries with the passed IDs, by ID. Entries that
        don't exist (anymore), e.g. because they were deleted in the
        meantime, are skipped.
        """
        names = {}
        for id_ in pd.Series(ids).dropna().unique():
            try:
                r = self.session.get(self.url(endpoint, int(id_)))
            except requests.exceptions.HTTPError as e:
                if e.response is not None and e.response.status_code == 404:
                    continue
                raise
            names[id_] = r.data[0]["short_name"]
        return names

    def file(self, file_uuid: str) -> pd.Series:
        """
        Get the information on one data file that the logged-in user
        has uploaded.

        Parameters
        ----------
        file_uuid: str
            UUID of the uploaded file (index of :func:`files`).

        Returns
        -------
        ser: pd.Series
            File information, e.g. 'status', 'dataset', 'version',
            'variable', 'all_variables'.
        """
        r = self.session.get(self.url("get-user-file-by-id", file_uuid) + "/",
                             headers=self.session.headers)
        return pd.Series(r.data[0])

    def file_uuid(self, version: Union[str, int],
                  dataset: Optional[Union[str, int]] = None) -> str:
        """
        Get the UUID of the data file that the logged-in user uploaded for a
        dataset version.

        Parameters
        ----------
        version: str or int
            Version name or ID. The ID is unique, names can be ambiguous:
            an error is raised if the name matches more than one version.
        dataset: str or int, optional
            Dataset name or ID that the version belongs to.
            Only required when version is a string.

        Returns
        -------
        file_uuid: str

        Raises
        ------
        ValueError
            If the version can't be identified uniquely, or if the user
            does not own a data file for it.
        """
        if isinstance(version, str):
            if dataset is None:
                raise ValueError("A dataset (name or ID) is required "
                                 "when the version is passed by name.")
            vers_id = self.connection.version_id(version, dataset)
        else:
            vers_id = int(version)

        files = self.files(names=False)
        uuids = files.index[files["version_id"] == vers_id].tolist()
        if len(uuids) == 0:
            raise ValueError(
                f"No uploaded data file owned by user {self.session.user} "
                f"found for version {vers_id}.")
        elif len(uuids) > 1:
            raise ValueError(
                f"Multiple data files found for version {vers_id}: {uuids}")
        return uuids[0]

    def _wait_for_preprocessing(self, file_uuid: str,
                                timeout: Optional[float] = None,
                                interval: float = 5) -> pd.Series:
        """
        After an upload, QA4SM preprocesses the file in the background
        (reads the variables, picks a soil moisture variable). Wait until
        that is done.

        Returns
        -------
        ser: pd.Series
            File information after preprocessing.
        """
        start = time.time()
        while True:
            info = self.file(file_uuid)
            if info["status"] == "success":
                return info
            if info["status"] == "failed":
                raise ValueError(
                    f"Preprocessing of uploaded file {file_uuid} failed: "
                    f"{info['error_message']}")
            if timeout is not None and time.time() - start > timeout:
                raise TimeoutError(
                    f"Preprocessing of uploaded file {file_uuid} not "
                    f"finished after {timeout} seconds "
                    f"(status: {info['status']}).")
            time.sleep(interval)

    def _select_variable(self, file_uuid: str, variable: str,
                         timeout: Optional[float] = None) -> pd.Series:
        """ Select the variable of an uploaded file, by file UUID. """
        info = self._wait_for_preprocessing(file_uuid, timeout=timeout)
        available = [v["name"] for v in (info["all_variables"] or [])]
        if variable not in available:
            raise ValueError(
                f"Variable '{variable}' not found in uploaded file "
                f"{file_uuid}. Available variables: {available}")

        self.session.put(
            self.url("update-metadata", file_uuid) + "/",
            data={"field_name": "variable_name", "field_value": variable},
            serialize=False)
        return info

    def select_variable(self, variable: str, version: Union[str, int],
                        dataset: Optional[Union[str, int]] = None,
                        timeout: Optional[float] = None) -> pd.Series:
        """
        Choose the soil moisture variable of an uploaded dataset version that
        is used in validations, like in the QA4SM GUI. Waits until QA4SM has
        preprocessed the file.

        Parameters
        ----------
        variable: str
            Name of the variable in the file, e.g. "sm".
        version: str or int
            Version name or ID.
        dataset: str or int, optional
            Dataset name or ID that the version belongs to.
            Only required when version is a string.
        timeout: float, optional (default: None)
            Max. seconds to wait for QA4SM to preprocess the file.
            None waits as long as it takes (large files can take hours).

        Returns
        -------
        ser: pd.Series
            File information after preprocessing.

        Raises
        ------
        ValueError
            If the variable is not in the file, or preprocessing failed.
        TimeoutError
            If preprocessing takes longer than timeout.
        """
        file_uuid = self.file_uuid(version, dataset)
        return self._select_variable(file_uuid, variable, timeout=timeout)

    def delete(self,
               version: Union[str, int],
               dataset: Optional[Union[str, int]] = None,
               keep_dataset: bool = False,
               dry_run: bool = False) -> Response:
        """
        Delete a dataset (version) that was previously uploaded with
        :func:`upload`. Only data owned by the logged-in user can be deleted.

        Parameters
        ----------
        version: str or int
            Version name or ID. The ID is unique, names can be ambiguous:
            an error is raised if the name matches more than one version.
        dataset: str or int, optional
            Dataset name or ID that the version belongs to.
            Only required when version is a string.
        keep_dataset: bool, optional (default: False)
            Only delete the uploaded data file, but keep the dataset and
            version entries. By default, the entire dataset is deleted.
        dry_run: bool, optional
            Don't perform the actual deletion. Return dummy response.

        Returns
        -------
        response: Response
            Response from server. Dummy OK response for dry_run=True.

        Raises
        ------
        ValueError
            If the version can't be identified uniquely, or if the user
            does not own a data file for it.
        """
        file_uuid = self.file_uuid(version, dataset)
        endpoint = "delete-only-datafile" if keep_dataset \
            else "delete-entire-dataset"
        url = self.url(endpoint, file_uuid) + "/"
        return self.session.delete(url, serialize=False, dry_run=dry_run)

    def upload(self, file_path, dataset_name: str, version_name: str,
               variable: Optional[str] = None,
               timeout: Optional[float] = None) -> Response:
        """
        Upload a data file to QA4SM.

        Both names (dataset and version) can have up to 30 characters, see
        :func:`globals.check_upload_name` for the full rules.

        Parameters
        ----------
        file_path: str or Path
            Local file to upload. Either a .zip file containing CSV (.csv)
            files, or a NetCDF (.nc/.nc4) file.
        dataset_name: str
            Name of the dataset, e.g. "MY_DATASET". Up to 30 characters:
            letters, digits, blank spaces and @ _ + - only.
            Must not contain "_and_", "_between_", "_with_" or "_for_".
        version_name: str
            Name of the version, e.g. "v1.0". Up to 30 characters:
            letters, digits and @ _ + - . only.
        variable: str, optional (default: None)
            Name of the soil moisture variable in the file to use, e.g.
            "sm". If None, QA4SM picks one itself. Otherwise this waits
            until QA4SM has preprocessed the file, then selects the variable.
        timeout: float, optional (default: None)
            Only used when a variable is passed: max. seconds to wait for
            QA4SM to preprocess the file after the upload. None waits as
            long as it takes (large files can take hours). The upload itself
            has no time limit.

        Returns
        -------
        Response
            Response from the API.

        Raises
        ------
        FileNotFoundError
            If the file does not exist.
        ValueError
            If the dataset name or version name is not valid, or if the
            variable is not in the file (the file is uploaded anyway).
        TimeoutError
            If a variable was passed and preprocessing takes too long.
        """
        file_path = Path(file_path)
        if not file_path.is_file():
            raise FileNotFoundError(f"No such file: {file_path}")

        metadata = {
            "dataset_name": check_upload_name(dataset_name, "dataset"),
            "version_name": check_upload_name(version_name, "version"),
        }

        # keep the Authorization header, but drop the JSON content type
        # so that requests can set the multipart boundary itself
        headers = {k: v for k, v in self.session.headers.items()
                   if k.lower() != "content-type"}

        url = f"{self.session.api_url}upload-user-data-with-token/{file_path.name}"

        # send the request
        with open(file_path, "rb") as f:
            response = self.session._request(
                        "POST", url, serialize=False, headers=headers,
                        files={"file": (file_path.name, f)},
                        data={"metadata": json.dumps(metadata)},
                        # no read timeout: the server only answers after
                        # checking the file, which takes long for large files
                        timeout=(self.session._timeout[0], None))

        if variable is not None:
            file_uuid = response.response.json()["id"]
            self._select_variable(file_uuid, variable, timeout=timeout)

        return response


if __name__ == '__main__':
    # Upload the test data to test.qa4sm.eu, then delete it again.
    # Requires a token for test.qa4sm.eu (e.g. in ~/.qa4smapirc).
    test_file = "/tmp/europe_cci_gapfilled_2018.nc"
    con = Connection("test.qa4sm.eu")

    con.user_data.upload(test_file, "apitest", "v1", variable="also_sm")
    vers_id = con.version_id("v1", "apitest")
    print(con.user_data.files()[["dataset", "version", "variable",
                                 "upload_date"]])
    print(con.variable_info(vers_id)[["short_name", "pretty_name"]])

    con.user_data.delete(vers_id)
    print(con.user_data.files()[["dataset", "version", "variable",
                                 "upload_date"]])
