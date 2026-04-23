"""
Elastic Managed OTLP Endpoint - Python Example
================================================
A Flask API over the Kibana sample eCommerce dataset, instrumented
with OpenTelemetry. Traces, metrics, and logs are sent directly to
Elastic via the managed OTLP endpoint. No collector required.

Usage:
    1. In Kibana, add "Sample eCommerce orders" from the home page
    2. Copy .env.example to .env and fill in your credentials
    3. pip install -r requirements.txt
    4. python app.py
    5. curl http://localhost:5001/orders
"""

import atexit
import logging
import os
import time

from dotenv import load_dotenv
from elasticsearch import Elasticsearch
from flask import Flask, jsonify
from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

load_dotenv()

# ── Resource (shared across all signals) ──────────────────────────
resource = Resource.create({SERVICE_NAME: "my-python-app"})

# ── Traces ────────────────────────────────────────────────────────
tracer_provider = TracerProvider(resource=resource)
tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(tracer_provider)
tracer = trace.get_tracer(__name__)

# ── Metrics ───────────────────────────────────────────────────────
metric_reader = PeriodicExportingMetricReader(
    OTLPMetricExporter(), export_interval_millis=10_000
)
meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
metrics.set_meter_provider(meter_provider)
meter = metrics.get_meter(__name__)

request_counter = meter.create_counter(
    name="app.requests.total",
    description="Total number of requests",
    unit="1",
)
request_duration = meter.create_histogram(
    name="app.request.duration",
    description="Request duration in seconds",
    unit="s",
)

# ── Logs ──────────────────────────────────────────────────────────
logger_provider = LoggerProvider(resource=resource)
logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
set_logger_provider(logger_provider)

handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
logging.getLogger().addHandler(handler)
logging.getLogger().addHandler(logging.StreamHandler())
logging.getLogger().setLevel(logging.INFO)
logger = logging.getLogger(__name__)

# ── Elasticsearch client ──────────────────────────────────────────
es = Elasticsearch(
    hosts=[os.environ["ES_URL"]],
    api_key=os.environ["ES_API_KEY"],
)
INDEX = "kibana_sample_data_ecommerce"

# ── Flask App ─────────────────────────────────────────────────────
app = Flask(__name__)


@app.route("/orders")
def list_orders():
    start_time = time.time()

    with tracer.start_as_current_span("list-orders") as span:
        logger.info("Listing recent orders")

        with tracer.start_as_current_span("es.search") as es_span:
            es_span.set_attribute("db.system", "elasticsearch")
            es_span.set_attribute("db.elasticsearch.index", INDEX)

            response = es.search(
                index=INDEX,
                size=10,
                sort=[{"order_date": "desc"}],
                aggs={"total_revenue": {"sum": {"field": "taxful_total_price"}}},
            )

        hits = response["hits"]["hits"]
        total_revenue = response["aggregations"]["total_revenue"]["value"]
        orders = [
            {
                "order_id": h["_source"]["order_id"],
                "customer": h["_source"]["customer_full_name"],
                "total": h["_source"]["taxful_total_price"],
                "date": h["_source"]["order_date"],
            }
            for h in hits
        ]

        duration = time.time() - start_time
        span.set_attribute("orders.returned", len(orders))
        logger.info(
            "Orders listed",
            extra={"orders.returned": len(orders), "duration_s": round(duration, 4)},
        )

        request_counter.add(1, {"endpoint": "/orders", "status": "200"})
        request_duration.record(duration, {"endpoint": "/orders"})

        return jsonify({"orders": orders, "total_revenue": total_revenue})


@app.route("/orders/<order_id>")
def get_order(order_id):
    start_time = time.time()

    with tracer.start_as_current_span("get-order") as span:
        span.set_attribute("order.id", order_id)
        logger.info("Fetching order", extra={"order.id": order_id})

        with tracer.start_as_current_span("es.search") as es_span:
            es_span.set_attribute("db.system", "elasticsearch")
            es_span.set_attribute("db.elasticsearch.index", INDEX)

            response = es.search(
                index=INDEX,
                size=1,
                query={"term": {"order_id": order_id}},
            )

        hits = response["hits"]["hits"]
        duration = time.time() - start_time

        if not hits:
            span.set_status(trace.StatusCode.ERROR, "Order not found")
            logger.warning("Order not found", extra={"order.id": order_id})
            request_counter.add(1, {"endpoint": "/orders/<id>", "status": "404"})
            request_duration.record(duration, {"endpoint": "/orders/<id>"})
            return jsonify({"error": "Order not found"}), 404

        request_counter.add(1, {"endpoint": "/orders/<id>", "status": "200"})
        request_duration.record(duration, {"endpoint": "/orders/<id>"})

        return jsonify(hits[0]["_source"])


# ── Graceful shutdown ─────────────────────────────────────────────
def shutdown():
    tracer_provider.shutdown()
    meter_provider.shutdown()
    logger_provider.shutdown()


atexit.register(shutdown)

if __name__ == "__main__":
    logger.info("Starting my-python-app on port 5001")
    app.run(host="0.0.0.0", port=5001)
