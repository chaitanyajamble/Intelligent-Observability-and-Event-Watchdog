"""Streamlit dashboard. Talks to the FastAPI backend over HTTP only."""
import html
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

API_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"

SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#9887ef"]
STATUS = {"CRITICAL": "#dc3c3d", "DEGRADED": "#fbb315", "WARNING": "#fbb315", "HEALTHY": "#0aac23"}
ICONS = {"CRITICAL": "🔴", "WARNING": "🟡", "DEGRADED": "🟡", "HEALTHY": "🟢"}
MUTED, GRID = "#9c9c9c", "#303030"

HTTP = requests.Session()
HTTP.trust_env = False  # never send local API calls through a system proxy

st.set_page_config(page_title="Event Watchdog", page_icon="🛰️", layout="wide")
st.markdown(
    """
<style>
.block-container {padding-top: 2.5rem;}
.kpi {background:#191919; border:1px solid #303030; border-radius:10px; padding:16px 18px; margin-bottom:8px;}
.kpi .label {color:#9c9c9c; font-size:.82rem;}
.kpi .value {color:#efefef; font-size:1.9rem; font-weight:600; line-height:1.3;}
.banner {background:#191919; border:1px solid #303030; border-left:5px solid var(--c);
         border-radius:8px; padding:12px 18px; margin:4px 0 14px;}
</style>
""",
    unsafe_allow_html=True,
)


class ApiError(Exception):
    pass


def api(method: str, path: str, **kwargs):
    try:
        response = HTTP.request(method, f"{API_URL}{path}", timeout=60, **kwargs)
    except requests.RequestException as exc:
        raise ApiError(f"Cannot reach the backend at {API_URL}.") from exc
    if not response.ok:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ApiError(f"API error {response.status_code}: {detail}")
    return response.json()


def kpi(column, label: str, value: str) -> None:
    column.markdown(
        f'<div class="kpi"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{html.escape(value)}</div></div>',
        unsafe_allow_html=True,
    )


def style(fig: go.Figure, title: str, y_title: str, height: int = 340) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15)), height=height, template="plotly_dark",
        paper_bgcolor="#191919", plot_bgcolor="#191919", font=dict(color=MUTED),
        margin=dict(l=50, r=20, t=80, b=40), hovermode="x unified",
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0),
    )
    fig.update_xaxes(gridcolor=GRID, title="Time (UTC)")
    fig.update_yaxes(gridcolor=GRID, title=y_title, rangemode="tozero")
    return fig


def highlight(fig: go.Figure, points: pd.DataFrame, bucket_minutes: int) -> go.Figure:
    """Shade the anomalous intervals."""
    half = pd.Timedelta(minutes=bucket_minutes) / 2
    for row in points[points["is_anomaly"]].itertuples():
        fig.add_vrect(x0=row.timestamp - half, x1=row.timestamp + half, line_width=0,
                      fillcolor=STATUS[row.severity], opacity=0.18, layer="below")
    return fig


def notify(message: str) -> None:
    """Show a message after the rerun that refreshes every tab."""
    st.session_state["flash"] = message
    st.rerun()


def run_detection() -> str:
    result = api("POST", "/api/analytics/detect", json={})
    return (f"Detection evaluated {result['intervals_evaluated']} service-minutes: "
            f"anomalies: {result['anomaly_count']}, new alerts: {result['alerts_created']} "
            f"(simulated delivery).")


def upload(name: str, content: bytes) -> str:
    result = api("POST", "/api/logs/upload", files={"file": (name, content)})
    message = f"{name}: {result['accepted']} accepted, {result['rejected']} rejected."
    if result["errors"]:
        message += " First problems: " + "; ".join(result["errors"][:3])
    return message


# ---------------------------------------------------------------- sections
def overview(summary: dict) -> None:
    colour = STATUS.get(summary["health"], MUTED)
    icon = ICONS.get(summary["health"], "⚪")
    st.markdown(
        f'<div class="banner" style="--c:{colour}">{icon} <b>System health: {html.escape(summary["health"])}</b>'
        f' &nbsp;·&nbsp; {html.escape(summary["health_reason"])}</div>',
        unsafe_allow_html=True,
    )
    row = st.columns(4)
    kpi(row[0], "Total logs", f"{summary['total_logs']:,}")
    kpi(row[1], "Total errors (ERROR + CRITICAL)", f"{summary['error_count']:,}")
    kpi(row[2], "Error rate", f"{summary['error_rate']:.1%}")
    kpi(row[3], "Active alerts (excl. tests)", f"{summary['active_alerts']:,}")
    row = st.columns(4)
    kpi(row[0], "Anomalies detected", f"{summary['anomalies_detected']:,}")
    kpi(row[1], "Monitored services", f"{summary['monitored_services']:,}")
    kpi(row[2], "Warnings", f"{summary['by_level']['WARNING']:,}")
    kpi(row[3], "Latest log (UTC)", (summary["latest_log_at"] or "—").replace("T", " ")[:16])

    if not summary["total_logs"]:
        st.info("No data yet. Open **Log Explorer** to load demo data or upload a file.")
        return
    left, right = st.columns([3, 2])
    services = pd.DataFrame(summary["service_distribution"])
    fig = go.Figure(go.Bar(x=services["errors"], y=services["service"], orientation="h",
                           marker_color=SERIES[0], text=services["errors"], textposition="outside",
                           cliponaxis=False, name="Errors"))
    style(fig, "Errors by service", "", 300)
    fig.update_xaxes(title="ERROR + CRITICAL events")
    fig.update_yaxes(title=None, autorange="reversed")
    fig.update_layout(hovermode="closest")
    left.plotly_chart(fig, theme=None)
    right.markdown("**Service breakdown**")
    services["error_rate"] = services["error_rate"] * 100
    right.dataframe(
        services, hide_index=True,
        column_config={"service": "Service", "total": "Logs", "errors": "Errors",
                       "error_rate": st.column_config.NumberColumn("Error rate", format="%.1f%%")},
    )


def trends_tab(summary: dict) -> None:
    left, right = st.columns(2)
    names = [s["service"] for s in summary["service_distribution"]]
    service = left.selectbox("Service", ["All services", *names], key="trend_service")
    bucket = right.selectbox("Interval (minutes)", [1, 5, 15, 60], key="trend_bucket")
    params = {"bucket_minutes": bucket}
    if service != "All services":
        params["service"] = service
    data = api("GET", "/api/analytics/trends", params=params)
    if not data["points"]:
        st.info("No data to chart yet.")
        return
    points = pd.DataFrame(data["points"])
    points["timestamp"] = pd.to_datetime(points["timestamp"])
    by_service = pd.DataFrame(data["by_service"])
    by_service["timestamp"] = pd.to_datetime(by_service["timestamp"])
    st.caption("Shaded bands mark anomaly intervals from the last detection run "
               "(red = critical, amber = warning). Drag to zoom, double-click to reset.")

    # A break in the line wherever the data itself has a break (e.g. different days).
    def with_breaks(frame: pd.DataFrame, column: str):
        xs, ys, previous = [], [], None
        for ts, value in zip(frame["timestamp"], frame[column]):
            if previous is not None and ts - previous > pd.Timedelta(minutes=max(60, bucket)):
                xs.append(previous + pd.Timedelta(minutes=bucket))
                ys.append(None)
            xs.append(ts)
            ys.append(value)
            previous = ts
        return xs, ys

    def line(frame, column, name, colour):
        xs, ys = with_breaks(frame, column)
        return go.Scatter(x=xs, y=ys, name=name, mode="lines+markers",
                          line=dict(width=2, color=colour), marker=dict(size=6))

    names_in_data = sorted(by_service["service"].unique())
    fig = go.Figure()
    if len(names_in_data) <= len(SERIES):
        for name in names_in_data:
            colour = SERIES[names.index(name) % len(SERIES)]  # colour follows the service
            fig.add_trace(line(by_service[by_service["service"] == name], "error_count", name, colour))
    else:
        fig.add_trace(line(points, "error_count", "All services", SERIES[0]))
    st.plotly_chart(highlight(style(fig, "Errors over time", "Errors per interval", 380), points, bucket),
                    theme=None)

    left, right = st.columns(2)
    fig = go.Figure(line(points, "total_logs", "Total logs", SERIES[0]))
    left.plotly_chart(highlight(style(fig, "Total logs over time", "Logs per interval"), points, bucket),
                      theme=None)
    rate = points.assign(pct=points["error_rate"] * 100)
    fig = go.Figure(line(rate, "pct", "Error rate", SERIES[0]))
    right.plotly_chart(highlight(style(fig, "Error rate trend", "Error rate (%)"), points, bucket),
                       theme=None)
    with st.expander("Table view"):
        st.dataframe(points, hide_index=True)


def anomaly_tab() -> None:
    st.caption("Rolling Z-score on ERROR + CRITICAL counts per service per minute. "
               "This is a statistical rule, not a trained machine-learning model.")
    if st.button("Run anomaly detection", type="primary"):
        notify(run_detection())
    rows = api("GET", "/api/analytics/anomalies")
    if not rows:
        st.info("No anomalies recorded. Load data, then run detection.")
        return
    frame = pd.DataFrame(rows)
    frame["status"] = frame["severity"].map(lambda s: f"{ICONS[s]} ANOMALY")
    frame["timestamp"] = frame["timestamp"].str.replace("T", " ")
    st.dataframe(
        frame[["status", "timestamp", "service", "error_count", "baseline", "anomaly_score", "severity"]],
        hide_index=True,
        column_config={"status": "Status", "timestamp": "Interval start (UTC)", "service": "Service",
                       "error_count": "Errors", "baseline": "Baseline (mean)",
                       "anomaly_score": "Z-score", "severity": "Severity"},
    )


def alerts_tab(summary: dict) -> None:
    st.warning("All webhook delivery is **SIMULATED**. No external notification is ever sent.")
    with st.form("test_webhook"):
        left, middle, right = st.columns([2, 1, 3])
        names = [s["service"] for s in summary["service_distribution"]] or ["payment-service"]
        service = left.selectbox("Service", names)
        severity = middle.selectbox("Severity", ["WARNING", "CRITICAL"])
        message = right.text_input("Message", "Test webhook triggered manually", max_chars=500)
        if st.form_submit_button("Trigger test webhook (simulated)"):
            alert = api("POST", "/api/alerts/test-webhook",
                        json={"service": service, "severity": severity,
                              "message": message.strip() or "Test webhook"})
            notify(f"Test alert #{alert['id']} recorded with status {alert['status']}.")
    alerts = api("GET", "/api/alerts")
    if not alerts:
        st.info("No alerts yet.")
        return
    frame = pd.DataFrame(alerts)
    frame["severity"] = frame["severity"].map(lambda s: f"{ICONS[s]} {s}")
    frame["timestamp"] = frame["timestamp"].str.replace("T", " ").str[:19]
    st.dataframe(
        frame[["id", "timestamp", "severity", "service", "description", "status"]],
        hide_index=True,
        column_config={"id": "Alert ID", "timestamp": "Timestamp (UTC)", "severity": "Severity",
                       "service": "Service", "description": st.column_config.TextColumn("Description", width="large"),
                       "status": "Delivery status"},
    )
    chosen = st.selectbox("Inspect webhook payload", [a["id"] for a in alerts],
                          format_func=lambda i: f"Alert #{i}")
    st.json(next(a["payload"] for a in alerts if a["id"] == chosen))


def explorer_tab(summary: dict) -> None:
    with st.expander("Load data", expanded=not summary["total_logs"]):
        st.caption("Demo buttons **erase all stored logs and alerts**, load the sample file, then run detection.")
        left, middle, right = st.columns(3)
        for column, label, filename in ((left, "Load spike demo", "spike_logs.csv"),
                                        (middle, "Load normal demo", "normal_logs.csv")):
            if column.button(label):
                try:
                    content = (SAMPLE_DIR / filename).read_bytes()
                except OSError:
                    st.error(f"Sample file {filename} was not found.")
                else:
                    api("POST", "/api/demo/reset")
                    notify(f"{upload(filename, content)} {run_detection()}")
        if right.button("Erase all data"):
            api("POST", "/api/demo/reset")
            notify("All logs, metrics and alerts were erased.")
        file = st.file_uploader("Upload CSV or JSON logs (timestamp, service, level, message)",
                                type=["csv", "json"])
        if st.button("Upload file", disabled=file is None):
            notify(upload(file.name, file.getvalue()) + " Run detection to analyse it.")

    a, b, c, d = st.columns([2, 1, 3, 1])
    names = [s["service"] for s in summary["service_distribution"]]
    service = a.selectbox("Service", ["All", *names], key="log_service")
    severity = b.selectbox("Severity", ["All", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
    search = c.text_input("Search message")
    page_size = d.selectbox("Rows", [25, 50, 100], index=0)

    filters = (service, severity, search, page_size)
    if st.session_state.get("filters") != filters:
        st.session_state["filters"] = filters
        st.session_state["page"] = 1
    params = {"page": st.session_state["page"], "page_size": page_size}
    if service != "All":
        params["service"] = service
    if severity != "All":
        params["severity"] = severity
    if search:
        params["search"] = search
    data = api("GET", "/api/logs", params=params)

    if data["items"]:
        frame = pd.DataFrame(data["items"])
        frame["timestamp"] = frame["timestamp"].str.replace("T", " ")
        st.dataframe(frame[["id", "timestamp", "service", "level", "message"]], hide_index=True,
                     column_config={"id": "ID", "timestamp": "Timestamp (UTC)", "service": "Service",
                                    "level": "Level",
                                    "message": st.column_config.TextColumn("Message", width="large")})
    else:
        st.info("No logs match these filters.")

    left, middle, right = st.columns([1, 3, 1])
    if left.button("← Previous", disabled=data["page"] <= 1):
        st.session_state["page"] -= 1
        st.rerun()
    middle.caption(f"Page {data['page']} of {data['pages']} · {data['total']:,} matching records")
    if right.button("Next →", disabled=data["page"] >= data["pages"]):
        st.session_state["page"] += 1
        st.rerun()


# ---------------------------------------------------------------- page
st.title("🛰️ Intelligent Observability & Event Watchdog")
if message := st.session_state.pop("flash", None):
    st.success(message)

try:
    summary = api("GET", "/api/analytics/summary")
    tabs = st.tabs(["Overview", "Error Trends", "Anomaly Detection", "Alerts Center", "Log Explorer"])
    with tabs[0]:
        overview(summary)
    with tabs[1]:
        trends_tab(summary)
    with tabs[2]:
        anomaly_tab()
    with tabs[3]:
        alerts_tab(summary)
    with tabs[4]:
        explorer_tab(summary)
except ApiError as exc:
    st.error(f"{exc}\n\nStart the backend with `uvicorn backend.main:app --port 8000`, then retry.")
    st.button("Retry")
