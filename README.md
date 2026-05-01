# Elastic Managed OTLP Endpoint - Python Example

Flask API over the Kibana sample eCommerce dataset, instrumented with OpenTelemetry. Traces, metrics, and logs are sent directly to Elastic via the managed OTLP endpoint.

## Setup

1. In Kibana, add **Sample eCommerce orders** from the home page.
2. Copy `.env.example` to `.env` and fill in your credentials.
3. Install dependencies:

   ```shell
   pip install -r requirements.txt
   ```

## Run

```shell
python app.py
curl http://localhost:5001/orders
```
