# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright (c) 2026 TU Wien & AWST
# SPDX-FileCopyrightText: For a full list of authors, see the AUTHORS file.

from pathlib import Path
import os
import warnings
import configparser
import requests
from typing import Optional
import re

if "QA4SM_DOTRC" in os.environ:
    QA4SM_DOTRC_PATH = Path(os.environ["QA4SM_DOTRC"])
else:
    QA4SM_DOTRC_PATH = Path.home() / ".qa4smapirc"

DEFAULT_INSTANCE = "qa4sm.eu"
KNOWN_INSTANCES = [
    "qa4sm.eu", "test.qa4sm.eu", "test2.qa4sm.eu", "0.0.0.0:8000"
]

# Rules for dataset / version names of user data uploads
UPLOAD_NAME_MAX_LEN = 30
_UPLOAD_NAME_PATTERNS = {
    # letters, digits, @ _ + - and blank spaces
    "dataset": re.compile(r"[A-Za-z0-9@_+ -]+"),
    # letters, digits, @ _ + - and dots (e.g. "v1.0")
    "version": re.compile(r"[A-Za-z0-9@_+.-]+"),
}
_UPLOAD_NAME_ALLOWED = {
    "dataset": "letters, digits, blank spaces and @ _ + -",
    "version": "letters, digits and @ _ + - .",
}
# QA4SM uses these to separate dataset names in validation results, so they
# must not be part of a dataset name.
UPLOAD_DATASET_NAME_RESERVED = ("_and_", "_between_", "_with_", "_for_")


def check_upload_name(name: str, kind: str = "dataset",
                      label: Optional[str] = None) -> str:
    """
    Check that a dataset or version name is valid for a user data upload.

    Dataset names must
        - have 1 to 30 characters,
        - only contain letters (A-Z, a-z), digits (0-9), blank spaces
          and @ _ + -
        - not contain "_and_", "_between_", "_with_" or "_for_"
          (used by QA4SM to separate dataset names in validation results).

    Version names must
        - have 1 to 30 characters,
        - only contain letters (A-Z, a-z), digits (0-9) and @ _ + - .

    Parameters
    ----------
    name: str
        Name to check.
    kind: str, optional (default: "dataset")
        Either "dataset" or "version".
    label: str, optional
        How to call the name in error messages. Default: "<kind> name".

    Returns
    -------
    name: str
        The unchanged name, if it is valid.

    Raises
    ------
    ValueError
        If the name is not valid.
    """
    if kind not in _UPLOAD_NAME_PATTERNS:
        raise ValueError(f"kind must be 'dataset' or 'version', not '{kind}'.")
    label = label or f"{kind} name"

    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"The {label} must be a non-empty string.")
    if len(name) > UPLOAD_NAME_MAX_LEN:
        raise ValueError(
            f"The {label} '{name}' is too long ({len(name)} characters, "
            f"max. {UPLOAD_NAME_MAX_LEN}).")
    if not _UPLOAD_NAME_PATTERNS[kind].fullmatch(name):
        raise ValueError(
            f"The {label} '{name}' contains invalid characters. Only "
            f"{_UPLOAD_NAME_ALLOWED[kind]} are allowed.")
    if kind == "dataset":
        for part in UPLOAD_DATASET_NAME_RESERVED:
            if part in name:
                raise ValueError(
                    f"The {label} '{name}' must not contain '{part}'.")
    return name



class Qa4smEnvironmentError(KeyError):
    pass


class ValidationRunNotFoundError(ValueError):

    def __init__(self, id):
        self.message = (f"Validation run {id} not found on current "
                        f"QA4SM instance.")
        super().__init__(self.message)


class ValidationRunError(Exception):

    def __init__(self, message="Validation run failed"):
        self.message = message
        super().__init__(self.message)


class ValidationInstanceError(KeyError):

    def __init__(self, message="Unknown validation instance"):
        self.message = message
        super().__init__(self.message)


class AuthenticationError(ValueError):

    def __init__(self,
                 message="No API token is available for this user. "
                 "Please generate one."):
        self.message = message
        super().__init__(self.message)


def _write_dotrc(config: dict, path=QA4SM_DOTRC_PATH):
    """
    Write credentials to a .qa4smapirc file.

    Parameters
    ----------
    config : dict
        Credentials keyed by hostname, e.g.:
        {
            "qa4sm.eu":      {"token": "...", "username": "..."},
            "test.qa4sm.eu": {"token": "..."},
        }
    path : str or Path, optional
        Path to the .qa4smapirc file
    """

    with open(path, 'w') as f:
        for host, fields in config.items():
            f.write(f'[{host}]\n')
            for key, value in fields.items():
                f.write(f'{key}: {value}\n')
            f.write('\n')


def _load_dotrc(path=QA4SM_DOTRC_PATH):
    """
    Read credentials from a .qa4smapirc file.

    Parameters
    ----------
    path : str or Path, optional
        Path to the .qa4smapirc file

    Returns
    -------
    config : dict
        Credentials keyed by hostname, e.g.:
        {
            "qa4sm.eu":      {"token": "..."},
            "test.qa4sm.eu": {"token": "..."},
        }
        Sections named 'default' or 'qa4sm' both map to 'qa4sm.eu'.
        All other section names (e.g. 'test', 'test2') map to '<name>.qa4sm.eu'.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f'QA4SM credentials file not found at {path}. '
                                f'Please check https://qa4sm.eu/ui/public-api')

    PRODUCTION_SECTIONS = {"default", "qa4sm", "qa4sm.eu"}

    def section_to_host(section: str) -> str:
        return "qa4sm.eu" if section.lower() in PRODUCTION_SECTIONS \
            else section

    parser = configparser.ConfigParser()
    parser.read(path)

    config = {}

    # Handle DEFAULT first — named sections will override it if they resolve
    # to the same host (e.g. [qa4sm] overrides [DEFAULT] for 'qa4sm.eu')
    if parser.defaults():
        config[section_to_host("default")] = dict(parser.defaults())

    for section in parser.sections():
        config[section_to_host(section)] = dict(parser[section])

    return config


def _connect_with_credentials(instance: str,
                              username: str,
                              password: str,
                              quiet: bool = True) -> dict:
    """
    Open a Session to the given instance, authenticate with username/password,
    and return the auth token.
    """
    # Import here so the CLI works even if the rest of the package isn't
    # fully installed — errors surface only when login is actually attempted.
    from qa4sm_api.client_api import Session

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        session = Session(instance=instance, token="none", quiet_login=quiet)
        _ = session.login_with_credentials(
            username=username, password=password)
        access = session.access.access
    return access


def make_dummy_ok_response(json_data: dict = None,
                           text: str = "",
                           status_code: int = 200) -> requests.Response:
    response = requests.models.Response()
    response.status_code = status_code
    response.headers["Content-Type"] = "application/json"
    response._content = (text or "").encode("utf-8")
    return response
