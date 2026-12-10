[![GitHub Actions](https://github.com/awst-austria/qa4sm-api/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/awst-austria/qa4sm-api/actions)
[![Coveralls](https://coveralls.io/repos/github/awst-austria/qa4sm-api/badge.svg?branch=main)](https://coveralls.io/github/awst-austria/qa4sm-api?branch=main)
[![PyPI](https://img.shields.io/pypi/v/qa4sm-api)](https://pypi.org/project/qa4sm-api/)
[![Documentation](https://img.shields.io/badge/Docs-Documentation-blue?logo=sphinx)](https://awst-austria.github.io/qa4sm-api/readme.html)

# qa4sm-api

<img src="https://qa4sm.eu/static/images/logo/qa4sm_logo_long.webp" alt="QA4SM logo" height="50">

Python client library for interacting with the **QA4SM** (Quality Assurance for Soil Moisture) validation service.
QA4SM is an online platform for validating (satellite) soil moisture datasets.

## Features

- **API Client**: Python API for QA4SM.eu web service
- **Command Line Interface**: Convenient CLI for common operations
- **Result Download**: Download NetCDF, graphics, and summary statistics
- **Search datasets in the service**, **download validation configurations**, ...
- **Programmatically trigger validation runs**
- **Programmatically upload your data for validation**

## Installation

Install from PyPI:

```bash
pip install qa4sm-api
```

Or from source:

```bash
git clone https://github.com/awst-austria/qa4sm-api.git
cd qa4sm-api
pip install -e .
```

**Verify installation**

Run the following commands in your console to verify that the package
was installed.

```bash
# Test installation
qa4sm --version

# Check available commands
qa4sm --help
```

### Authentication

In order to use the full API, you need to authenticate with QA4SM
via your user token.

1) Go to https://qa4sm.eu/ui/user-profile and request an API token
2) Choose one of the following 2 options to add the token to the
   local file ~/.qa4smapirc to use the API

**Option 1: Manual setup**

Create `~/.qa4smapirc` (Linux/MacOs) or `%USERPROFILE%\.qa4smapirc` (Windows)
with your credentials:

```ini
[qa4sm.eu]
token: your_api_token_here
username: your_username
```

**Option 2: Automated setup**

```bash
qa4sm api setup
```

This prompts for your username and password and stores your API token in `~/.qa4smapirc`.

### Documentation

Full documentation is available at https://awst-austria.github.io/qa4sm-api/

## Quick Start

Here are some example commands on using the API in a python application.
See the full documentation at https://awst-austria.github.io/qa4sm-api/
for more examples.

Here, we

1) Upload data to the service
2) List available datasets (verify uploaded data available)
3) Download template configuration from another validation run (to override)
4) Start a new validation run, using the newly uploaded dataset
5) Download the new validation results
6) Delete the validation run and the uploaded dataset again

```python
>>> from qa4sm_api.client_api import Connection, ValidationConfiguration
>>> qa4sm = Connection()

# Upload our data sample, choose the variable to validate
>>> response = qa4sm.user_data.upload("tests/test_data_csv.zip",
                                     dataset_name='Test Data',
                                     version_name='v1.0',
                                     variable='soil_moisture')

# Get the dataset, version and variable ID of the uploaded data
>>> qa4sm.dataset_id("Test Data")
1438

>>> qa4sm.versions("Test Data")[["short_name"]]
     short_name
1738       v1.0

>>> qa4sm.variable_info("v1.0", "Test Data")[["short_name"]]
         short_name
id                 
1738  soil_moisture

# Download a template configuration (from a previous run)
>>> config = qa4sm.download_configuration("9aeb663b-e24e-4541-8331-6ec3e0318d1f")
>>> print(config.data)
{'name_tag': 'Test Case  QA4SM_VA_metrics - Test scaling_no_scaling_DEFAULT', 'interval_from': '1978-11-01', 'interval_to': '2024-12-31', 'temporal_matching': 12, 'anomalies_method': 'none', 'anomalies_from': None, 'anomalies_to': None, 'min_lat': 34.0, 'min_lon': -11.2, 'max_lat': 71.6, 'max_lon': 48.3, 'scaling_method': 'none', 'metrics': [{'id': 'tcol', 'value': False}, {'id': 'bootstrap_tcol_cis', 'value': False}, {'id': 'stability_metrics', 'value': False}], 'intra_annual_metrics': {'intra_annual_metrics': False, 'intra_annual_type': '', 'intra_annual_overlap': None}, 'dataset_configs': [{'dataset_id': 1, 'version_id': 70, 'variable_id': 1, 'is_spatial_reference': False, 'is_temporal_reference': True, 'is_scaling_reference': False, 'basic_filters': [1], 'parametrised_filters': []}, {'dataset_id': 4, 'version_id': 69, 'variable_id': 4, 'is_spatial_reference': True, 'is_temporal_reference': False, 'is_scaling_reference': False, 'basic_filters': [1, 2], 'parametrised_filters': [{'id': 18, 'parameters': 'AMMA-CATCH,DAHRA,TAHMO,SD_DEM,CHINA,CTP_SMTMN,HiWATER_EHWSN,HSC_SEOLMACHEON,IIT_KANPUR,KHOREZM,MAQU,MONGOLIA,MySMNet,RUSWET-AGRO,RUSWET-GRASS,RUSWET-VALDAI,SKKU,SW-WHU,KIHS_CMC,KIHS_SMC,VDS,NAQU,NGARI,SMN-SDR,SONTE-China,WIT-Network,AACES,OZNET,SASMAS,BIEBRZA_S-1,CALABRIA,CAMPANIA,FMI,FR_Aqui,GROW,GTK,HOBE,HYDROL-NET_PERUGIA,IMA_CAN1,METEROBS,MOL-RAO,ORACLE,REMEDHUS,RSMN,SMOSMANIA,SWEX_POLAND,TERENO,UDC_SMOS,UMBRIA,UMSUOL,VAS,WEGENERNET,WSMN,HOAL,IPE,COSMOS-UK,LABFLUX,NVE,Ru_CFR,STEMS,TWENTE,XMS-CAT,ARM,AWDN,BNZ-LTER,FLUXNET-AMERIFLUX,ICN,IOWA,PBO_H2O,RISMA,SCAN,SNOTEL,SOILSCAPE,USCRN,USDA-ARS,TxSON,LAB-net,PTSMN'}, {'id': 24, 'parameters': '0.00,0.10'}]}], 'settings_changes': {'filters': [], 'anomalies': False, 'scaling': False, 'variables': [], 'versions': []}}

# Override the candidate with our uploaded dataset (from above)
>>> config.data["name_tag"] = "Test Validation"
>>> config.data["dataset_configs"][0]["basic_filters"] = []
>>> config.data["dataset_configs"][0]["dataset_id"] = 1438
>>> config.data["dataset_configs"][0]["version_id"] = 1738
>>> config.data["dataset_configs"][0]["variable_id"] = 1738

# Trigger the validation run and check the status
>>> r = qa4sm.run_validation(config)
>>> print(r.status)
'SCHEDULED'

# When processing finished (after a few minutes), download results
>>> qa4sm.download_results(r.name, '/tmp/qa4sm_results')
>>> import os; os.listdir('/tmp/qa4sm_results')
['summary_stats.csv', '69f0525e-6878-4427-9f3e-6214a16158f9.nc', 'qa4sm_graphics']

# Clean up: delete the validation run, then the uploaded dataset (a dataset
# can only be deleted when no validation run uses it anymore)
>>> qa4sm.delete(r.name)
>>> qa4sm.user_data.delete("v1.0", "Test Data")
```

### CLI Commands

- `qa4sm api setup` - Configure authentication
- `qa4sm api check` - Verify authentication
- `qa4sm list data` - List available datasets, versions and variables (with IDs)
- `qa4sm list runs` - List your validation runs
- `qa4sm validate <CONFIG.json>` - Submit a validation run
- `qa4sm download config <RUN_ID>` - Download configuration
- `qa4sm download results <RUN_ID>` - Download validation results
- `qa4sm data upload <FILE>` - Upload your own dataset
- `qa4sm data delete <VERSION>` - Delete a dataset that you uploaded

Use `qa4sm --help` for all commands.

### Testing

Run tests:

```bash
pip install -e ".[testing]"
pytest
```

Some tests log in to test.qa4sm.eu (if a token is available) and upload test data. QA4SM allows
20 uploads per hour and user; set `QA4SM_SKIP_UPLOAD_TESTS=1` to skip the upload tests.
