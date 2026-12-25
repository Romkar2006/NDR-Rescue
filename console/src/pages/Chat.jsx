import React, { useCallback, useEffect, useRef, useState } from "react";
import { getChat, postChat } from "../api.js";

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
}

// Customer demo chat. Opened from a capability link: /console/#/chat/<id>
export default function Chat({ id }) {
  const [chat, setChat] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const endRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const data = await getChat(id);
      setChat(data);
      setError("");
    } catch (e) {
      setError(e.message || "Chat not found");
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.messages?.length]);

  const onSend = async (e) => {
    e.preventDefault();
    const value = text.trim();
    if (!value || sending) return;
    setSending(true);
    try {
      await postChat(id, value);
      setText("");
      load();
    } catch (err) {
      setError(err.message || "Could not send");
    } finally {
      setSending(false);
    }
  };

  const messages = chat?.messages || [];
  const optedOut = chat?.state === "opted_out";
  const ended = optedOut || chat?.state === "closed_polite";

  return (
    <div className="chat-page">
      <div className="chat-shell">
        <header className="chat-head">
          <div>
            <div className="chat-brand">{chat?.brand || "Dellivery"} delivery help</div>
            <div className="muted small">
              {chat?.language ? `Language: ${chat.language}` : ""}
              {chat?.state ? ` · ${chat.state}` : ""}
            </div>
          </div>
        </header>

        {error ? <div className="banner banner-error">{error}</div> : null}

        <div className="chat-body">
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={`bubble-row ${m.sender === "customer" ? "right" : "left"}`}
            >
              <div className={`bubble ${m.sender === "customer" ? "customer" : m.sender === "desk" ? "desk" : "bot"}`}>
                <div className="bubble-text">{m.text}</div>
                <div className="bubble-meta">{fmtTime(m.created_at)}</div>
              </div>
            </div>
          ))}
          <div ref={endRef} />
        </div>

        {optedOut ? (
          <div className="chat-ended">You have opted out. No more messages will be sent.</div>
        ) : null}

        <form className="chat-input" onSubmit={onSend}>
          <input
            placeholder={ended ? "Chat ended" : "Type your message…"}
            value={text}
            disabled={ended || sending}
            onChange={(e) => setText(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={ended || sending || !text.trim()}>
            Send
          </button>
        </form>
      </div>
    </div>
  );
}
