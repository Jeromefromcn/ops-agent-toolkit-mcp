from tools.metrics import build_query


def test_query_filters_on_service_label():
    assert build_query("customers-service", "http_server_requests_seconds_count") == \
        'http_server_requests_seconds_count{service="customers-service"}'
