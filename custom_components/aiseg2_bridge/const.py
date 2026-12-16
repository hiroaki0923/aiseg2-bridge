"""Constants for the AiSEG2 Bridge integration."""

from datetime import timedelta, timezone

DOMAIN = "aiseg2_bridge"

CONF_SCAN_INTERVAL = "scan_interval"
CONF_POWER_SCAN_INTERVAL = "power_scan_interval"

DEFAULT_USER = "aiseg"
DEFAULT_SCAN_INTERVAL = 300  # seconds
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 3600
# 今の電力と宅配ボックス。今の電力は1回に5リクエスト (家全体の JSON と、回路ごとのページ4枚) ほど読む
DEFAULT_POWER_SCAN_INTERVAL = 30  # seconds
MIN_POWER_SCAN_INTERVAL = 10
MAX_POWER_SCAN_INTERVAL = 3600

# AiSEG2 は日本国内向けの機器で、「今日」の積算値は日本時間の0時にリセットされる
JST = timezone(timedelta(hours=9))
