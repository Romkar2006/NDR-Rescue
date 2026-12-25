import React, { useCallback, useEffect, useRef, useState } from "react";
import { deskReply, getConversation, release, takeover } from "../api.js";

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

function stateClass(state) {
  if (state === "resolved") return "badge badge-green";
  if (state === "opted_out") return "badge badge-grey";
  if (state === "handed_off" || state === "no_reply") return "badge badge-amber";
  if (state === "closed_polite") return "badge badge-grey";
  return "badge badge-blue";
}

function statusClass(status) {
  if (status === "confirmed") return "badge badge-green";
  if (status === "needs_desk") return "badge badge-red";
  if (status === "failed") return "badge badge-grey";
  return "badge badge-amber";
}

export default function Conversation({ id }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const flashTimer = useRef(null);

  const load = useCallback(async () => {
    try {
      setData(await getConversation(id));
      setError("");
    } catch (e) {
      setError(e.message || "Could not load the conversation");
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  const showFlash = (text) => {
    setFlash(text);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(""), 4000);
  };

  const onTakeover = async () => {
    const name = window.prompt("Desk name", "Ritu");
    if (!name || !name.trim()) return;
    try {
      await takeover(id, name.trim());
      showFlash("Bot paused. You own this chat now.");
      load();
    } catch (e) {
      showFlash(`Take over failed: ${e.message}`);
    }
  };

  const onRelease = async () => {
    try {
      await release(id);
      showFlash("Released back to the bot.");
      load();
    } catch (e) {
      showFlash(`Release failed: ${e.message}`);
    }
  };

  const onReply = async (e) => {
    e.preventDefault();
    const text = reply.trim();
    if (!text) return;
    setBusy(true);
    try {
      await deskReply(id, text);
      setReply("");
      showFlash("Reply sent.");
      load();
    } catch (err) {
      showFlash(`Reply blocked or failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  const copyPhone = () => {
    if (data?.conversation?.phone) {
      navigator.clipboard?.writeText(data.conversation.phone).then(
        () => showFlash("Phone copied."),
        () => {}
      );
    }
  };

  if (error) {
    return (
      <div>
        <a className="back" href="#/">
          ← Back to queue
        </a>
        <div className="banner banner-error">{error}</div>
      </div>
    );
  }
  if (!data) return <div className="muted">Loading…</div>;

  const conv = data.conversation;
  const messages = data.messages || [];
  const actions = data.actions || [];
  const incidents = data.incidents || [];
  const locked = conv.opted_out;

  return (
    <div className="conversation">
      <a className="back" href="#/">
        ← Back to queue
      </a>
      {flash ? <div className="banner banner-info">{flash}</div> : null}
      {conv.opted_out ? (
        <div className="banner banner-error">
          Customer opted out. No messages can be sent. Do not contact again.
        </div>
      ) : null}
      {conv.bot_paused ? (
        <div className="banner banner-amber">Bot paused - you are replying.</div>
      ) : (
        <div className="banner banner-ok">Bot active.</div>
      )}

      <div className="conv-header">
        <div>
          <div className="conv-title">
            <span className="mono">{conv.awb}</span>{" "}
            <span className={stateClass(conv.state)}>{conv.state}</span>
            {conv.outcome ? <span className="badge badge-green">{conv.outcome}</span> : null}
          </div>
          <div className="muted small">
            {conv.brand} · {conv.reason_code} · {conv.city || "—"} · language: {conv.language || "—"}
          </div>
        </div>
        <div className="conv-customer">
          <div>
            <strong>{conv.customer_name || "—"}</strong>{" "}
            <span className="mono small">{conv.phone || "—"}</span>{" "}
            <button className="btn btn-small" onClick={copyPhone} type="button">
              Copy
            </button>
          </div>
          <div className="muted small">
            RTO deadline: {conv.rto_deadline_at ? fmtTime(conv.rto_deadline_at) : "—"}
            {conv.resolved_at ? ` · resolved: ${fmtTime(conv.resolved_at)}` : ""}
          </div>
        </div>
      </div>

      <div className="conv-grid">
        <section className="panel">
          <h2>Chat</h2>
          <div className="timeline">
            {messages.map((m) => (
              <div key={m.id} className={`bubble-row ${m.sender === "customer" ? "left" : "right"}`}>
                <div className={`bubble ${m.sender}`}>
                  <div className="bubble-meta">
                    {m.sender === "customer" ? "Customer" : m.sender === "desk" ? "Desk" : "Bot"} ·{" "}
                    {fmtTime(m.created_at)}
                  </div>
                  <div className="bubble-text">{m.text}</div>
                </div>
              </div>
            ))}
            {incidents.map((inc) => (
              <div key={`inc-${inc.id}`} className="system-line">
                Incident: {inc.kind} {inc.detail ? `- ${inc.detail}` : ""} ({fmtTime(inc.created_at)})
              </div>
            ))}
            {messages.length === 0 ? <div className="muted">No messages yet.</div> : null}
          </div>

          <div className="controls">
            <button className="btn" onClick={onTakeover} disabled={locked || conv.bot_paused} type="button">
              Take over
            </button>
            <button className="btn btn-ghost" onClick={onRelease} disabled={locked || !conv.bot_paused} type="button">
              Release to bot
            </button>
          </div>
          <form className="reply-box" onSubmit={onReply}>
            <textarea
              rows={2}
              placeholder={locked ? "Customer opted out. Replies are disabled." : "Write a reply to the customer…"}
              value={reply}
              disabled={locked || busy}
              onChange={(e) => setReply(e.target.value)}
            />
            <button className="btn btn-primary" type="submit" disabled={locked || busy || !reply.trim()}>
              Send reply
            </button>
          </form>
        </section>

        <aside className="panel">
          <h2>TMS actions</h2>
          {actions.length === 0 ? <div className="muted small">No actions yet.</div> : null}
          {actions.map((a) => (
            <div key={a.id} className="action-card">
              <div className="action-head">
                <strong>{a.type}</strong>{" "}
                <span className={statusClass(a.status)}>{a.status}</span>
              </div>
              <div className="small">
                <div>
                  <span className="muted">Payload:</span> <code>{JSON.stringify(a.payload)}</code>
                </div>
                {a.readback ? (
                  <div>
                    <span className="muted">Read-back:</span> <code>{JSON.stringify(a.readback)}</code>
                  </div>
                ) : null}
                {a.detail ? (
                  <div>
                    <span className="muted">Detail:</span> {a.detail}
                  </div>
                ) : null}
                <div className="mono tiny key">
                  idem: {a.idempotency_key}
                </div>
                <div className="muted tiny">
                  updated {fmtTime(a.updated_at || a.created_at)} · attempts {a.attempt_count}
                </div>
              </div>
            </div>
          ))}
          {incidents.length > 0 ? (
            <>
              <h2>Incidents</h2>
              {incidents.map((inc) => (
                <div key={`side-inc-${inc.id}`} className="incident-card">
                  <strong>{inc.kind}</strong> <span className="muted small">{fmtTime(inc.created_at)}</span>
                  <div className="small">{inc.detail}</div>
                </div>
              ))}
            </>
          ) : null}
        </aside>
      </div>
    </div>
  );
}
