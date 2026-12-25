// Small fetch wrapper for the console and chat APIs.
// Set VITE_USE_MOCK=1 to build or preview the UI without a backend.

import * as mock from "./mock.js";

const USE_MOCK = import.meta.env.VITE_USE_MOCK === "1";

async function request(path, options = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let body = null;
  try {
    body = await resp.json();
  } catch (e) {
    body = null;
  }
  if (!resp.ok) {
    const detail = body && body.detail;
    let message = `HTTP ${resp.status}`;
    if (typeof detail === "string") message = detail;
    else if (detail && detail.message) message = detail.message;
    const err = new Error(message);
    err.status = resp.status;
    err.detail = detail;
    throw err;
  }
  return body;
}

export function getQueue(filters = {}) {
  if (USE_MOCK) return Promise.resolve(mock.queue(filters));
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") params.set(k, v);
  });
  const qs = params.toString();
  return request(`/api/console/conversations${qs ? `?${qs}` : ""}`);
}

export function getMetrics() {
  if (USE_MOCK) return Promise.resolve(mock.metrics);
  return request("/api/console/metrics");
}

export function getConfig() {
  if (USE_MOCK) return Promise.resolve(mock.config);
  return request("/api/console/config");
}

export function getConversation(id) {
  if (USE_MOCK) return Promise.resolve(mock.conversation(id));
  return request(`/api/console/conversations/${id}`);
}

export function takeover(id, deskName) {
  if (USE_MOCK) return Promise.resolve({ id, bot_paused: true });
  return request(`/api/console/conversations/${id}/takeover`, {
    method: "POST",
    body: JSON.stringify({ desk_name: deskName }),
  });
}

export function release(id) {
  if (USE_MOCK) return Promise.resolve({ id, bot_paused: false });
  return request(`/api/console/conversations/${id}/release`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function deskReply(id, text) {
  if (USE_MOCK) return Promise.resolve({ id: 0, sender: "desk", text });
  return request(`/api/console/conversations/${id}/reply`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function getChat(id) {
  if (USE_MOCK) return Promise.resolve(mock.chat);
  return request(`/api/chat/${id}`);
}

export function postChat(id, text) {
  if (USE_MOCK) {
    return Promise.resolve({
      messages: [{ sender: "bot", text: "Thanks, noted.", created_at: new Date().toISOString() }],
    });
  }
  return request(`/api/chat/${id}/messages`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export const IS_MOCK = USE_MOCK;
