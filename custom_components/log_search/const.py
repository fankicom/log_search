"""Constants for HA Log Search."""

DOMAIN = "log_search"

CONF_FILTER_ENTITY = "filter_entity"
CONF_RESULT_ENTITY = "result_entity"
CONF_SOURCE_LINES = "source_lines"
CONF_MAX_RESULTS = "max_results"
CONF_REFRESH_INTERVAL = "refresh_interval"

DEFAULT_FILTER_ENTITY = "input_text.supervisor_log_filter"
DEFAULT_RESULT_ENTITY = "log_search.results"
DEFAULT_SOURCE_LINES = 500
DEFAULT_MAX_RESULTS = 150
DEFAULT_REFRESH_INTERVAL = 5

SUPERVISOR_URL = "http://supervisor"

SERVICE_SEARCH = "search"
SERVICE_CLEAR = "clear"
