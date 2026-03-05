# Powerpal Auth Extractor

Extracts the **Device Serial** and **API Key** from a Powerpal energy monitor via Bluetooth, without needing the Powerpal app. Once you have these credentials you can query the Powerpal API directly, or use them with integrations like Home Assistant.

## Requirements

- Python 3.10+
- Bluetooth enabled on your computer
- Your Powerpal's **6-digit pairing code** (on the card that came with your Powerpal, or in the Powerpal app)

## Setup

```bash
pip install -r requirements.txt
```

## Usage

Close the Powerpal app on your phone (or disable phone Bluetooth) so the device is free to connect, then run:

```bash
$ python retrieve_api_key.py
```

```
Found: Powerpal 000123ab (12:34:56:78:9A:BC)
? Your Powerpal pairing code: 123456
✓ Paired
╭─────────────────────────────────── Powerpal Credentials ───────────────────────────────────╮
│  Serial (Device ID)           000123ab                                                     │
│  API key (Authorisation Key)  7e4a9f12-83cb-4d56-ae01-2f9b0c3d7e58                         │
│  Readings endpoint            https://readings.powerpal.net/api/v1/meter_reading/000123ab  │
╰────────────────────────────────────────────────────────────────────────────────────────────╯
? Validate credentials by calling the Powerpal API for device 000123ab? Yes
✓ Credentials verified — your Device ID and Authorisation Key were successfully retrieved!
╭──────────────────────────────────────── API Response ──────────────────────────────────────╮
│ {                                                                                          │
│   "serial_number": "000123ab",                                                             │
│   "total_meter_reading_count": 312847,                                                     │
│   "total_watt_hours": 2914830,                                                             │
│   "total_cost": 1053.42,                                                                   │
│   ...                                                                                      │
│ }                                                                                          │
╰────────────────────────────────────────────────────────────────────────────────────────────╯
```

You can pass arguments directly to skip the prompts:

```bash
$ python retrieve_api_key.py --code 123456
$ python retrieve_api_key.py --code 123456 --device 12:34:56:78:9A:BC
```

| Option     | Description                                                   |
| ---        | ---                                                           |
| `--code`   | 6-digit pairing code                                          |
| `--device` | Bluetooth MAC address — skips scanning if you already know it |
