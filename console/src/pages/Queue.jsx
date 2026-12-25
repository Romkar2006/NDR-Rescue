import React, { useCallback, useEffect, useRef, useState } from "react";
import { getConfig, getMetrics, getQueue } from "../api.js";

const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

function deadlineText(iso) {
  if (!iso) return "—";
  const ms = new Date(iso).getTime() - Date.now();
  if (Number.isNaN(ms)) return "—";
  const mins = Math.round(ms / 60000);
  if (mins < 0) {
    const over = Math.abs(mins);
    return `overdue ${Math.floor(over / 60)}h ${over % 60}m`;
  }
  return `${Math.floor(mins / 60)}h ${mins % 60}m left`;
}

function stateClass(state) {
  if (state === "resolved") return "badge badge-green";
  if (state === "opted_out") return "badge badge-grey";
  if (state === "handed_off" || state === "no_reply") return "badge badge-amber";
  if (state === "closed_polite") return "badge badge-grey";
  return "badge badge-blue";
}

export default function Queue() {
  const [rows, setRows] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [config, setConfig] = useState(null);
  const [filters, setFilters] = useState({ state: "", brand: "", needs_attention: "", q: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const filtersRef = useRef(filters);
  filtersRef.current = filters;

  const load = useCallback(async () => {
    try {
      const [queue, m] = await Promise.all([getQueue(filtersRef.current), getMetrics()]);
      setRows(queue.items || []);
      setMetrics(m);
      setError("");
    } catch (e) {
      setError(e.message || "Could not load the queue");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch(() => {});
  }, []);

  useEffect(() => {
    load();
  }, [filters, load]);

  useEffect(() => {
    const timer = setInterval(load, 10000);
    const onFocus = () => load();
    window.addEventListener("focus", onFocus);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [load]);

  const setFilter = (key, value) => setFilters((f) => ({ ...f, [key]: value }));

  return (
    <div className="queue">
      <h1 className="page-title">Rescue queue</h1>
      {error ? <div className="banner banner-error">{error}</div> : null}

      {metrics ? (
        <>
          <div className="cards">
            <Card label="Rescued" value={metrics.rescued} note={`RTOs: ${metrics.rto}`} />
            <Card
              label="Rescue rate"
              value={`${Math.round((metrics.rescue_rate || 0) * 100)}%`}
              note="rescued / (rescued + RTO)"
            />
            <Card
              label="Contacted within 30 min"
              value={`${metrics.contacted_within_30min} / ${metrics.total}`}
              note={`contacted: ${metrics.contacted}`}
            />
            <Card
              label="Median resolve time"
              value={
                metrics.median_time_to_resolve_minutes === null ||
                metrics.median_time_to_resolve_minutes === undefined
                  ? "—"
                  : `${metrics.median_time_to_resolve_minutes} min`
              }
              note={`resolved: ${metrics.resolved}`}
            />
            <Card
              label="Cost per rescue"
              value={inr.format((metrics.cost_per_rescue_paise || 0) / 100)}
              note={`total spend: ${inr.format((metrics.cost_total_paise || 0) / 100)}`}
            />
            <Card
              label="Double writes"
              value={metrics.double_write_count}
              note="must be 0"
              danger={metrics.double_write_count > 0}
            />
            <Card label="Open handoffs" value={metrics.handed_off} note={`no reply: ${metrics.no_reply}`} />
            <Card label="Opt-outs" value={metrics.opted_out} note={`incidents: ${metrics.incidents}`} />
          </div>
          <div className="value-strip">
            Est. value saved: <strong>{inr.format(metrics.value_rescued_inr || 0)}</strong>
            <span className="muted">
              {" "}
              (assumption: INR {config ? config.rto_cost_inr : 175} per rescued parcel)
            </span>
          </div>
        </>
      ) : null}

      <div className="filters">
        <select value={filters.state} onChange={(e) => setFilter("state", e.target.value)}>
          <option value="">All states</option>
          {(config ? config.states || [] : []).map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
          {!config
            ? ["new", "contacted", "in_progress", "resolved", "no_reply", "opted_out", "closed_polite", "handed_off"].map(
                (s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                )
              )
            : null}
        </select>
        <select value={filters.brand} onChange={(e) => setFilter("brand", e.target.value)}>
          <option value="">All brands</option>
          {(config ? config.brands || [] : []).map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
        <label className="check">
          <input
            type="checkbox"
            checked={filters.needs_attention === "true"}
            onChange={(e) => setFilter("needs_attention", e.target.checked ? "true" : "")}
          />
          Needs attention
        </label>
        <input
          className="search"
          placeholder="Search AWB or customer"
          value={filters.q}
          onChange={(e) => setFilter("q", e.target.value)}
        />
      </div>

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>RTO deadline</th>
              <th>AWB</th>
              <th>Brand</th>
              <th>Reason</th>
              <th>Customer</th>
              <th>Lang</th>
              <th>State</th>
              <th>Last message</th>
              <th>Flags</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.id}
                className="clickable"
                onClick={() => {
                  window.location.hash = `#/conversations/${encodeURIComponent(row.id)}`;
                }}
              >
                <td className={deadlineText(row.rto_deadline_at).startsWith("overdue") ? "overdue" : ""}>
                  {deadlineText(row.rto_deadline_at)}
                </td>
                <td className="mono">{row.awb}</td>
                <td>{row.brand}</td>
                <td className="small">{row.reason_code}</td>
                <td>{row.customer_name || "—"}</td>
                <td>{row.language || "—"}</td>
                <td>
                  <span className={stateClass(row.state)}>{row.state}</span>
                </td>
                <td className="preview">{row.last_message_preview || "—"}</td>
                <td className="flags">
                  {row.needs_attention ? <span className="badge badge-amber">attention</span> : null}
                  {row.handoff ? <span className="badge badge-amber">handoff</span> : null}
                  {row.bot_paused ? <span className="badge badge-blue">paused</span> : null}
                  {row.opted_out ? <span className="badge badge-grey">opt-out</span> : null}
                </td>
              </tr>
            ))}
            {!loading && rows.length === 0 ? (
              <tr>
                <td colSpan={9} className="empty">
                  No conversations match these filters.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Card({ label, value, note, danger }) {
  return (
    <div className={`card${danger ? " card-danger" : ""}`}>
      <div className="card-label">{label}</div>
      <div className="card-value">{value}</div>
      {note ? <div className="card-note">{note}</div> : null}
    </div>
  );
}
