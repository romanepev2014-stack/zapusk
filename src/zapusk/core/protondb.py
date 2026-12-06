# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the public ProtonDB compatibility summary for a Steam app ID."""

import json
import urllib.error
import urllib.request


def get_summary(app_id: str) -> dict:
    app_id = str(app_id).strip()
    if not app_id.isdigit():
        raise ValueError("Steam AppID должен состоять только из цифр.")
    url = f"https://www.protondb.com/api/v1/reports/summaries/{app_id}.json"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ZapuskP/3.2 ProtonDB compatibility lookup"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise RuntimeError("ProtonDB не нашёл отчёты для этого AppID.") from error
        raise RuntimeError(f"ProtonDB ответил HTTP {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Не удалось получить данные ProtonDB: {error}") from error
    if not isinstance(data, dict):
        raise RuntimeError("ProtonDB вернул неожиданный формат данных.")
    return data
