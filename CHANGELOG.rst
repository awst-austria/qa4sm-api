=========
Changelog
=========

Unreleased
==========
- Listing datasets now also lists user datasets if a login Connection with a token is used
- User data can now be uploaded via "Connection.user_data.upload()" or via the command line command "qa4sm data upload"
- New class "UserData" ("Connection.user_data") bundles all functions for the user's own datasets.
- Uploaded files can be listed with "user_data.files()".
- The variable to validate can be chosen on upload ("variable=...") or later with "user_data.select_variable()".
- Uploaded datasets can be deleted with "user_data.delete()".
- Uploads of large files no longer time out after 60 seconds.
- "qa4sm data upload" has a new option "--variable" to choose the variable to validate.
- "qa4sm data upload" now shows the server's error message instead of a traceback.
- New command "qa4sm data delete" deletes an uploaded dataset.
- New command "qa4sm list data" lists the available datasets, versions and variables with their IDs.
- New function "Connection.data_overview()" returns the available datasets, versions and variables as a table.
- "qa4sm list runs" is now more compact, "--details" shows full names and datasets.
- The test data "test_data_csv.zip" now contains a second variable "also_soil_moisture".

Version 0.3.0
=============
- Reuse HTTP connections and retry transient errors (connection errors,
  429, 5xx) with exponential backoff instead of 10 quick retries. Client
  errors (4xx) are no longer retried and POST requests are not re-sent once
  they reached the server.
- Close streamed download connections after use.
- CI: log in once per test class and limit parallel test jobs to avoid
  connection timeouts against the test server.
- Code styling with yapf; meta-package updated
- Added a CLI to list validation runs (`PR #5 <https://github.com/awst-austria/qa4sm-api/pull/5>`_)
- A bug was fixed that led to an error when using the "qa4sm validate" CLI command.

Version 0.2.0
=============
- Delete validation run via API
- Add pytest warning filters for expected authentication warnings
- Improve CLI documentation and fix docstrings
- Remove unnecessary tornado dependency (replaced with requests.exceptions.HTTPError)

Version 0.1.0
=============
- First version of Client API package
- Allows triggering validation runs and downloading results
- Used for the automated validation reports application
